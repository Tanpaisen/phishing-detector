"""G1.18 offline research inference. No dataset access, fitting or API activation."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import threading
import uuid
import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits
import evaluate_frozen_urls as frozen
from artifact_code_compat import code_matches

m = frozen.m
VERSION = 'url-offline-inference-v1'
POLICY_VERSION = 'url-research-review-v1'
MAX_ARTIFACT_BYTES = 256 * 1024 * 1024
MAX_LINE_BYTES = 65536
# threadpool_limits affects the process, so concurrent engines share this gate.
_INFERENCE_GATE = threading.Lock()


class InferenceError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(condition, code='ARTIFACT_METADATA_INVALID'):
    if not condition:
        raise InferenceError(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixed_file(root, name):
    path = root / name
    require(not path.is_symlink() and path.is_file() and path.resolve().parent == root,
            'ARTIFACT_FILE_INVALID')
    return path


def checked_bytes(root, name, expected, limit):
    require(isinstance(expected, str) and re.fullmatch('[0-9a-f]{64}', expected) is not None)
    path = fixed_file(root, name)
    with path.open('rb') as stream:
        value = stream.read(limit + 1)
    require(len(value) <= limit, 'ARTIFACT_TOO_LARGE')
    require(digest(value) == expected, 'ARTIFACT_CHECKSUM_MISMATCH')
    return value


def decision(score, threshold):
    require(type(score) in (int, float) and math.isfinite(score) and 0 <= score <= 1,
            'MODEL_OUTPUT_INVALID')
    # Frozen threshold can exceed 1 for a reject-all point; never clamp it.
    require(type(threshold) in (int, float) and math.isfinite(threshold) and threshold >= 0)
    positive = score >= threshold
    return {'predicted_label': 'PHISHING' if positive else 'LEGITIMATE',
            'risk_level': 'HIGH_RISK' if positive else 'NEEDS_REVIEW'}


def metadata(root, expected_manifest_sha256):
    manifest_bytes = checked_bytes(root, 'manifest.json', expected_manifest_sha256, 1024*1024)
    manifest = json.loads(manifest_bytes)
    require(manifest['version'] == m.VERSION and manifest['model_filenames'] == m.FILENAMES)
    require(set(manifest['files']) == {'report.json', 'evaluation-plan.json', *m.FILENAMES.values()})
    plan_bytes = checked_bytes(root, 'evaluation-plan.json', manifest['files']['evaluation-plan.json'], 4*1024*1024)
    report = json.loads(checked_bytes(root, 'report.json', manifest['files']['report.json'], 4*1024*1024))
    plan = json.loads(plan_bytes)
    require(manifest['runtime'] == plan['runtime'] == report['runtime'] == m.base.environment(), 'RUNTIME_MISMATCH')
    require(manifest['plan_sha256'] == report['plan_sha256'] == digest(plan_bytes))
    require(plan['candidate'] == 'character_lr' and plan['primary_operating_point'] == '0.01')
    require(plan['prediction_rule'] == 'MODEL_SCORE >= frozen threshold')
    require(plan['representation_version'] == m.g13.stable.VERSION)
    require(report['status'] == 'VALIDATED_ARTIFACTS_SEALED_RESEARCH_ONLY' and report['artifact_roundtrip_checked'] is True)
    require(report['positive_class'] == 1 and report['score_type'] == 'MODEL_SCORE' and report['calibration_version'] is None)
    for flag in ('threshold_search_performed','model_activated','deployment_approved','final_test_read','external_holdout_read','final_evaluation_started'):
        require(report[flag] is False)
    require(type(plan['workers']) is int and 1 <= plan['workers'] <= 4 and report['workers'] == plan['workers'])
    require(report['train_rows'] == plan['train_rows'])
    require(manifest['input_manifests_sha256'] == plan['input_manifests_sha256'])
    require(manifest['primary_sha256'] == plan['primary_source_sha256'])
    paths = frozen.code_paths()
    require(set(paths) == set(manifest['code_sha256']), 'CODE_MISMATCH')
    for name,path in paths.items():
        require(code_matches(name, path, manifest['code_sha256'][name]), 'CODE_MISMATCH')
    require(set(report['model_artifacts_sha256']) == set(m.FILENAMES))
    for name, filename in m.FILENAMES.items():
        require(report['model_artifacts_sha256'][name] == manifest['files'][filename])
        require(set(report['validation_after_reload'][name]) == set(m.freeze.SOURCES))
        for cap,point in plan['operating_points'][name].items():
            require(report['thresholds'][name][cap] == point['threshold'] == float.fromhex(point['threshold_hex']))
            for source in m.freeze.SOURCES:
                measured = report['validation_after_reload'][name][source]
                reference = plan['materialization_before_final_read']['reference_at_0_5'][name][source]
                require(measured['at_0_5']['confusion_matrix'] == reference['confusion_matrix'])
                for metric in ('average_precision','roc_auc'):
                    require(math.isclose(measured['at_0_5'][metric],reference[metric],rel_tol=0,abs_tol=1e-8))
                require(measured['frozen_operating_points'][cap]['threshold'] == point['threshold'])
                require(measured['frozen_operating_points'][cap]['confusion_matrix'] == point['validation_sources'][source]['confusion_matrix'])
    for key,value in plan['representation_fingerprints'].items():
        require(report['representation'][key] == value)
    identity = digest(json.dumps({'plan_sha256':manifest['plan_sha256'], 'models':report['model_artifacts_sha256']},sort_keys=True,separators=(',',':')).encode())
    require(identity == report['artifact_set_id'] == manifest['artifact_set_id'])
    threshold = plan['operating_points']['character_lr']['0.01']['threshold']
    decision(0.0, threshold)
    return manifest, plan


def validate_pipeline(pipeline, plan):
    require(type(pipeline) is Pipeline and list(pipeline.named_steps) == ['normalize','tfidf','classifier'])
    normalizer, vector, classifier = [pipeline.named_steps[k] for k in ('normalize','tfidf','classifier')]
    require(type(normalizer) is m.NormalizeURLTransformer and type(vector) is m.g13.TfidfVectorizer)
    require(type(classifier) is LogisticRegression and list(classifier.classes_) == [0,1])
    require(all(classifier.get_params()[k] == v for k,v in plan['classifier_params'].items()))
    params = vector.get_params()
    for key,value in plan['vectorizer_params'].items():
        actual = params[key]
        require((list(actual) if isinstance(actual,tuple) else actual) == value)
    vocab = json.dumps(sorted((term,int(index)) for term,index in vector.vocabulary_.items()),ensure_ascii=False,separators=(',',':')).encode()
    require(digest(vocab) == plan['representation_fingerprints']['vocabulary_sha256'])
    require(digest(np.asarray(vector.idf_,dtype='>f8').tobytes()) == plan['representation_fingerprints']['idf_sha256'])
    require(classifier.coef_.shape == (1,len(vector.vocabulary_)) and classifier.intercept_.shape == (1,))
    require(np.isfinite(classifier.coef_).all() and np.isfinite(classifier.intercept_).all())


class OfflineURLInference:
    """One immutable-by-convention, trusted artifact per engine; no registry UUID fabricated."""
    def __init__(self, artifact_run, expected_manifest_sha256):
        self._pipeline = None
        try:
            root = Path(artifact_run).resolve(strict=True)
            manifest, plan = metadata(root, expected_manifest_sha256)
            name = m.FILENAMES['character_lr']
            blob = checked_bytes(root, name, manifest['files'][name], MAX_ARTIFACT_BYTES)
            # Hash and deserialize the SAME bytes. Only a locally trusted manifest pin is accepted.
            pipeline = joblib.load(io.BytesIO(blob))
            validate_pipeline(pipeline, plan)
            # Detect code/metadata changes while loading. No dataset or RF artifact is opened.
            require(metadata(root, expected_manifest_sha256) == (manifest, plan))
            self._threshold = plan['operating_points']['character_lr']['0.01']['threshold']
            self._workers = plan['workers']
            self._identity = {'artifact_set_id':manifest['artifact_set_id'],
                'model_sha256':manifest['files'][name], 'plan_sha256':manifest['plan_sha256'],
                'artifact_manifest_sha256':expected_manifest_sha256}
            self._pipeline = pipeline
        except InferenceError:
            raise
        except Exception:
            raise InferenceError('ARTIFACT_LOAD_FAILED') from None

    def predict(self, url):
        require(self._pipeline is not None, 'MODEL_NOT_LOADED')
        try:
            m.base.inspect_url(url)
        except Exception:
            raise InferenceError('INVALID_URL') from None
        require(_INFERENCE_GATE.acquire(blocking=False), 'INFERENCE_BUSY')
        try:
            with threadpool_limits(limits=self._workers):
                values = np.asarray(self._pipeline.predict_proba([url]))
            require(values.shape == (1,2) and np.isfinite(values).all(), 'MODEL_OUTPUT_INVALID')
            require(np.all((values >= 0) & (values <= 1)) and np.isclose(values.sum(),1.0,rtol=0,atol=1e-12), 'MODEL_OUTPUT_INVALID')
            score = float(values[0,1])
            result = decision(score, self._threshold)
        except InferenceError:
            raise
        except Exception:
            raise InferenceError('INFERENCE_FAILED') from None
        finally:
            _INFERENCE_GATE.release()
        return {'schema_version':VERSION,'stage':'OFFLINE_RESEARCH_INFERENCE','request_id':str(uuid.uuid4()),
            **self._identity,'model_name':'character_lr','policy_version':POLICY_VERSION,
            'task_type':'PHISHING_DETECTION','score':score,'score_type':'MODEL_SCORE','calibration_version':None,
            'threshold':self._threshold,**result,'explanation_status':'UNAVAILABLE','evidence':[],
            'deployment_approved':False,'model_activated':False,'model_loaded':True,
            'limitations':['Chỉ là suy luận nghiên cứu, chưa xác minh website.',
                'Điểm dưới ngưỡng không chứng minh URL an toàn.',
                'Không truy cập website, DNS hoặc chuyển hướng; chưa có SHAP.']}


def unique_object(pairs):
    result = {}
    for key,value in pairs:
        require(key not in result, 'INVALID_REQUEST')
        result[key] = value
    return result


def serve_lines(engine, stream, output):
    """Bounded UTF-8 JSONL: one URL per line, one response per line; engine loaded once."""
    failures = False
    while True:
        line = stream.readline(MAX_LINE_BYTES+1)
        if not line:
            break
        try:
            if len(line) > MAX_LINE_BYTES:
                while not line.endswith(b'\n'):
                    line = stream.readline(MAX_LINE_BYTES+1)
                    if not line:break
                raise InferenceError('REQUEST_TOO_LARGE')
            request = json.loads(line.decode('utf-8'), object_pairs_hook=unique_object)
            require(type(request) is dict and set(request) == {'url'}, 'INVALID_REQUEST')
            response = engine.predict(request['url'])
        except InferenceError as error:
            failures = True; response = {'error':{'code':error.code}}
        except (ValueError,TypeError,UnicodeError,RecursionError):
            failures = True; response = {'error':{'code':'INVALID_REQUEST'}}
        output.write(json.dumps(response,ensure_ascii=False,allow_nan=False)+'\n');output.flush()
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact-run',type=Path,required=True)
    parser.add_argument('--manifest-sha256',required=True,help='Pinned G1.15 manifest hash from verified G1.16 metadata; not a hash guessed from an arbitrary downloaded model.')
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        engine = OfflineURLInference(args.artifact_run,args.manifest_sha256)
    except InferenceError as error:
        print(json.dumps({'error':{'code':error.code}}));return 2
    return serve_lines(engine,sys.stdin.buffer,sys.stdout)


if __name__ == '__main__':
    raise SystemExit(main())
