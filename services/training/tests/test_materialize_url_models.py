import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import test_url_char_ngrams_stable as fixture
import test_url_baselines as base_fixture
import test_external_development as external_fixture
import materialize_url_models as m


class ArtifactUnitTests(unittest.TestCase):
    def test_raw_url_transforms_preserve_training_semantics(self):
        raw=[' https://WWW.Example.com/A%2fb?q=1#F ', 'https://bücher.de/AbC?#']
        normalized=m.NormalizeURLTransformer().transform(raw)
        self.assertEqual(normalized,[m.base.inspect_url(x)['url']['normalized_url'] for x in raw])
        np.testing.assert_array_equal(m.StructuralURLTransformer().transform(raw),
            np.array([m.g13.ex.features.extract_all(x,m.base.inspect_url)[m.g13.SCENARIO] for x in raw]))
        for bad in ('https://example.com',[None],[42]):
            with self.assertRaises(ValueError):m.NormalizeURLTransformer().transform(bad)
    def test_corrupt_artifact_is_not_deserialized(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'model.joblib';p.write_bytes(b'not a model')
            with patch.object(m.joblib,'load',side_effect=AssertionError('unpickle')):
                with self.assertRaises(m.base.TrainingError):m.checked_local_load(p,'0'*64)
    def test_gate_rejects_matrix_and_auc_mismatch_without_threshold_search(self):
        labels={s:np.array([0,0,1,1]) for s in m.freeze.SOURCES}
        scores={s:np.array([.1,.2,.8,.9]) for s in labels}
        refs={s:m.base.metrics(labels[s],scores[s]) for s in labels}
        point={s:m.g13.thresholds.point(labels[s],scores[s],.7) for s in labels}
        plan={'materialization_before_final_read':{'reference_at_0_5':{'character_lr':refs}},
              'operating_points':{'character_lr':{'0.01':{'threshold':.7,'threshold_hex':float(.7).hex(),'validation_sources':point}}}}
        with patch.object(m.g13.thresholds,'joint_points',side_effect=AssertionError('threshold search')):
            m.check_validation(plan,'character_lr',labels,scores)
        changed=copy.deepcopy(plan);changed['materialization_before_final_read']['reference_at_0_5']['character_lr'][m.freeze.SOURCES[0]]['roc_auc']-=1e-6
        with self.assertRaises(m.base.TrainingError):m.check_validation(changed,'character_lr',labels,scores)
        changed=copy.deepcopy(plan);changed['operating_points']['character_lr']['0.01']['validation_sources'][m.freeze.SOURCES[0]]['confusion_matrix']['tp']-=1
        with self.assertRaises(m.base.TrainingError):m.check_validation(changed,'character_lr',labels,scores)


class MaterializeIntegration(unittest.TestCase):
    def setUp(self):
        # Add only synthetic final-set metadata BEFORE upstream hashes are frozen.
        original_base=base_fixture.TrainingTests.setUp
        original_external=external_fixture.ExternalEvaluationTests.setUp
        def base_setup(instance):
            original_base(instance)
            p=instance.dataset/'report.json';r=m.base.load_json(p)
            r['splits']['test']={'rows':4,'groups':4,'labels':{'0':2,'1':2}};m.base.write_json(p,r)
            p=instance.dataset/'manifest.json';v=m.base.load_json(p);v['files']['report.json']=m.base.sha(instance.dataset/'report.json');m.base.write_json(p,v)
        def ext_setup(instance):
            original_external(instance)
            p=instance.external/'report.json';r=m.base.load_json(p)
            r['splits']['holdout']={'rows':4,'groups':4,'labels':{'0':2,'1':2}};m.base.write_json(p,r)
            p=instance.external/'manifest.json';v=m.base.load_json(p);v['files']['report.json']=m.base.sha(instance.external/'report.json');v['files']['holdout.jsonl']='0'*64;m.base.write_json(p,v)
        self.fx=fixture.StableCharacterIntegration()
        with patch.object(base_fixture.TrainingTests,'setUp',base_setup),patch.object(external_fixture.ExternalEvaluationTests,'setUp',ext_setup):
            self.fx.setUp()
        self.fx.run_experiment();self.f=self.fx.f
        self.plan=self.f.root/'plan';self.output=self.f.root/'artifacts'
        m.freeze.freeze(self.fx.output,self.f.fixture.dataset,self.f.external,self.plan)
    def tearDown(self):self.fx.tearDown()
    def run_materialize(self):
        with patch.object(m.g13.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            return m.materialize(self.plan,self.fx.output,self.f.fixture.dataset,self.f.external,self.f.baseline,
                                 self.f.primary,self.fx.fx.fx.f.output,self.fx.fx.output,self.output)
    def test_full_artifact_roundtrip_no_test_network_or_threshold_search(self):
        old=Path.open
        def guard(p,*a,**kw):
            if p.name in ('test.jsonl','holdout.jsonl'):raise AssertionError('Final set access')
            return old(p,*a,**kw)
        with patch.object(Path,'open',guard),patch('socket.socket',side_effect=AssertionError('network')),patch.object(m.g13.thresholds,'joint_points',side_effect=AssertionError('threshold search')):
            r=self.run_materialize()
        self.assertTrue(r['artifact_roundtrip_checked']);self.assertFalse(r['final_evaluation_started'])
        self.assertEqual(set(r['model_artifacts_sha256']),set(m.FILENAMES))
        manifest=m.base.load_json(self.output/'manifest.json')
        for file,digest in manifest['files'].items():self.assertEqual(m.base.sha(self.output/file),digest)
        for name,file in m.FILENAMES.items():self.assertEqual(m.base.sha(self.output/file),r['model_artifacts_sha256'][name])
        self.assertEqual((self.plan/'evaluation-plan.json').read_bytes(),(self.output/'evaluation-plan.json').read_bytes())
        self.assertNotIn('https://',(self.output/'report.json').read_text())
    def test_rehashed_plan_gate_edit_rejected_before_fit(self):
        p=self.plan/'evaluation-plan.json';v=m.base.load_json(p);v['materialization_before_final_read']['validation_gate']='skip';m.base.write_json(p,v)
        p=self.plan/'manifest.json';v=m.base.load_json(p);v['files']['evaluation-plan.json']=m.base.sha(self.plan/'evaluation-plan.json');m.base.write_json(p,v)
        with patch.object(m,'load_training',side_effect=AssertionError('data extraction')):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
        self.assertFalse(self.output.exists())
    def test_changed_primary_stops_before_fit(self):
        self.f.primary.write_text('changed')
        with patch.object(m,'load_training',side_effect=AssertionError('fit')):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
    def test_changed_plan_checksum_stops(self):
        with (self.plan/'evaluation-plan.json').open('a') as f:f.write(' ')
        with self.assertRaises(m.base.TrainingError):self.run_materialize()
    def test_failed_validation_no_publication(self):
        with patch.object(m,'check_validation',side_effect=m.base.TrainingError('gate')):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
        self.assertFalse(self.output.exists())
    def test_convergence_failure_no_publication(self):
        with patch.object(m,'fit_character',side_effect=m.ConvergenceWarning('failed')):
            with self.assertRaises(m.ConvergenceWarning):self.run_materialize()
        self.assertFalse(self.output.exists())
    def test_corrupted_dump_cleans_staging_before_load(self):
        # Simulate a disk change after the checksum was recorded, caught before loading.
        original=m.checked_local_load
        def changed(path,digest):path.write_bytes(b'changed');return original(path,digest)
        with patch.object(m,'checked_local_load',side_effect=changed),patch.object(m.joblib,'load',side_effect=AssertionError('unpickle')):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.f.root.glob('.g14-staging-*')))
    def test_representation_mismatch_stops_publication(self):
        original=m.fit_character
        def wrong(*a,**kw):
            pipeline,scores,details=original(*a,**kw);details['vocabulary_sha256']='0'*64
            return pipeline,scores,details
        with patch.object(m,'fit_character',side_effect=wrong):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
        self.assertFalse(self.output.exists())
    def test_changed_reloaded_predictions_stop_publication(self):
        original=m.checked_local_load
        def wrong(path,digest):
            pipeline=original(path,digest)
            if 'character' in path.name:pipeline.named_steps['classifier'].coef_[:]=0
            return pipeline
        with patch.object(m,'checked_local_load',side_effect=wrong):
            with self.assertRaises(m.base.TrainingError):self.run_materialize()
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.f.root.glob('.g14-staging-*')))
    def test_no_overwrite(self):
        self.output.mkdir()
        with self.assertRaises(m.base.TrainingError):self.run_materialize()

if __name__=='__main__':unittest.main()
