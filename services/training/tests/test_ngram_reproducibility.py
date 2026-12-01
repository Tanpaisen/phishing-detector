import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import test_url_char_ngrams as fixture
import audit_url_ngram_reproducibility as a

class AuditUnits(unittest.TestCase):
    def params(self, **kw):
        return {**a.g13.VECTORIZER_PARAMS, 'ngram_range': (1,1), 'min_df':1, 'max_features':2, **kw}
    def test_boundary_and_stable_lexical_ties(self):
        r=a.inspect_texts(['abc','cba'],self.params())
        self.assertEqual(r['boundary_tie_candidates'],3)
        self.assertEqual(r['boundary_slots'],2)
        self.assertEqual(r['stable_vocabulary_sha256'],a.vocab_hash({'a':0,'b':1}))
    def test_stable_selection_independent_of_document_order(self):
        x=['abc','abd','cde']
        r=a.inspect_texts(x,self.params());s=a.inspect_texts(x[::-1],self.params())
        for k in ['eligible_tf_df_sha256','stable_vocabulary_sha256','train_text_multiset_sha256']:
            self.assertEqual(r[k],s[k])
        self.assertNotEqual(r['ordered_train_text_sha256'],s['ordered_train_text_sha256'])
    def test_default_behavior_not_modified(self):
        texts=['abccc','bcde','eeef'];params=self.params()
        v=a.g13.TfidfVectorizer(**params,dtype=np.float64);x=v.fit_transform(texts).tocsr()
        r=a.inspect_texts(texts,params)
        self.assertEqual(r['default_vocabulary_sha256'],a.vocab_hash(v.vocabulary_))
        self.assertEqual(r['training_matrix'],a.g13.sparse_stats(x))
    def test_df_filter_and_no_truncation(self):
        r=a.inspect_texts(['aaaab','aaaac'],self.params(min_df=2,max_features=10))
        self.assertEqual(r['eligible_features'],1)
        self.assertIsNone(r['boundary_term_frequency'])
        self.assertEqual(r['stable_replacements'],0)
    def test_text_digest_preserves_multiplicity(self):
        self.assertNotEqual(a.text_hash(['a','a','b'],False),a.text_hash(['a','b','b'],False))

class AuditIntegration(unittest.TestCase):
    def setUp(self):
        self.fx=fixture.CharacterIntegration();self.fx.setUp();self.fx.run_experiment()
        self.f=self.fx.f;self.output=self.f.root/'audit'
    def tearDown(self):self.fx.tearDown()
    def run_audit(self):
        with patch.object(a.g13.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            return a.audit(self.f.fixture.dataset,self.f.external,self.fx.fx.fx.f.output,self.fx.output,self.output)
    def test_full_audit_no_classifier_or_final_sets(self):
        old=Path.open
        def guard(p,*args,**kw):
            if p.name in ('test.jsonl','holdout.jsonl'):raise AssertionError('final set')
            return old(p,*args,**kw)
        with patch.object(Path,'open',guard),patch.object(a.g13.LogisticRegression,'fit',side_effect=AssertionError('fit')),patch('socket.socket',side_effect=AssertionError('network')):
            r=self.run_audit()
        self.assertTrue(all(r['matches_previous_local_g13'].values()))
        self.assertFalse(r['classifier_fit'])
        self.assertNotIn('https://',(self.output/'report.json').read_text())
    def test_bad_checksum_stops_before_vectorizer(self):
        with (self.fx.output/'report.json').open('a') as f:f.write(' ')
        with patch.object(a,'inspect_texts',side_effect=AssertionError('fit')):
            with self.assertRaises(a.base.TrainingError):self.run_audit()
        self.assertFalse(self.output.exists())
    def test_no_overwrite(self):
        self.output.mkdir()
        with self.assertRaises(a.base.TrainingError):self.run_audit()

if __name__=='__main__':unittest.main()
