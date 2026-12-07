import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import test from 'node:test';
import express from 'express';
import { createResearchRouter, validProfile, validResearchResult } from '../src/research-inference.js';

const serviceToken = 'service-' + 'a'.repeat(40), clientToken = 'client-' + 'b'.repeat(40);
const profile = { schema_version: 'url-research-profile-v1', policy_version: 'url-research-review-v1', model_name: 'character_lr',
  threshold: .9, artifact_set_id: 'a'.repeat(64), model_sha256: 'b'.repeat(64), plan_sha256: 'c'.repeat(64), artifact_manifest_sha256: 'd'.repeat(64) };
function result(id: string, ready = false) {
  const { schema_version: _, ...identity } = profile;
  const common = { ...identity, request_id: id, model_loaded: true, model_activated: false, deployment_approved: false };
  if (ready) return { ...common, schema_version: 'url-research-ready-v1', status: 'ready' };
  return { ...common, schema_version: 'url-research-inference-v1', stage: 'HTTP_RESEARCH_INFERENCE', task_type: 'PHISHING_DETECTION',
    score: .5, score_type: 'MODEL_SCORE', calibration_version: null, predicted_label: 'LEGITIMATE', risk_level: 'NEEDS_REVIEW',
    explanation_status: 'UNAVAILABLE', evidence: [], limitations: ['Chỉ là suy luận nghiên cứu, chưa xác minh website.',
      'Điểm dưới ngưỡng không chứng minh URL an toàn.', 'Không truy cập website, DNS hoặc chuyển hướng; chưa có SHAP.'] };
}
async function listen(server: Server) {
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
}
function close(server: Server) { server.closeAllConnections(); return new Promise<void>(resolve => server.close(() => resolve())); }

test('research response contract rejects inconsistent score, identity, policy and unknown fields', () => {
  assert.ok(validProfile(profile)); assert.ok(!validProfile({ ...profile, threshold: NaN }));
  const good = result('id'); assert.ok(validResearchResult(good, profile, 'id', false));
  for (const change of [{ score: NaN }, { score: 1.1 }, { score: .9 }, { risk_level: 'NO_SIGNIFICANT_RISK_FOUND' },
    { raw_url: 'SECRET' }, { model_sha256: '0'.repeat(64) }, { request_id: 'wrong' }, { limitations: ['SECRET'] },
    { evidence: ['SECRET'] }, { calibration_version: 'fake' }, { threshold: .5 }, { model_activated: true }]) {
    assert.equal(validResearchResult({ ...good, ...change }, profile, 'id', false), false);
  }
  assert.ok(validResearchResult({ ...good, score: .9, predicted_label: 'PHISHING', risk_level: 'HIGH_RISK' }, profile, 'id', false));
});

test('research gateway authentication, readiness, validation, bounded responses, errors and timeout', async () => {
  let mode = 'success', calls = 0;
  const upstream = createServer(async (req, res) => {
    calls++; assert.equal(req.headers['x-service-token'], serviceToken); assert.equal(req.headers['x-research-token'], undefined);
    const id = String(req.headers['x-request-id']); res.setHeader('Content-Type', 'application/json');
    if (mode === 'timeout') { await new Promise(r => setTimeout(r, 250)); }
    if (mode === 'oversized') { res.end(' '.repeat(65537)); return; }
    if (mode === 'redirect') { res.writeHead(302, { Location: '/other' }); res.end(); return; }
    if (mode === 'invalid-json') { res.end('{'); return; }
    if (mode === 'validation') { res.statusCode = 422; res.end(JSON.stringify({ request_id: id, error: { code: 'INVALID_URL', message: 'SECRET' } })); return; }
    if (mode === 'unauthorized') { res.statusCode = 401; res.end(JSON.stringify({ detail: 'SECRET' })); return; }
    if (mode === 'notready') { res.statusCode = 503; res.end(JSON.stringify({ request_id: id, error: { code: 'MODEL_NOT_READY', message: 'SECRET' } })); return; }
    const data = result(id, req.url?.endsWith('/ready'));
    res.end(JSON.stringify(mode === 'wrong-policy' ? { ...data, risk_level: 'SAFE' } : data));
  });
  const aiUrl = await listen(upstream); const app = express();
  app.use('/api/v1/research', createResearchRouter({ enabled: true, aiUrl, serviceToken, clientToken, profile, timeoutMs: 100 }));
  const gateway = createServer(app); const base = await listen(gateway);
  const url = base + '/api/v1/research/url/predict';
  const post = (body: string = '{"url":"https://example.com/?SECRET"}', extra = {}) => fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Research-Token': clientToken, ...extra }, body
  });
  try {
    assert.equal((await fetch(url, { method: 'POST' })).status, 401); assert.equal(calls, 0);
    assert.equal((await post(undefined, { Origin: 'http://evil.test' })).status, 403); assert.equal(calls, 0);
    for (const [body, status] of [['{', 400], ['{"url":1}', 422], ['{"url":"a","extra":1}', 422], ['{"url":"' + 'x'.repeat(4097) + '"}', 422], [' '.repeat(65537), 413]] as const) {
      const response = await post(body); assert.equal(response.status, status); assert.equal(calls, 0);
    }
    assert.equal((await post('{}', { 'Content-Type': 'text/plain' })).status, 415);
    let response = await fetch(base + '/api/v1/research/ready', { headers: { 'X-Research-Token': clientToken } });
    assert.equal(response.status, 200); assert.equal((await response.json()).status, 'ready');
    response = await post(); assert.equal(response.status, 200);
    const data = await response.json(); assert.equal(data.request_id, response.headers.get('x-request-id'));
    assert.equal(response.headers.get('cache-control'), 'no-store'); assert.ok(!JSON.stringify(data).includes('SECRET'));
    for (const [nextMode, status] of [['wrong-policy', 502], ['oversized', 502], ['invalid-json', 502], ['validation', 422], ['unauthorized', 502], ['notready', 503], ['redirect', 503], ['timeout', 504]] as const) {
      mode = nextMode; const r = await post(); assert.equal(r.status, status, mode); assert.ok(!(await r.text()).includes('SECRET'));
    }
  } finally { await close(gateway); await close(upstream); }
});

test('research single admission and operator rate limit', async () => {
  let release: () => void = () => {}; let entered: () => void = () => {};
  const seen = new Promise<void>(r => { entered = r; }); const wait = new Promise<void>(r => { release = r; });
  let calls = 0;
  const upstream = createServer(async (req, res) => {
    calls++; entered(); await wait; res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(result(String(req.headers['x-request-id']))));
  });
  const aiUrl = await listen(upstream); const app = express();
  app.use('/research', createResearchRouter({ enabled: true, aiUrl, serviceToken, clientToken, profile, rateLimit: 2, queueCapacity: 0 }));
  const gateway = createServer(app); const base = await listen(gateway);
  const post = () => fetch(base + '/research/url/predict', { method: 'POST', headers: { 'X-Research-Token': clientToken, 'Content-Type': 'application/json' }, body: '{"url":"https://example.com"}' });
  try {
    const first = post(); await seen;
    const second = await post(); assert.equal(second.status, 503); assert.equal((await second.json()).error.code, 'INFERENCE_BUSY');
    assert.equal(calls, 1); release(); assert.equal((await first).status, 200);
    const third = await post(); assert.equal(third.status, 429); assert.ok(third.headers.get('retry-after'));
  } finally { release(); await close(gateway); await close(upstream); }
});

test('disabled router and fail-closed configuration', async () => {
  assert.throws(() => createResearchRouter({ enabled: true, profile, serviceToken, clientToken, aiUrl: 'https://external.test' }), /RESEARCH_CONFIG_INVALID/);
  assert.throws(() => createResearchRouter({ enabled: true, profile, serviceToken, clientToken: serviceToken, aiUrl: 'http://127.0.0.1:8001' }), /RESEARCH_CONFIG_INVALID/);
  const app = express(); app.use('/research', createResearchRouter({ enabled: false }));
  const server = createServer(app); const base = await listen(server);
  try { assert.equal((await fetch(base + '/research/ready')).status, 404); } finally { await close(server); }
});

test('active disconnect drains upstream before next queued inference', async () => {
  const { request } = await import('node:http');
  let entered: () => void = () => {}, release: () => void = () => {};
  const seen = new Promise<void>(r => { entered = r; });
  const wait = new Promise<void>(r => { release = r; });
  let calls = 0, prematureAbort = false;
  const upstream = createServer(async (req, res) => {
    calls++; res.on('close', () => { if (!res.writableEnded) prematureAbort = true; });
    if (calls === 1) { entered(); await wait; }
    assert.ok(Number(req.headers['x-inference-timeout-ms']) > 0);
    assert.ok(Number(req.headers['x-inference-timeout-ms']) <= 8000);
    res.setHeader('Content-Type','application/json'); res.end(JSON.stringify(result(String(req.headers['x-request-id']))));
  });
  const aiUrl = await listen(upstream); const app = express();
  app.use('/research', createResearchRouter({ enabled: true, aiUrl, serviceToken, clientToken, profile }));
  const gateway = createServer(app); const base = await listen(gateway);
  const caller = request(base + '/research/url/predict', { method: 'POST', headers: { 'X-Research-Token': clientToken, 'Content-Type': 'application/json' } });
  caller.on('error', () => {});
  try {
    caller.end('{"url":"https://example.com"}'); await seen; caller.destroy();
    const second = fetch(base + '/research/url/predict', { method:'POST', headers:{'X-Research-Token':clientToken,'Content-Type':'application/json'},body:'{"url":"https://example.com"}' });
    await new Promise(r => setTimeout(r, 30)); assert.equal(calls, 1); assert.equal(prematureAbort, false);
    release(); assert.equal((await second).status,200); assert.equal(calls,2);
  } finally { release(); caller.destroy(); await close(gateway); await close(upstream); }
});

test('four overlapping predictions succeed serially; fifth is rejected when queue full', async () => {
  let entered: () => void = () => {}, release: () => void = () => {};
  const seen = new Promise<void>(r => { entered = r; }), wait = new Promise<void>(r => { release = r; });
  let calls=0, active=0, peak=0;
  const upstream = createServer(async (req,res) => {
    calls++; active++; peak=Math.max(peak,active);
    if(calls===1){entered();await wait;}
    active--;res.setHeader('Content-Type','application/json');res.end(JSON.stringify(result(String(req.headers['x-request-id']))));
  });
  const aiUrl=await listen(upstream);const app=express();
  app.use('/research',createResearchRouter({enabled:true,aiUrl,serviceToken,clientToken,profile}));
  const gateway=createServer(app),base=await listen(gateway);
  const post=()=>fetch(base+'/research/url/predict',{method:'POST',headers:{'X-Research-Token':clientToken,'Content-Type':'application/json'},body:'{"url":"https://example.com"}'});
  try {
    const first=post();await seen;
    const rest=[post(),post(),post(),post()];const rejected=await Promise.race(rest);
    assert.equal(rejected.status,503);assert.equal((await rejected.clone().json()).error.code,'INFERENCE_BUSY');
    release();const results=await Promise.all([first,...rest]);
    assert.equal(results.filter(r=>r.status===200).length,4);assert.equal(calls,4);assert.equal(peak,1);
    assert.ok(results.every(r=>r.headers.get('x-research-scheduler')==='bounded-fifo-v1'));
  } finally {release();await close(gateway);await close(upstream);}
});

test('queued request deadline is not reset and near-expired request never reaches AI', async () => {
  let entered: () => void = () => {}; const seen=new Promise<void>(r=>{entered=r;}); let calls=0;
  const upstream=createServer(()=>{calls++;entered();});
  const aiUrl=await listen(upstream);const app=express();
  app.use('/research',createResearchRouter({enabled:true,aiUrl,serviceToken,clientToken,profile,timeoutMs:100}));
  const gateway=createServer(app),base=await listen(gateway);
  const post=()=>fetch(base+'/research/url/predict',{method:'POST',headers:{'X-Research-Token':clientToken,'Content-Type':'application/json'},body:'{"url":"https://example.com"}'});
  try {
    const first=post();await seen;const second=post();
    const replies=await Promise.all([first,second]);assert.deepEqual(replies.map(r=>r.status),[504,504]);assert.equal(calls,1);
  } finally {await close(gateway);await close(upstream);}
});

test('worker budget shrinks by time already spent queued', async () => {
  let entered: () => void = () => {}, release: () => void = () => {};
  const seen=new Promise<void>(r=>{entered=r;}),wait=new Promise<void>(r=>{release=r;});const budgets:number[]=[];
  const upstream=createServer(async(req,res)=>{
    budgets.push(Number(req.headers['x-inference-timeout-ms']));
    if(budgets.length===1){entered();await wait;}
    res.setHeader('Content-Type','application/json');res.end(JSON.stringify(result(String(req.headers['x-request-id']))));
  });
  const aiUrl=await listen(upstream);const app=express();
  app.use('/research',createResearchRouter({enabled:true,aiUrl,serviceToken,clientToken,profile,timeoutMs:1000}));
  const gateway=createServer(app),base=await listen(gateway);
  const post=()=>fetch(base+'/research/url/predict',{method:'POST',headers:{'X-Research-Token':clientToken,'Content-Type':'application/json'},body:'{"url":"https://example.com"}'});
  try {
    const first=post();await seen;const second=post();await new Promise(r=>setTimeout(r,100));release();
    assert.deepEqual((await Promise.all([first,second])).map(r=>r.status),[200,200]);
    assert.equal(budgets.length,2);assert.ok(budgets[1]!<budgets[0]!-50);
  } finally {release();await close(gateway);await close(upstream);}
});
