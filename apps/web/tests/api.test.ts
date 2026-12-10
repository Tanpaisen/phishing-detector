import test from 'node:test';
import assert from 'node:assert/strict';
import { parseResult, errorMessage } from '../src/api.ts';
const fixture = { schema_version: 'url-research-inference-v1', stage: 'HTTP_RESEARCH_INFERENCE',
 task_type: 'PHISHING_DETECTION', score_type: 'MODEL_SCORE', calibration_version: null, model_loaded: true,
 model_activated: false, deployment_approved: false, explanation_status: 'UNAVAILABLE', evidence: [],
 score: .2, threshold: .9, model_name: 'character_lr', policy_version: 'url-research-review-v1',
 request_id: '00000000-0000-4000-8000-000000000000', model_sha256: 'a'.repeat(64),
 risk_level: 'NEEDS_REVIEW', predicted_label: 'LEGITIMATE' };
test('below threshold stays needs review; threshold equality is high risk', () => {
 assert.equal(parseResult(fixture).risk_level, 'NEEDS_REVIEW');
 assert.equal(parseResult({ ...fixture, score: .9, risk_level: 'HIGH_RISK', predicted_label: 'PHISHING' }).risk_level, 'HIGH_RISK');
});
test('rejects inconsistent results, probabilities, activation and fake evidence', () => {
 for (const changes of [{ risk_level: 'LOW_RISK' }, { predicted_label: 'PHISHING' }, { score: NaN }, { score: 1.1 },
   { deployment_approved: true }, { score_type: 'PROBABILITY' }, { evidence: ['verified'] }, { model_loaded: false }]) {
   assert.throws(() => parseResult({ ...fixture, ...changes }), /AI_CONTRACT_ERROR/);
 }
});
test('unknown errors never echo untrusted error text or input', () => {
 assert.equal(errorMessage('https://secret.example/token'), errorMessage('UNKNOWN'));
 assert.match(errorMessage('RATE_LIMITED'), /giới hạn/);
 assert.match(errorMessage('INFERENCE_BUSY'), /Hàng đợi/);
 assert.match(errorMessage('AI_TIMEOUT'), /Chưa có kết luận/);
});
