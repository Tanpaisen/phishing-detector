from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from scipy.sparse import csr_matrix
import test_url_feature_experiments as fixture
import compare_url_char_ngrams_stable as m

class StableCharacterUnits(unittest.TestCase):
    def data(self):
        return ['https://good.example/home']*4+['http://fraud.example/login']*4, np.array([0]*4+[1]*4)

    def test_vocabulary_and_idf_fit_train_only_sparse_and_weights(self):
        texts,y=self.data(); weights=np.arange(1,9,dtype=float); seen={}
        old_v=m.TfidfVectorizer; old_c=m.LogisticRegression
        def vector(**kw):
            seen['vector']=old_v(**kw);return seen['vector']
        def classifier(**kw):
            seen['classifier']=old_c(**kw)
            seen['classifier'].fit=__import__('unittest.mock',fromlist=['Mock']).Mock(wraps=seen['classifier'].fit)
            return seen['classifier']
        with patch.object(m,'TfidfVectorizer',side_effect=vector),patch.object(m,'LogisticRegression',side_effect=classifier),patch.object(csr_matrix,'toarray',side_effect=AssertionError('dense')):
            scores,details=m.fit_char_lr(texts,y,weights,{'validation':(['ZZZZZZZZ','https://good.example/home'],np.array([1,0]))},1)
        self.assertNotIn('ZZZ',seen['vector'].vocabulary_)
        reference=old_v(**m.VECTORIZER_PARAMS,dtype=np.float64).fit(texts)
        np.testing.assert_array_equal(reference.idf_,seen['vector'].idf_)
        self.assertEqual(reference.vocabulary_,seen['vector'].vocabulary_)
        call=seen['classifier'].fit.call_args
        self.assertEqual(call.args[0].shape[0],8)
        np.testing.assert_array_equal(call.kwargs['sample_weight'],weights)
        self.assertEqual(details['evaluation_matrices']['validation']['zero_feature_rows'],1)
        self.assertTrue(np.isfinite(scores['validation']).all())

    def test_reproducible_scores_and_fingerprints(self):
        texts,y=self.data();ev={'v':(texts,y)}
        a,da=m.fit_char_lr(texts,y,np.ones(8),ev,1)
        b,db=m.fit_char_lr(texts,y,np.ones(8),ev,1)
        np.testing.assert_array_equal(a['v'],b['v'])
        self.assertEqual(da['vocabulary_sha256'],db['vocabulary_sha256'])
        self.assertEqual(da['idf_sha256'],db['idf_sha256'])

    def test_text_alignment_and_integrity(self):
        value='https://example.com/Case?A=1#F'
        record={'input_url':value,'normalized_url':value,'sample_id':m.ex.dg.ms.ev.prep.digest_text(value),'y':1}
        self.assertEqual(m.verified_texts([record],[1]),[value])
        for records,labels in [([record],[0]),([record],[]),([{**record,'normalized_url':value.lower()}],[1])]:
            with self.assertRaises(m.base.TrainingError):m.verified_texts(records,labels)

    def test_invalid_weights_stop_before_vectorizer(self):
        texts,y=self.data()
        for weights in [np.zeros(8),np.array([float('nan')]*8),np.ones(7)]:
            with patch.object(m,'TfidfVectorizer',side_effect=AssertionError('fit')):
                with self.assertRaises(m.base.TrainingError):m.fit_char_lr(texts,y,weights,{},1)

    def test_convergence_warning_is_error(self):
        texts,y=self.data()
        def warn(*a,**kw):m.warnings.warn('not converged',m.ConvergenceWarning)
        with patch.object(m.LogisticRegression,'fit',side_effect=warn):
            with self.assertRaises(m.ConvergenceWarning):m.fit_char_lr(texts,y,np.ones(8),{},1)

    def test_fixed_protocol(self):
        p=m.validate_protocol()
        self.assertFalse(p['hyperparameter_search'])
        self.assertEqual(p['vocabulary_fit_role'],'TRAIN_ONLY')
        self.assertEqual(p['classifier_params']['class_weight'],None)
        self.assertEqual(p['vectorizer_params']['ngram_range'],[3,5])

class StableCharacterIntegration(unittest.TestCase):
    def setUp(self):
        self.fx=fixture.FeatureExperimentTests();self.fx.setUp();self.fx.run_experiment()
        self.f=self.fx.f;self.output=self.f.root/'character-stable'
    def tearDown(self):self.fx.tearDown()
    def run_experiment(self):
        with patch.object(m.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            return m.experiment(self.f.fixture.dataset,self.f.external,self.f.baseline,self.f.primary,
                                self.fx.fx.f.output,self.fx.output,self.output,1)

    def test_full_flow_same_train_weights_no_test_no_network_no_model_export(self):
        old_open=Path.open;old_rf=m.ex.fit_scenario;old_lgb=m.fit_char_lr;seen={}
        def guard(p,*a,**kw):
            if p.name in ['test.jsonl','holdout.jsonl','cases.jsonl','decisions.jsonl']:
                raise AssertionError('Forbidden file read')
            return old_open(p,*a,**kw)
        def rf(x,y,w,e,workers):
            seen['rf']=(x.copy(),y.copy(),w.copy());return old_rf(x,y,w,e,workers)
        def gb(x,y,w,e,workers):
            seen['gb']=(list(x),y.copy(),w.copy());return old_lgb(x,y,w,e,workers)
        with (patch.object(Path,'open',guard),patch('socket.socket',side_effect=AssertionError('network')),
             patch.object(m.ex.dg.ms.ev.joblib,'load',side_effect=AssertionError('pickle')),
             patch.object(m.ex,'fit_scenario',side_effect=rf),patch.object(m,'fit_char_lr',side_effect=gb)):
            r=self.run_experiment()
        for a,b in zip(seen['rf'][1:],seen['gb'][1:]):np.testing.assert_array_equal(a,b)
        self.assertEqual(len(seen['gb'][0]),len(seen['rf'][1]))
        self.assertEqual(seen['rf'][0].shape[1],23)
        self.assertEqual(len(seen['rf'][1]),r['splits']['phiusiil_train']['rows']+r['splits']['external_train']['rows'])
        for v in r['train_weight_totals'].values():self.assertAlmostEqual(v,r['train_rows']/4)
        self.assertTrue(r['rf_reproduced_g18']);self.assertFalse(r['model_exported'])
        self.assertEqual({p.name for p in self.output.iterdir()},{'report.json','protocol.json','manifest.json'})
        self.assertNotIn('https://',(self.output/'report.json').read_text())
        def check_keys(value):
            if isinstance(value, dict):
                self.assertFalse({'input_url', 'normalized_url'} & set(value))
                for v in value.values(): check_keys(v)
            elif isinstance(value, list):
                for v in value: check_keys(v)
        check_keys(r)
        for model in r['results'].values():
            for point in model['threshold_study']['joint_cap_points']:
                for source,v in point['sources'].items():
                    self.assertLessEqual(v['confusion_matrix']['fp'],point['allowed_false_positives'][source])

    def test_g18_checksum_failure_before_fit(self):
        with (self.fx.output/'report.json').open('a') as f:f.write(' ')
        with patch.object(m.ex,'fit_scenario',side_effect=AssertionError('fit')):
            with self.assertRaises(m.base.TrainingError):self.run_experiment()
        self.assertFalse(self.output.exists())

    def test_rf_mismatch_prevents_character_and_output(self):
        with (patch.object(m.ex.dg,'reproduce',side_effect=m.base.TrainingError('mismatch')),
             patch.object(m,'fit_char_lr',side_effect=AssertionError('fit'))):
            with self.assertRaises(m.base.TrainingError):self.run_experiment()
        self.assertFalse(self.output.exists())

    def test_failed_character_publishes_nothing(self):
        with patch.object(m,'fit_char_lr',side_effect=m.ConvergenceWarning('failed')):
            with self.assertRaises(m.ConvergenceWarning):self.run_experiment()
        self.assertFalse(self.output.exists())

    def test_changed_protocol_rejected(self):
        p=self.f.root/'changed-protocol.json';v=m.base.load_json(m.PROTOCOL);v['vectorizer_params']['max_features']=100;m.base.write_json(p,v)
        with patch.object(m,'PROTOCOL',p),patch.object(m.ex,'fit_scenario',side_effect=AssertionError('fit')):
            with self.assertRaises(m.base.TrainingError):self.run_experiment()

    def test_no_overwrite(self):
        self.output.mkdir()
        with self.assertRaises(m.base.TrainingError):self.run_experiment()



class StableSelectionTests(unittest.TestCase):
    def vectorizer(self, **changes):
        return m.TfidfVectorizer(**{**m.VECTORIZER_PARAMS, 'ngram_range':(1,1), 'min_df':1, 'max_features':2, **changes}, dtype=np.float64)
    def test_ties_follow_lexical_order_and_transform_alignment(self):
        v=self.vectorizer();x=v.fit_transform(['cba','abc']).tocsr()
        self.assertEqual(v.vocabulary_,{'a':0,'b':1})
        self.assertEqual(v.selection_metadata_['boundary_tie_candidates'],3)
        self.assertEqual(v.selection_metadata_['boundary_slots'],2)
        np.testing.assert_array_equal(x.toarray(),v.transform(['cba','abc']).toarray())
    def test_frequencies_first_df_filter_and_document_order(self):
        texts=['aazzz','bazzz','bczzz']
        v=self.vectorizer();w=self.vectorizer()
        x=v.fit_transform(texts);y=w.fit_transform(texts[::-1])
        self.assertEqual(v.vocabulary_,{'a':0,'z':1})
        self.assertEqual(v.vocabulary_,w.vocabulary_)
        np.testing.assert_allclose(x.toarray(),y.toarray()[::-1])
        z=self.vectorizer(min_df=3,max_features=10);z.fit(texts)
        self.assertEqual(z.vocabulary_,{'z':0})
    def test_version_mismatch_stops(self):
        with patch.object(m.stable.sklearn,'__version__','other'):
            with self.assertRaises(ValueError):self.vectorizer().fit(['abc','abc'])
    def test_random_small_corpora_match_explicit_frequency_lexical_oracle(self):
        from collections import Counter
        rng=np.random.default_rng(12)
        for _ in range(20):
            texts=[''.join(rng.choice(list('abcde'),size=20)) for _ in range(5)]
            freq=Counter(''.join(texts));expected=sorted(sorted(freq,key=lambda t:(-freq[t],t))[:2])
            v=self.vectorizer();v.fit(texts)
            self.assertEqual(v.vocabulary_,{t:i for i,t in enumerate(expected)})

if __name__=='__main__':unittest.main()
