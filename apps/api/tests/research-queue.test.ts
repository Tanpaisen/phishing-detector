import assert from 'node:assert/strict';
import test from 'node:test';
import { ResearchQueue } from '../src/research-queue.js';
const signal = () => new AbortController().signal;
const deadline = () => performance.now() + 5000;

test('FIFO capacity is one active plus three waiting; releases are idempotent', async () => {
  const queue = new ResearchQueue(3), order: number[] = [];
  const first = await queue.acquire(deadline(), signal());
  const waiting = [1,2,3].map(i => queue.acquire(deadline(), signal()).then(release => { order.push(i); return release; }));
  await assert.rejects(queue.acquire(deadline(), signal()), /INFERENCE_BUSY/);
  first(); const second = await waiting[0]!;
  first(); await Promise.resolve(); assert.deepEqual(order, [1]);
  second(); (await waiting[1]!)(); (await waiting[2]!)();
  assert.deepEqual(order, [1,2,3]); (await queue.acquire(deadline(), signal()))();
});

test('cancelled or expired waiters are removed without consuming active slot', async () => {
  const queue = new ResearchQueue(2), abort = new AbortController();
  const first = await queue.acquire(deadline(), signal());
  const cancelled = queue.acquire(deadline(), abort.signal); const cancelCheck = assert.rejects(cancelled, /CLIENT_CANCELLED/);
  abort.abort(); await cancelCheck;
  const expired = queue.acquire(performance.now() + 15, signal()); await assert.rejects(expired, /AI_TIMEOUT/);
  const next = queue.acquire(deadline(), signal()); first(); (await next)();
});

test('expired and disconnected requests are never granted even on idle queue', async () => {
  const queue = new ResearchQueue(), controller = new AbortController(); controller.abort();
  await assert.rejects(queue.acquire(deadline(), controller.signal), /CLIENT_CANCELLED/);
  await assert.rejects(queue.acquire(performance.now()-1, signal()), /AI_TIMEOUT/);
});
