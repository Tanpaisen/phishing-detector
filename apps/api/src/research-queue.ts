// One active lease, at most three FIFO waiters; no URL or body retained here.
export class QueueError extends Error {
  constructor(public readonly code: 'INFERENCE_BUSY' | 'AI_TIMEOUT' | 'CLIENT_CANCELLED') { super(code); }
}
type Release = () => void;
type Waiter = { deadline: number; signal: AbortSignal; grant: (release: Release) => void;
  reject: (error: QueueError) => void; cleanup: () => void };
export class ResearchQueue {
  private active = false;
  private waiting: Waiter[] = [];
  constructor(private readonly capacity = 3) {
    if (!Number.isInteger(capacity) || capacity < 0) throw new Error('INVALID_QUEUE_CAPACITY');
  }
  acquire(deadline: number, signal: AbortSignal): Promise<Release> {
    if (signal.aborted) return Promise.reject(new QueueError('CLIENT_CANCELLED'));
    if (performance.now() >= deadline) return Promise.reject(new QueueError('AI_TIMEOUT'));
    if (!this.active) { this.active = true; return Promise.resolve(this.lease()); }
    if (this.waiting.length >= this.capacity) return Promise.reject(new QueueError('INFERENCE_BUSY'));
    return new Promise((resolve, reject) => {
      const remove = (code: 'AI_TIMEOUT' | 'CLIENT_CANCELLED') => {
        const index = this.waiting.indexOf(entry);
        if (index < 0) return;
        this.waiting.splice(index, 1); entry.cleanup(); reject(new QueueError(code));
      };
      const cancelled = () => remove('CLIENT_CANCELLED');
      const timer = setTimeout(() => remove('AI_TIMEOUT'), Math.max(0, deadline - performance.now()));
      const entry: Waiter = { deadline, signal, grant: resolve, reject,
        cleanup: () => { clearTimeout(timer); signal.removeEventListener('abort', cancelled); } };
      this.waiting.push(entry); signal.addEventListener('abort', cancelled, { once: true });
    });
  }
  private lease(): Release {
    let released = false;
    return () => {
      if (released) return;
      released = true;
      while (this.waiting.length) {
        const next = this.waiting.shift()!; next.cleanup();
        if (next.signal.aborted) { next.reject(new QueueError('CLIENT_CANCELLED')); continue; }
        if (performance.now() >= next.deadline) { next.reject(new QueueError('AI_TIMEOUT')); continue; }
        next.grant(this.lease()); return;
      }
      this.active = false;
    };
  }
}
