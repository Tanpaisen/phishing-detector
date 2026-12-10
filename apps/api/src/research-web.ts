import express from 'express';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// Local operator UI only: not a public authentication mechanism.
export function createResearchWeb(router: express.Router, options: {
  enabled?: boolean; port?: number; clientToken?: string; dist?: string;
} = {}) {
  const web = express.Router();
  if (!(options.enabled ?? process.env.RESEARCH_WEB_ENABLED === '1')) return web;
  const port = options.port ?? Number(process.env.PORT ?? 3001);
  const token = options.clientToken ?? process.env.RESEARCH_CLIENT_TOKEN ?? '';
  const dist = options.dist ?? fileURLToPath(new URL('../../web/dist/', import.meta.url));
  if (!Number.isInteger(port) || port < 1 || port > 65535 || !/^[A-Za-z0-9_-]{32,128}$/.test(token)) {
    throw new Error('RESEARCH_WEB_CONFIG_INVALID');
  }
  if (!existsSync(`${dist}/index.html`)) throw new Error('RESEARCH_WEB_BUILD_REQUIRED');
  const host = `127.0.0.1:${port}`;
  const origin = `http://${host}`;
  web.use((req, res, next) => {
    res.set({ 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
      'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'" });
    const remote = req.socket.remoteAddress;
    // A top-level link may originate on another site. Only the UI document can opt out.
    const documentNavigation = req.method === 'GET' && ['/', '/index.html'].includes(req.path) &&
      req.get('Sec-Fetch-Mode') === 'navigate' && req.get('Sec-Fetch-Dest') === 'document';
    if (!['127.0.0.1', '::ffff:127.0.0.1', '::1'].includes(remote ?? '') || req.get('Host') !== host ||
        (req.get('Origin') !== undefined && req.get('Origin') !== origin) ||
        (!documentNavigation && req.get('Sec-Fetch-Site') !== undefined && !['same-origin', 'none'].includes(req.get('Sec-Fetch-Site')!))) {
      res.status(403).json({ error: { code: 'WEB_ORIGIN_DENIED' } }); return;
    }
    next();
  });
  web.use('/api', (req, res, next) => {
    if (!((req.method === 'GET' && req.url === '/ready') ||
          (req.method === 'POST' && req.url === '/url/predict'))) {
      res.status(404).json({ error: { code: 'WEB_ROUTE_NOT_FOUND' } }); return;
    }
    if (req.get('X-Research-Web') !== '1' || (req.method === 'POST' && req.get('Origin') !== origin)) {
      res.status(403).json({ error: { code: 'WEB_ORIGIN_DENIED' } }); return;
    }
    // Only after host, method, origin and custom-header checks. Never send this secret to the browser.
    req.headers['x-research-token'] = token;
    delete req.headers.origin;
    next();
  }, router);
  web.use(express.static(dist, { index: 'index.html', dotfiles: 'deny', etag: false, maxAge: 0 }));
  return web;
}
