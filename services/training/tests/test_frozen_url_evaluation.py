import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import evaluate_frozen_urls as e
import test_url_char_ngrams_stable as fixture
import test_url_baselines as base_fixture
import test_external_development as external_fixture
from common import write_rows
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
m=e.m

class StatisticsTests(unittest.TestCase):
    def test_group_multiplicity_matches_row_expansion(self):
        y=np.array([0,1,1,0]);groups=['b','a','a','c'];pred=np.array([True,True,False,False])
        table=e.statistics.grouped_counts(y,groups,[pred])
        np.testing.assert_array_equal(table,[[0,0,1,1],[0,1,0,0],[1,0,0,0]])
        np.testing.assert_array_equal(np.array([2,1,0])@table,[0,1,2,2])
    def test_bootstrap_matches_independent_row_oracle_and_pairing(self):
        y=np.array([0,1,0,1,0,1]);groups=['b','a','c','a','b','c']
        scores={'character_lr':np.array([.1,.8,.6,.7,.2,.9]),'random_forest':np.array([.2,.7,.4,.8,.1,.6])}
        points={model:{cap:{'threshold':t} for cap,t in [('0.01',.75),('0.05',.5)]} for model in scores}
        result=e.statistics.paired_bootstrap(y,groups,scores,points,np.random.default_rng(42),100,1)
        rng=np.random.default_rng(42);samples=[];deltas=[]
        for _ in range(100):
            chosen=rng.integers(0,3,3);indices=[i for g in chosen for i,v in enumerate(groups) if v==sorted(set(groups))[g]]
            yy=y[indices]; rates=[]
            for name in scores:
                p=scores[name][indices]>=.75
                tp=sum((yy==1)&p);fp=sum((yy==0)&p);fn=sum((yy==1)&~p)
                rates.append(tp/(tp+fn) if tp+fn else np.nan)
            samples.append(rates[0]);deltas.append(rates[0]-rates[1])
        self.assertEqual(result['intervals']['character_lr']['0.01']['recall'],e.statistics.interval(samples,1))
        self.assertEqual(result['candidate_minus_reference']['0.01']['recall'],e.statistics.interval(deltas,1))
        order=np.array([5,3,1,4,2,0])
        reordered=e.statistics.paired_bootstrap(y[order],[groups[i] for i in order],{k:v[order] for k,v in scores.items()},points,np.random.default_rng(42),100,1)
        self.assertEqual(result,reordered)
    def test_undefined_precision_and_identical_models(self):
        y=np.array([0,1,0,1]);groups=['a','a','b','b'];scores={k:np.zeros(4) for k in e.statistics.MODELS}
        points={k:{c:{'threshold':.9} for c in e.statistics.CAPS} for k in scores}
        r=e.statistics.paired_bootstrap(y,groups,scores,points,np.random.default_rng(1))
        self.assertEqual(r['intervals']['character_lr']['0.01']['precision']['valid_replicates'],0)
        self.assertIsNone(r['candidate_minus_reference']['0.01']['precision']['low'])
        self.assertEqual(r['candidate_minus_reference']['0.01']['recall']['low'],0)
        self.assertEqual(r['candidate_minus_reference']['0.01']['recall']['high'],0)
    def test_insufficient_valid_and_boolean_predictions(self):
        self.assertIsNone(e.statistics.interval([.1]*1899+[np.nan]*101)['low'])
        with self.assertRaises(ValueError):e.statistics.grouped_counts([0,1],['a','b'],[[0,1]])
    def test_journal_exclusive_and_durable(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'history'/'key';e.begin_journal(path,{'plan_sha256':'abc'})
            self.assertEqual(m.base.load_json(path/'started.json')['event'],'FINAL_EVALUATION_STARTED')
            with self.assertRaises(m.base.TrainingError):e.begin_journal(path,{})

class FinalEvaluationTests(unittest.TestCase):
    def setUp(self):
        original_base=base_fixture.TrainingTests.setUp
        original_external=external_fixture.ExternalEvaluationTests.setUp
        def records(kind):
            result=[]
            for i in range(1000):
                y=len(result)%2;raw=f'https://final{kind}{i}.org/'+('login-'*4 if y else 'home')
                data=m.base.inspect_url(raw);group=m.g13.ex.dg.ms.ev.prep.grouping(data)
                if kind=='external' and m.g13.ex.dg.ms.ev.intake.role(group)!='holdout':continue
                result.append({'input_url':raw,'normalized_url':data['url']['normalized_url'],
                    'sample_id':m.g13.ex.dg.ms.ev.prep.digest_text(data['url']['normalized_url']),'group_id':group,
                    'y':y,'source_label':str(1-y) if kind=='base' else ('phishing' if y else 'legitimate'),
                    'source_id':'synthetic','source_record':i+1,'role':'holdout','scheme':'https','url_length':data['features']['url_length']})
                if len(result)==8:return result
        def install(folder,filename,split,kind):
            rr=records(kind);write_rows(folder/filename,rr)
            p=folder/'report.json';r=m.base.load_json(p);r['splits'][split]=m.g13.ex.dg.ms.ev.intake.summarize(rr);m.base.write_json(p,r)
            p=folder/'manifest.json';v=m.base.load_json(p)
            for name in (filename,'report.json'):v['files'][name]=m.base.sha(folder/name)
            m.base.write_json(p,v)
        def base_setup(instance):original_base(instance);install(instance.dataset,'test.jsonl','test','base')
        def ext_setup(instance):original_external(instance);install(instance.external,'holdout.jsonl','holdout','external')
        self.fx=fixture.StableCharacterIntegration()
        with patch.object(base_fixture.TrainingTests,'setUp',base_setup),patch.object(external_fixture.ExternalEvaluationTests,'setUp',ext_setup):self.fx.setUp()
        self.fx.run_experiment();self.f=self.fx.f;self.dataset=self.f.fixture.dataset
        self.plan=self.f.root/'plan';self.artifacts=self.f.root/'artifacts';self.output=self.f.root/'final-result'
        m.freeze.freeze(self.fx.output,self.dataset,self.f.external,self.plan)
        with patch.object(m.g13.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            m.materialize(self.plan,self.fx.output,self.dataset,self.f.external,self.f.baseline,self.f.primary,self.fx.fx.fx.f.output,self.fx.fx.output,self.artifacts)
        self.plan_doc=m.base.load_json(self.plan/'evaluation-plan.json');self.journal=e.journal_location(self.dataset,self.plan_doc)
    def tearDown(self):self.fx.tearDown()
    def run_evaluation(self):
        with patch.object(m.g13.ex.dg.ms.ev.intake,'LOCK',self.f.lock):
            return e.evaluate(self.artifacts,self.plan,self.fx.output,self.dataset,self.f.external,self.output)
    def test_complete_offline_no_fit_threshold_search_and_journal_before_first_read(self):
        original=Path.open;seen=[]
        def guard(path,*a,**kw):
            if path.name in ('test.jsonl','holdout.jsonl'):
                self.assertTrue((self.journal/'started.json').is_file());seen.append(path.name)
            return original(path,*a,**kw)
        with patch.object(Path,'open',guard),patch('socket.socket',side_effect=AssertionError('network')),patch.object(LogisticRegression,'fit',side_effect=AssertionError('fit')),patch.object(RandomForestClassifier,'fit',side_effect=AssertionError('fit')),patch.object(m.g13.thresholds,'joint_points',side_effect=AssertionError('threshold search')):
            r=self.run_evaluation()
        self.assertEqual(set(seen),{'test.jsonl','holdout.jsonl'})
        self.assertEqual(r['status'],'FINAL_EVALUATION_COMPLETE_RESEARCH_ONLY')
        self.assertFalse(r['model_activated']);self.assertTrue((self.journal/'completed.json').is_file())
        self.assertFalse((self.journal/'failed.json').exists())
        for source in e.SOURCES:
            self.assertEqual(r['results'][source]['rows'],8)
            self.assertEqual(r['results'][source]['uncertainty']['replicates'],2000)
            for model in e.statistics.MODELS:
                for cap in e.statistics.CAPS:
                    point=r['results'][source]['models'][model]['operating_points'][cap]
                    self.assertEqual(point['threshold'],self.plan_doc['operating_points'][model][cap]['threshold'])
                    self.assertEqual(sum(point['confusion_matrix'].values()),8)
        manifest=m.base.load_json(self.output/'manifest.json')
        self.assertEqual(manifest['files']['report.json'],m.base.sha(self.output/'report.json'))
        self.assertNotIn('https://final',(self.output/'report.json').read_text())
        self.output=self.f.root/'second-output'
        with patch.object(e,'load_models',side_effect=AssertionError('repeat load')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
    def test_corrupt_final_keeps_failed_journal_without_publication(self):
        with (self.dataset/'test.jsonl').open('a') as f:f.write(' ')
        with patch.object(e,'score',side_effect=AssertionError('scoring')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertTrue((self.journal/'started.json').exists());self.assertTrue((self.journal/'failed.json').exists())
        self.assertFalse(self.output.exists())
    def test_corrupt_artifact_stops_before_deserialize_or_final_read(self):
        with (self.artifacts/m.FILENAMES['character_lr']).open('ab') as f:f.write(b'bad')
        with patch.object(m,'checked_local_load',side_effect=AssertionError('unpickle')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertFalse(self.journal.exists())
    def test_prediction_failure_preserves_attempt_and_cleans_output(self):
        with patch.object(e,'score',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):self.run_evaluation()
        self.assertTrue((self.journal/'failed.json').exists());self.assertFalse(self.output.exists())
        self.assertFalse(list(self.f.root.glob('.g14-staging-*')))
    def test_overlap_stops_before_prediction(self):
        original=e.cohort
        def overlap(path,*a,**kw):
            c=original(path,*a,**kw)
            if path.name=='holdout.jsonl':c['group_set']|=e.known_index(self.dataset,self.f.external,m.base.load_json(self.f.external/'manifest.json'))[1]
            return c
        with patch.object(e,'cohort',side_effect=overlap),patch.object(e,'score',side_effect=AssertionError('scoring')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertTrue((self.journal/'failed.json').exists())
    def test_changed_input_during_scoring_prevents_publication(self):
        original=e.score
        def changed(*a,**kw):
            result=original(*a,**kw)
            with (self.dataset/'train.jsonl').open('a') as f:f.write(' ')
            return result
        with patch.object(e,'score',side_effect=changed):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertTrue((self.journal/'failed.json').exists());self.assertFalse(self.output.exists())
    def test_missing_validation_source_rejected_even_if_rehashed(self):
        p=self.artifacts/'report.json';r=m.base.load_json(p)
        r['validation_after_reload']['character_lr'].pop(next(iter(r['validation_after_reload']['character_lr'])))
        m.base.write_json(p,r)
        p=self.artifacts/'manifest.json';v=m.base.load_json(p);v['files']['report.json']=m.base.sha(self.artifacts/'report.json');m.base.write_json(p,v)
        with patch.object(m,'checked_local_load',side_effect=AssertionError('unpickle')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertFalse(self.journal.exists())
    def test_no_overwrite_or_new_journal(self):
        self.output.mkdir()
        with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertFalse(self.journal.exists())
    def test_rehashed_threshold_edit_stops_before_deserialize(self):
        p=self.artifacts/'report.json';r=m.base.load_json(p);r['thresholds']['character_lr']['0.01']=.123;m.base.write_json(p,r)
        p=self.artifacts/'manifest.json';v=m.base.load_json(p);v['files']['report.json']=m.base.sha(self.artifacts/'report.json');m.base.write_json(p,v)
        with patch.object(m,'checked_local_load',side_effect=AssertionError('unpickle')):
            with self.assertRaises(m.base.TrainingError):self.run_evaluation()
        self.assertFalse(self.journal.exists())

if __name__=='__main__':unittest.main()
