import io
import json
from pathlib import Path
import sys
import subprocess
import unittest
from unittest.mock import Mock,patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import infer_frozen_url as s
import test_frozen_url_evaluation as fixture
from sklearn.linear_model import LogisticRegression


def stub_engine(values):
    engine=object.__new__(s.OfflineURLInference)
    engine._pipeline=Mock();engine._pipeline.predict_proba.return_value=np.array(values)
    engine._workers=1;engine._threshold=.9;engine._identity={}
    return engine


class OfflineUnits(unittest.TestCase):
    def test_exact_threshold_and_adjacent_float(self):
        t=.9772642652329796
        self.assertEqual(s.decision(float(np.nextafter(t,0)),t)['risk_level'],'NEEDS_REVIEW')
        self.assertEqual(s.decision(t,t)['risk_level'],'HIGH_RISK')
        self.assertEqual(s.decision(float(np.nextafter(t,1)),t)['predicted_label'],'PHISHING')
        self.assertEqual(s.decision(1.0,float(np.nextafter(1.,np.inf)))['risk_level'],'NEEDS_REVIEW')
    def test_invalid_scores_never_become_low_risk(self):
        for value in (float('nan'),float('inf'),-.1,1.01,True,'0.9',None):
            with self.subTest(value=value),self.assertRaises(s.InferenceError):s.decision(value,.9)
    def test_output_probability_contract(self):
        for value in ([[.2,.9]],[[np.nan,.5]],[[.5]],[[.2,1.1]],[[.5,.5],[.5,.5]]):
            with self.subTest(value=value),self.assertRaisesRegex(s.InferenceError,'MODEL_OUTPUT_INVALID'):
                stub_engine(value).predict('https://example.com/')
    def test_invalid_url_stops_before_model(self):
        engine=stub_engine([[.5,.5]])
        for url in ('javascript:alert(1)',None,42,'https://user:secret@example.com','x'*4097):
            with self.assertRaisesRegex(s.InferenceError,'INVALID_URL'):engine.predict(url)
        engine._pipeline.predict_proba.assert_not_called()
    def test_no_model_no_result(self):
        engine=stub_engine([[.5,.5]]);engine._pipeline=None
        with self.assertRaisesRegex(s.InferenceError,'MODEL_NOT_LOADED'):engine.predict('https://example.com')
    def test_busy_does_not_queue_or_predict(self):
        engine=stub_engine([[.5,.5]])
        with s._INFERENCE_GATE:
            with self.assertRaisesRegex(s.InferenceError,'INFERENCE_BUSY'):engine.predict('https://example.com')
        engine._pipeline.predict_proba.assert_not_called()
    def test_inference_exception_is_sanitized_and_lock_released(self):
        engine=stub_engine([[.5,.5]])
        engine._pipeline.predict_proba.side_effect=RuntimeError('private-url-and-token')
        with self.assertRaisesRegex(s.InferenceError,'^INFERENCE_FAILED$'):engine.predict('https://example.com')
        self.assertTrue(s._INFERENCE_GATE.acquire(blocking=False));s._INFERENCE_GATE.release()
    def test_jsonl_errors_bounded_lines_and_no_sensitive_echo(self):
        engine=stub_engine([[.5,.5]]);output=io.StringIO()
        payload=b'{"url":"https://example.com"}\n'+b'x'*(s.MAX_LINE_BYTES+3)+b'\n'+b'{"url":"javascript:private-token"}\n'+b'{"url":"https://example.com","extra":1}\n'+b'\xff\n'+b'{"url":"https://example.com"}\n'
        self.assertEqual(s.serve_lines(engine,io.BytesIO(payload),output),1)
        rows=[json.loads(v) for v in output.getvalue().splitlines()]
        self.assertEqual(len(rows),6);self.assertEqual(rows[1]['error']['code'],'REQUEST_TOO_LARGE')
        self.assertEqual(rows[-1]['risk_level'],'NEEDS_REVIEW')
        self.assertNotIn('private-token',output.getvalue());self.assertNotIn('https://example.com',output.getvalue())
        self.assertEqual(engine._pipeline.predict_proba.call_count,2)
    def test_duplicate_json_keys_rejected(self):
        engine=stub_engine([[.5,.5]]);output=io.StringIO()
        self.assertEqual(s.serve_lines(engine,io.BytesIO(b'{"url":"https://a.com","url":"https://b.com"}\n'),output),1)
        self.assertEqual(json.loads(output.getvalue())['error']['code'],'INVALID_REQUEST')
        engine._pipeline.predict_proba.assert_not_called()
    def test_missing_directory_sanitized(self):
        with self.assertRaisesRegex(s.InferenceError,'ARTIFACT_LOAD_FAILED'):
            s.OfflineURLInference('/missing-artifacts-for-test','0'*64)


class OfflineArtifactTests(unittest.TestCase):
    def setUp(self):
        # Every fitted artifact/data file here is temporary synthetic data.
        self.fixture=fixture.FinalEvaluationTests();self.fixture.setUp()
        self.root=self.fixture.artifacts
        self.pin=s.m.base.sha(self.root/'manifest.json')
    def tearDown(self):self.fixture.tearDown()
    def load(self):return s.OfflineURLInference(self.root,self.pin)
    def test_real_synthetic_pipeline_single_load_no_network_fit_or_dataset(self):
        original=Path.open;loader=s.joblib.load
        def guard(path,*a,**kw):
            if path.suffix in ('.jsonl','.csv') or path.name=='random-forest-23.joblib':raise AssertionError('Data/RF read forbidden')
            return original(path,*a,**kw)
        with patch.object(Path,'open',guard),patch('socket.socket',side_effect=AssertionError('network')),patch.object(LogisticRegression,'fit',side_effect=AssertionError('fit')),patch.object(s.joblib,'load',wraps=loader) as load:
            engine=self.load()
            with patch.object(engine._pipeline,'predict',side_effect=AssertionError('default threshold')):
                for url in ('https://example.com/','https://bücher.de/AbC?A=1#X','https://LOGIN.Example.co.uk/Login?A=1#Section'):
                    expected=float(engine._pipeline.predict_proba([url])[0,1])
                    result=engine.predict(url)
                    self.assertEqual(result['score'],expected)
                    self.assertEqual(result['risk_level'],s.decision(expected,engine._threshold)['risk_level'])
                    self.assertFalse(result['model_activated']);self.assertEqual(result['evidence'],[])
                    self.assertNotIn(url,json.dumps(result))
                    self.assertEqual(result['explanation_status'],'UNAVAILABLE')
            self.assertEqual(load.call_count,1)
    def test_cli_fresh_process_unicode_jsonl(self):
        requests=[{'url':'https://bücher.de/AbC?A=1'},{'url':'https://example.com/'}]
        payload=('\n'.join(json.dumps(x,ensure_ascii=False) for x in requests)+'\n').encode('utf-8')
        command=[sys.executable,str(Path(s.__file__).resolve()),'--artifact-run',str(self.root),'--manifest-sha256',self.pin]
        result=subprocess.run(command,input=payload,capture_output=True,cwd=self.fixture.f.root,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr.decode('utf-8'))
        rows=[json.loads(line) for line in result.stdout.decode('utf-8').splitlines()]
        self.assertEqual(len(rows),2);self.assertTrue(all(x['model_loaded'] for x in rows))
        self.assertTrue(all(x['schema_version']==s.VERSION for x in rows))
        self.assertNotIn('bücher',result.stdout.decode('utf-8'))
    def test_historical_code_hashes_load_same_synthetic_model_without_retraining(self):
        from artifact_code_compat import LAYOUT_TRANSITIONS
        baseline=self.load().predict('https://example.com/')
        model=self.root/s.m.FILENAMES['character_lr'];model_hash=s.m.base.sha(model)
        manifest=json.loads((self.root/'manifest.json').read_text())
        for name,pins in LAYOUT_TRANSITIONS.items():
            manifest['code_sha256'][name]=pins['before'][0]
        # Test fixture only: simulate a manifest sealed before the directory move.
        (self.root/'manifest.json').write_text(json.dumps(manifest))
        self.pin=s.m.base.sha(self.root/'manifest.json')
        original=Path.open
        def guard(path,*args,**kwargs):
            if path.suffix in ('.jsonl','.csv'):raise AssertionError('dataset read')
            return original(path,*args,**kwargs)
        with patch.object(Path,'open',guard),patch.object(LogisticRegression,'fit',side_effect=AssertionError('fit')):
            result=self.load().predict('https://example.com/')
        self.assertEqual(result['score'],baseline['score'])
        self.assertEqual(result['threshold'],baseline['threshold'])
        self.assertEqual(s.m.base.sha(model),model_hash)
        manifest['code_sha256']['train_url_baselines.py']='0'*64
        (self.root/'manifest.json').write_text(json.dumps(manifest));self.pin=s.m.base.sha(self.root/'manifest.json')
        with patch.object(s.joblib,'load',side_effect=AssertionError('unpickle')):
            with self.assertRaisesRegex(s.InferenceError,'CODE_MISMATCH'):self.load()
    def test_wrong_pin_stops_before_deserialize(self):
        with patch.object(s.joblib,'load',side_effect=AssertionError('unpickle')):
            with self.assertRaisesRegex(s.InferenceError,'ARTIFACT_CHECKSUM_MISMATCH'):
                s.OfflineURLInference(self.root,'0'*64)
    def test_modified_model_stops_before_deserialize(self):
        with (self.root/s.m.FILENAMES['character_lr']).open('ab') as stream:stream.write(b'changed')
        with patch.object(s.joblib,'load',side_effect=AssertionError('unpickle')):
            with self.assertRaisesRegex(s.InferenceError,'ARTIFACT_CHECKSUM_MISMATCH'):self.load()
    def test_runtime_mismatch_stops_before_deserialize(self):
        with patch.object(s.m.base,'environment',return_value={}),patch.object(s.joblib,'load',side_effect=AssertionError('unpickle')):
            with self.assertRaisesRegex(s.InferenceError,'RUNTIME_MISMATCH'):self.load()
    def test_loaded_pipeline_class_order_and_vocabulary_checked(self):
        original=s.joblib.load
        def changed(*a,**kw):
            model=original(*a,**kw);model.named_steps['classifier'].classes_=np.array([1,0]);return model
        with patch.object(s.joblib,'load',side_effect=changed):
            with self.assertRaises(s.InferenceError):self.load()
        def vocabulary(*a,**kw):
            model=original(*a,**kw);model.named_steps['tfidf'].idf_=model.named_steps['tfidf'].idf_+1;return model
        with patch.object(s.joblib,'load',side_effect=vocabulary):
            with self.assertRaises(s.InferenceError):self.load()

if __name__=='__main__':unittest.main()
