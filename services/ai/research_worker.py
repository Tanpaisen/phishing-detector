"""One spawned research inference worker; bounded admission and process deadline."""
import multiprocessing as mp
from pathlib import Path
import sys
import threading

TRAINING = Path(__file__).resolve().parents[1] / 'training'


class WorkerError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def worker_main(pipe, artifact_run, manifest_sha256):
    # Only executed in the child; the ASGI process never loads joblib/ML itself.
    sys.path.insert(0, str(TRAINING))
    try:
        from infer_frozen_url import OfflineURLInference, InferenceError
        engine = OfflineURLInference(artifact_run, manifest_sha256)
        pipe.send(('ready', {**engine._identity, 'threshold': engine._threshold}))
        while True:
            item = pipe.recv()
            if item is None:
                break
            try:
                pipe.send(('result', engine.predict(item)))
            except InferenceError as error:
                pipe.send(('error', error.code))
            except Exception:
                pipe.send(('error', 'INFERENCE_FAILED'))
    except (EOFError, BrokenPipeError):
        pass
    except Exception:
        try:pipe.send(('error', 'MODEL_LOAD_FAILED'))
        except Exception:pass
    finally:
        pipe.close()


class ResearchWorker:
    def __init__(self, artifact_run, profile, timeout=8.0, load_timeout=60.0, target=worker_main):
        self.artifact_run = str(artifact_run)
        self.profile = dict(profile)
        self.timeout = timeout
        self.load_timeout = load_timeout
        self.target = target
        self._gate = threading.Lock()
        self._process = None
        self._pipe = None
        self.ready = False

    def start(self):
        if self._process is not None:
            raise WorkerError('WORKER_ALREADY_STARTED')
        context = mp.get_context('spawn')  # Windows-compatible; no forked BLAS state.
        parent, child = context.Pipe()
        self._pipe = parent
        self._process = context.Process(target=self.target,
            args=(child, self.artifact_run, self.profile['artifact_manifest_sha256']), daemon=True)
        try:
            self._process.start()
            child.close()
            if not parent.poll(self.load_timeout):
                raise WorkerError('MODEL_LOAD_TIMEOUT')
            kind, value = parent.recv()
            expected = {k:self.profile[k] for k in ('artifact_set_id','model_sha256','plan_sha256','artifact_manifest_sha256','threshold')}
            if kind != 'ready' or value != expected:
                raise WorkerError('MODEL_LOAD_FAILED')
            self.ready = True
        except Exception as error:
            child.close()
            self.stop()
            raise WorkerError(error.code if isinstance(error,WorkerError) else 'MODEL_LOAD_FAILED') from None

    def available(self):
        return self.ready and self._process is not None and self._process.is_alive()

    def predict(self, url, timeout=None):
        budget = self.timeout if timeout is None else min(self.timeout, timeout)
        if not isinstance(budget, (int, float)) or not 0 < budget <= self.timeout:
            raise WorkerError('INVALID_DEADLINE')
        if not self._gate.acquire(blocking=False):
            raise WorkerError('INFERENCE_BUSY')
        try:
            if not self.available():raise WorkerError('MODEL_NOT_READY')
            self._pipe.send(url)
            if not self._pipe.poll(budget):
                # Do not release admission while an unbounded background prediction continues.
                self.stop()
                raise WorkerError('AI_TIMEOUT')
            kind,value = self._pipe.recv()
            if kind == 'error' and value == 'INVALID_URL':raise WorkerError('INVALID_URL')
            if kind != 'result':
                self.stop();raise WorkerError('INFERENCE_FAILED')
            return value
        except WorkerError:
            raise
        except Exception:
            self.stop();raise WorkerError('INFERENCE_FAILED') from None
        finally:
            self._gate.release()

    def stop(self):
        self.ready = False
        process = self._process
        if process is not None and process.pid is not None:
            if process.is_alive():process.terminate()
            process.join(timeout=0.25)
            if process.is_alive():
                process.kill();process.join(timeout=0.25)
        if self._pipe is not None:
            try:self._pipe.close()
            except OSError:pass
