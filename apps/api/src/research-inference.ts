import { ResearchQueue, QueueError } from './research-queue.js';
import { randomUUID, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import express, { type ErrorRequestHandler } from 'express';

type RecordValue = Record<string, unknown>;
const hashes = ['artifact_set_id', 'model_sha256', 'plan_sha256', 'artifact_manifest_sha256'];
const identity = [...hashes, 'threshold', 'model_name', 'policy_version'];
const limitations = ['Chỉ là suy luận nghiên cứu, chưa xác minh website.',
  'Điểm dưới ngưỡng không chứng minh URL an toàn.',
  'Không truy cập website, DNS hoặc chuyển hướng; chưa có SHAP.'];
const record = (v: unknown): v is RecordValue => typeof v === 'object' && v !== null && !Array.isArray(v);
const exact = (v: RecordValue, keys: string[]) => Object.keys(v).length === keys.length && keys.every(k => Object.hasOwn(v, k));
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export function validProfile(v: unknown): v is RecordValue {
  return record(v) && exact(v, ['schema_version', ...identity]) && v.schema_version === 'url-research-profile-v1' &&
    v.model_name === 'character_lr' && v.policy_version === 'url-research-review-v1' &&
    hashes.every(k => typeof v[k] === 'string' && /^[0-9a-f]{64}$/.test(v[k] as string)) &&
    typeof v.threshold === 'number' && Number.isFinite(v.threshold) && v.threshold >= 0;
}

export function validResearchResult(v: unknown, profile: RecordValue, requestId: string, ready: boolean): v is RecordValue {
  if (!record(v) || v.request_id !== requestId || !identity.every(k => v[k] === profile[k]) ||
      v.model_loaded !== true || v.model_activated !== false || v.deployment_approved !== false) return false;
  const base = ['schema_version', 'request_id', ...identity, 'model_loaded', 'model_activated', 'deployment_approved'];
  if (ready) return exact(v, [...base, 'status']) && v.schema_version === 'url-research-ready-v1' && v.status === 'ready';
  if (!exact(v, [...base, 'stage', 'task_type', 'score', 'score_type', 'calibration_version', 'predicted_label',
    'risk_level', 'explanation_status', 'evidence', 'limitations']) || typeof v.score !== 'number' ||
    !Number.isFinite(v.score) || v.score < 0 || v.score > 1) return false;
  const positive = v.score >= Number(profile.threshold);
  return v.schema_version === 'url-research-inference-v1' && v.stage === 'HTTP_RESEARCH_INFERENCE' &&
    v.task_type === 'PHISHING_DETECTION' && v.score_type === 'MODEL_SCORE' && v.calibration_version === null &&
    v.predicted_label === (positive ? 'PHISHING' : 'LEGITIMATE') &&
    v.risk_level === (positive ? 'HIGH_RISK' : 'NEEDS_REVIEW') && v.explanation_status === 'UNAVAILABLE' &&
    same(v.evidence, []) && same(v.limitations, limitations);
}

type Options = { enabled?: boolean; aiUrl?: string; serviceToken?: string; clientToken?: string;
  profile?: unknown; timeoutMs?: number; rateLimit?: number; queueCapacity?: number };

async function boundedJSON(response: Response): Promise<unknown> {
  if (!response.headers.get('content-type')?.toLowerCase().startsWith('application/json') || !response.body) throw new Error('CONTRACT');
  const reader = response.body.getReader(); let size = 0; const chunks: Uint8Array[] = [];
  try {
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      size += value.length; if (size > 65536) throw new Error('CONTRACT'); chunks.push(value);
    }
  } catch (error) { await reader.cancel().catch(() => {}); throw error; }
  finally { reader.releaseLock(); }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new Error('CONTRACT'); }
}

// Authenticated local research only. No sessions, scan persistence or production release implied.
export function createResearchRouter(options: Options = {}) {
  const router = express.Router();
  if (!(options.enabled ?? process.env.RESEARCH_INFERENCE_ENABLED === '1')) return router;
  const aiUrl = options.aiUrl ?? process.env.RESEARCH_AI_URL;
  const serviceToken = options.serviceToken ?? process.env.RESEARCH_SERVICE_TOKEN ?? '';
  const clientToken = options.clientToken ?? process.env.RESEARCH_CLIENT_TOKEN ?? '';
  const timeoutMs = options.timeoutMs ?? 10000;
  const rateLimit = options.rateLimit ?? 60;
  let profile: unknown;
  try { profile = options.profile ?? JSON.parse(readFileSync(process.env.RESEARCH_PROFILE_PATH ?? '', 'utf8')); }
  catch { throw new Error('RESEARCH_CONFIG_INVALID'); }
  if (!validProfile(profile) || !/^[A-Za-z0-9_-]{32,128}$/.test(serviceToken) ||
      !/^[A-Za-z0-9_-]{32,128}$/.test(clientToken) || serviceToken === clientToken ||
      !Number.isInteger(timeoutMs) || timeoutMs < 1 || !Number.isInteger(rateLimit) || rateLimit < 1) throw new Error('RESEARCH_CONFIG_INVALID');
  const pinned = Object.freeze({ ...profile });
  let target: URL;
  try { target = new URL(aiUrl ?? ''); } catch { throw new Error('RESEARCH_CONFIG_INVALID'); }
  if (target.protocol !== 'http:' || !['127.0.0.1', '[::1]', 'localhost'].includes(target.hostname) ||
      target.username || target.password || target.search || target.hash || target.pathname !== '/') throw new Error('RESEARCH_CONFIG_INVALID');
  const queue = new ResearchQueue(options.queueCapacity ?? 3);
  let count = 0; let until = 0;
  const error = (id: string, code: string) => ({ request_id: id, error: { code, message: 'Không thể xử lý yêu cầu suy luận nghiên cứu.' } });
  router.use((req, res, next) => {
    res.locals.requestId = randomUUID(); res.set('X-Request-ID', res.locals.requestId); res.set('Cache-Control', 'no-store'); res.set('X-Research-Scheduler', 'bounded-fifo-v1');
    const token = req.get('X-Research-Token') ?? '';
    if (Buffer.byteLength(token) !== Buffer.byteLength(clientToken) || !timingSafeEqual(Buffer.from(token), Buffer.from(clientToken))) {
      res.status(401).json(error(res.locals.requestId, 'UNAUTHORIZED')); return;
    }
    if (req.get('Origin') !== undefined) { res.status(403).json(error(res.locals.requestId, 'ORIGIN_NOT_ALLOWED')); return; }
    const now = Date.now(); if (now >= until) { until = now + 60000; count = 0; }
    if (++count > rateLimit) {
      res.set('Retry-After', String(Math.ceil((until - now) / 1000)));
      res.status(429).json(error(res.locals.requestId, 'RATE_LIMITED')); return;
    }
    next();
  });
  const forward = (ready: boolean): express.RequestHandler => async (req, res) => {
    const id: string = res.locals.requestId;
    if (!ready && (!record(req.body) || !exact(req.body, ['url']) || typeof req.body.url !== 'string' ||
        Array.from(req.body.url).length < 1 || Array.from(req.body.url).length > 4096)) {
      res.status(422).json(error(id, 'INVALID_INPUT')); return;
    }
    const deadline = performance.now() + timeoutMs;
    const abort = new AbortController();
    const closed = () => { if (!res.writableEnded) abort.abort(); };
    res.on('close', closed);
    if (res.destroyed) abort.abort();
    const deadlineSignal = AbortSignal.timeout(timeoutMs);
    // A disconnected active prediction retains its lease until upstream settles/deadline.
    const signal = ready ? AbortSignal.any([deadlineSignal, abort.signal]) : deadlineSignal;
    let release: (() => void) | undefined;
    try {
      if (!ready) release = await queue.acquire(deadline, abort.signal);
      if (res.destroyed) return;
      const remaining = Math.floor(deadline - performance.now());
      const reserve = Math.min(1000, Math.max(1, Math.floor(timeoutMs / 10)));
      if (remaining <= reserve) throw new QueueError('AI_TIMEOUT');
      const workerBudget = Math.min(8000, remaining - reserve);
      const response = await fetch(new URL(ready ? '/internal/v1/research/ready' : '/internal/v1/research/url/predict', target), {
        method: ready ? 'GET' : 'POST', redirect: 'error', signal,
        headers: { 'X-Service-Token': serviceToken, 'X-Request-ID': id, ...(!ready ? { 'Content-Type': 'application/json', 'X-Inference-Timeout-Ms': String(workerBudget) } : {}) },
        ...(!ready ? { body: JSON.stringify({ url: req.body.url }) } : {})
      });
      const data = await boundedJSON(response);
      if (!response.ok) {
        const codes: Record<string, number> = { INVALID_URL: 422, INVALID_INPUT: 422, MODEL_NOT_READY: 503,
          MODEL_LOAD_FAILED: 503, RESEARCH_DISABLED: 503, INFERENCE_BUSY: 503, INFERENCE_FAILED: 503, AI_TIMEOUT: 504, MODEL_OUTPUT_INVALID: 502 };
        if (!record(data) || !exact(data, ['request_id', 'error']) || data.request_id !== id || !record(data.error) ||
            typeof data.error.code !== 'string' || !Object.hasOwn(codes, data.error.code) || codes[data.error.code] !== response.status) throw new Error('CONTRACT');
        if (data.error.code === 'INFERENCE_BUSY') res.set('Retry-After', '1');
        res.status(response.status).json(error(id, data.error.code)); return;
      }
      if (!validResearchResult(data, pinned, id, ready)) throw new Error('CONTRACT');
      res.json(data);
    } catch (caught: unknown) {
      if (res.destroyed) return;
      if (caught instanceof QueueError) {
        if (caught.code === 'CLIENT_CANCELLED') return;
        if (caught.code === 'INFERENCE_BUSY') res.set('Retry-After', '1');
        res.status(caught.code === 'AI_TIMEOUT' ? 504 : 503).json(error(id, caught.code)); return;
      }
      const timedOut = deadlineSignal.aborted;
      const code = timedOut ? 'AI_TIMEOUT' : caught instanceof Error && caught.message === 'CONTRACT' ? 'AI_CONTRACT_ERROR' : 'AI_UNAVAILABLE';
      res.status(timedOut ? 504 : code === 'AI_CONTRACT_ERROR' ? 502 : 503).json(error(id, code));
    } finally {
      res.off('close', closed); release?.();
    }
  };
  router.get('/ready', forward(true));
  router.post('/url/predict', (req, res, next) => {
    if (!req.is('application/json') || (req.get('Content-Encoding') ?? 'identity') !== 'identity') {
      res.status(415).json(error(res.locals.requestId, 'UNSUPPORTED_MEDIA_TYPE')); return;
    }
    next();
  }, express.json({ limit: '64kb', strict: true, inflate: false }), forward(false));
  const bodyError: ErrorRequestHandler = (err: unknown, _req, res, _next) => {
    const type = record(err) ? err.type : '';
    const status = type === 'entity.too.large' ? 413 : type === 'entity.parse.failed' ? 400 :
      type === 'charset.unsupported' || type === 'encoding.unsupported' ? 415 : 500;
    res.status(status).json(error(res.locals.requestId, status === 413 ? 'BODY_TOO_LARGE' : status === 400 ? 'INVALID_JSON' : status === 415 ? 'UNSUPPORTED_MEDIA_TYPE' : 'INTERNAL_ERROR'));
  };
  router.use(bodyError);
  return router;
}
