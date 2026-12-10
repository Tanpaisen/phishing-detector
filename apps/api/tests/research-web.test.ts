import assert from 'node:assert/strict';
import test from 'node:test';
import { once } from 'node:events';
import { createServer, request } from 'node:http';
import type { AddressInfo } from 'node:net';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import express from 'express';
import { createResearchWeb } from '../src/research-web.js';

const token = 'secret-' + 'x'.repeat(40);
test('web is disabled by default and rejects invalid or missing build configuration', () => {
  const router = express.Router();
  assert.equal(createResearchWeb(router, { enabled: false }).stack.length, 0);
  assert.throws(() => createResearchWeb(router, { enabled: true, clientToken: '' }), /CONFIG_INVALID/);
  assert.throws(() => createResearchWeb(router, { enabled: true, clientToken: token, dist: '/missing-build' }), /BUILD_REQUIRED/);
});
test('local web rejects cross-origin, rebinding, forms and unknown paths; token stays server-side', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'research-web-')); writeFileSync(join(dir, 'index.html'), '<h1>Research</h1>');
  const app = express(); const server = createServer(app); server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const port = (server.address() as AddressInfo).port; const base = `http://127.0.0.1:${port}`;
  const shared = express.Router(); let forwarded = 0;
  shared.use((req, res) => { forwarded++; assert.equal(req.get('X-Research-Token'), token); assert.equal(req.get('Origin'), undefined); res.json({ status: 'ok' }); });
  app.use('/research', createResearchWeb(shared, { enabled: true, port, clientToken: token, dist: dir }));
  try {
    const page = await fetch(base + '/research/'); assert.equal(page.status, 200);
    assert.match(page.headers.get('content-security-policy')!, /frame-ancestors 'none'/);
    assert.equal(page.headers.get('cache-control'), 'no-store'); assert.equal((await page.text()).includes(token), false);
    const navigate = (path: string, destination: string) => new Promise<number>((resolve, reject) => {
      const req = request(base + path, { headers: { 'Sec-Fetch-Site': 'cross-site',
        'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': destination } }, res => { res.resume(); resolve(res.statusCode!); });
      req.on('error', reject); req.end();
    });
    assert.equal(await navigate('/research/', 'document'), 200);
    assert.equal(await navigate('/research/index.html', 'document'), 200);
    assert.equal(await navigate('/research/', 'iframe'), 403);
    assert.equal(await navigate('/research/api/ready', 'document'), 403);
    assert.equal(await navigate('/research/api/url/predict', 'document'), 403);
    assert.equal(forwarded, 0);
    const route = base + '/research/api/url/predict';
    for (const headers of [ {}, { Origin: 'https://evil.example', 'X-Research-Web': '1' },
      { Origin: base, 'X-Research-Web': '1', 'Sec-Fetch-Site': 'cross-site' } ]) {
      assert.equal((await fetch(route, { method: 'POST', headers })).status, 403, JSON.stringify(headers));
    }
    assert.equal((await fetch(base + '/research/api/ready?x=1', { headers: { 'X-Research-Web': '1' } })).status, 404);
    const rebound = await new Promise<number>(resolve => { const req = request(base + '/research/', { headers: { Host: `evil.example:${port}` } }, res => { res.resume(); resolve(res.statusCode!); }); req.end(); });
    assert.equal(rebound, 403);
    assert.equal(forwarded, 0);
    const good = await fetch(route, { method: 'POST', headers: { Origin: base, 'X-Research-Web': '1', 'Content-Type': 'application/json' }, body: '{"url":"https://example.com"}' });
    assert.equal(good.status, 200); assert.equal((await good.text()).includes(token), false); assert.equal(forwarded, 1);
    assert.equal((await fetch(base + '/research/api/ready', { headers: { 'X-Research-Web': '1' } })).status, 200);
  } finally { server.closeAllConnections(); await new Promise<void>(resolve => server.close(() => resolve())); rmSync(dir, { recursive: true }); }
});

test('web and token clients share the same research rate limiter', async () => {
  const { createResearchRouter } = await import('../src/research-inference.js');
  const dir = mkdtempSync(join(tmpdir(), 'research-shared-')); writeFileSync(join(dir, 'index.html'), '<h1>Research</h1>');
  const app = express(); const server = createServer(app); server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const port = (server.address() as AddressInfo).port, base = `http://127.0.0.1:${port}`;
  const router = createResearchRouter({ enabled: true, clientToken: token, serviceToken: 'service-'+'y'.repeat(40),
    aiUrl: 'http://127.0.0.1:1', rateLimit: 1, profile: { schema_version: 'url-research-profile-v1',
    model_name: 'character_lr', policy_version: 'url-research-review-v1', threshold: .9,
    artifact_set_id:'a'.repeat(64), model_sha256:'b'.repeat(64), plan_sha256:'c'.repeat(64), artifact_manifest_sha256:'d'.repeat(64) } });
  app.use('/research', createResearchWeb(router, { enabled: true, port, clientToken: token, dist: dir }));
  app.use('/api/v1/research', router);
  try {
    const first = await fetch(base+'/research/api/url/predict', { method:'POST', headers:{Origin:base,'X-Research-Web':'1','Content-Type':'application/json'},body:'{}' });
    assert.equal(first.status,422);
    const second = await fetch(base+'/api/v1/research/ready',{headers:{'X-Research-Token':token}});
    assert.equal(second.status,429);
    assert.equal((await second.json()).error.code,'RATE_LIMITED');
  } finally { server.closeAllConnections(); await new Promise<void>(resolve=>server.close(()=>resolve())); rmSync(dir,{recursive:true}); }
});
