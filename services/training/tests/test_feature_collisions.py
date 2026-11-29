from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
import test_url_feature_experiments as fixture
import audit_url_feature_collisions as m

class CollisionUnits(unittest.TestCase):
    def test_exact_keys_no_rounding_signed_zero_and_invalid(self):
        self.assertEqual(m.vector_key([0.,1.]),m.vector_key([-0.,1.]))
        self.assertNotEqual(m.vector_key([1.]),m.vector_key([np.nextafter(1.,2.)]))
        for row in [[np.nan],[np.inf],[-1.],[],[[1.]]]:
            with self.assertRaises(m.base.TrainingError):m.vector_key(row)

    def test_counts_preserve_multiplicity_and_empirical_minimum(self):
        t=m.counts(np.array([[1],[1],[1],[2],[3]]),np.array([0,0,1,1,0]))
        r=m.summarize(t)
        self.assertEqual(r['rows'],5);self.assertEqual(r['distinct_feature_vectors'],3)
        self.assertEqual(r['rows_in_mixed_label_vectors'],3)
        self.assertEqual(r['empirical_min_errors_one_binary_label_per_vector'],1)
        self.assertEqual(r['empirical_min_error_rate_one_binary_label_per_vector'],.2)

    def test_overlap_categories_are_exclusive_and_accounted(self):
        train=m.counts(np.array([[1],[2],[3],[3]]),np.array([0,1,0,1]))
        val=m.counts(np.array([[1],[1],[2],[3],[4]]),np.array([0,1,0,1,1]))
        r=m.overlap(val,train)
        self.assertEqual(r['matched_validation_rows'],4)
        self.assertEqual({k:v['rows'] for k,v in r['categories'].items()},
                         {'unseen_vector':1,'train_mixed_labels':1,'train_same_label_only':1,'train_opposite_label_only':2})
        self.assertEqual(sum(v['rows'] for v in r['categories'].values()),5)

    def test_cross_source_and_nonmutating_merge(self):
        a=m.counts(np.array([[1],[1],[2]]),np.array([0,0,1]))
        b=m.counts(np.array([[1],[3]]),np.array([1,0]));before={k:v[:] for k,v in a.items()}
        r=m.source_overlap(a,b)
        self.assertEqual(r['shared_vectors_with_opposite_labels'],1)
        self.assertEqual(r['left_rows_in_opposite_label_shared_vectors'],2)
        self.assertEqual(m.summarize(m.merge(a,b))['rows'],5)
        self.assertEqual(a,before)

    def test_invalid_arrays_and_empty_summary(self):
        with self.assertRaises(m.base.TrainingError):m.counts(np.ones((2,1)),np.array([True,False]))
        with self.assertRaises(m.base.TrainingError):m.counts(np.ones((2,1)),np.array([0,2]))
        self.assertIsNone(m.summarize({})['empirical_min_error_rate_one_binary_label_per_vector'])

    def test_order_independent_and_added_column_separates_labels(self):
        x=np.array([[1.,0.],[1.,1.],[1.,0.],[2.,0.]]);y=np.array([0,1,0,1])
        self.assertEqual(m.counts(x,y),m.counts(x[::-1],y[::-1]))
        a=m.summarize(m.counts(x[:,:1],y));b=m.summarize(m.counts(x,y))
        self.assertEqual(a['empirical_min_errors_one_binary_label_per_vector'],1)
        self.assertEqual(b['empirical_min_errors_one_binary_label_per_vector'],0)

class CollisionIntegration(unittest.TestCase):
    def setUp(self):
        self.fx=fixture.FeatureExperimentTests();self.fx.setUp();self.fx.run_experiment()
        self.f=self.fx.f;self.output=self.f.root/'collisions'
    def tearDown(self):self.fx.tearDown()
    def run_audit(self):
        with patch.object(m.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            return m.audit(self.f.fixture.dataset,self.f.external,self.f.baseline,self.f.primary,
                           self.fx.fx.f.output,self.fx.output,self.output)

    def test_full_audit_no_fit_no_network_no_final_sets_or_raw_export(self):
        original=Path.open
        def guard(p,*a,**kw):
            if p.name in ['test.jsonl','holdout.jsonl','cases.jsonl','decisions.jsonl']:
                raise AssertionError('Forbidden read')
            return original(p,*a,**kw)
        with (patch.object(Path,'open',guard),patch('socket.socket',side_effect=AssertionError('Network')),
              patch.object(m.ex,'fit_scenario',side_effect=AssertionError('Fit')),
              patch.object(m.base,'estimators',side_effect=AssertionError('Estimator')),
              patch.object(m.ex.dg.ms.ev.joblib,'load',side_effect=AssertionError('Pickle'))):
            r=self.run_audit()
        for representation in r['results'].values():
            for name in m.COHORTS:
                self.assertEqual(representation['cohorts'][name]['rows'],r['splits'][name]['rows'])
            for val in representation['validation_to_train'].values():
                for view in val.values():
                    self.assertEqual(sum(x['rows'] for x in view['categories'].values()),view['validation_rows'])
        self.assertFalse(r['model_fit_performed']);self.assertFalse(r['labels_changed'])
        self.assertNotIn('https://',(self.output/'report.json').read_text())
        self.assertEqual({p.name for p in self.output.iterdir()},{'report.json','protocol.json','manifest.json'})

    def test_checksum_failure_stops_before_extraction(self):
        with (self.f.external/'development.jsonl').open('a') as f:f.write('{}\n')
        with patch.object(m.ex,'load_base',side_effect=AssertionError('Extract')):
            with self.assertRaises(m.base.TrainingError):self.run_audit()
        self.assertFalse(self.output.exists())

    def test_no_overwrite(self):
        self.output.mkdir()
        with self.assertRaises(m.base.TrainingError):self.run_audit()

    def test_changed_protocol_rejected(self):
        p=self.f.root/'protocol-new.json';v=m.base.load_json(m.PROTOCOL);v['equality_rule']='rounded';m.base.write_json(p,v)
        with patch.object(m,'PROTOCOL',p):
            with self.assertRaises(m.base.TrainingError):self.run_audit()
        self.assertFalse(self.output.exists())

if __name__=='__main__':unittest.main()
