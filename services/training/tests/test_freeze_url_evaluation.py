import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import test_url_feature_experiments  # project import paths
import freeze_url_evaluation as m

class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.comparison=self.root/'comparison';self.dataset=self.root/'dataset';self.external=self.root/'external';self.output=self.root/'frozen'
        for p in (self.comparison,self.dataset,self.external):p.mkdir()
        self.report=m.base.load_json(m.base.ROOT/'docs/stable-character-models/reference-report.json')
        self.report['runtime']=m.base.environment();self.report['protocol']=m.g13.validate_protocol()
        self.manifest={'version':m.g13.VERSION,'files':{},'inputs':{},'code_sha256':{},'primary_sha256':'c'*64}
        for k,path in [('protocol_sha256',m.g13.PROTOCOL),('threshold_protocol_sha256',m.g13.thresholds.PROTOCOL)]:
            self.manifest[k]=m.base.sha(path);self.report[k]=self.manifest[k]
        for module in (m.g13,m.g13.stable,m.g13.collector,m.g13.thresholds,m.g13.ex,m.g13.ex.features):
            p=Path(module.__file__);self.manifest['code_sha256'][p.name]=m.base.sha(p)
        for key,folder,split,filename in [('dataset',self.dataset,'test','test.jsonl'),('external',self.external,'holdout','holdout.jsonl')]:
            m.base.write_json(folder/'report.json',{'splits':{split:{'rows':4,'groups':4,'labels':{'0':2,'1':2}}}})
            m.base.write_json(folder/'manifest.json',{'files':{'report.json':m.base.sha(folder/'report.json'),filename:'a'*64}})
            self.manifest['inputs'][key]=m.base.sha(folder/'manifest.json')
        for key in ('g16','g18','baseline'):self.manifest['inputs'][key]='b'*64
        self.save()
    def tearDown(self):self.temp.cleanup()
    def save(self):
        m.base.write_json(self.comparison/'report.json',self.report)
        m.base.write_json(self.comparison/'protocol.json',self.report['protocol'])
        for name in ('report.json','protocol.json'):self.manifest['files'][name]=m.base.sha(self.comparison/name)
        m.base.write_json(self.comparison/'manifest.json',self.manifest)
    def call(self):return m.freeze(self.comparison,self.dataset,self.external,self.output)
    def test_freeze_preserves_thresholds_no_final_files_or_fit(self):
        old=Path.open
        def guard(p,*a,**kw):
            if p.name in ('test.jsonl','holdout.jsonl','train.jsonl','validation.jsonl','development.jsonl'):raise AssertionError('Data access')
            return old(p,*a,**kw)
        with patch.object(Path,'open',guard),patch.object(m.g13.LogisticRegression,'fit',side_effect=AssertionError('Fit')),patch('socket.socket',side_effect=AssertionError('Network')):
            p=self.call()
        self.assertFalse(p['deployment_approved']);self.assertIsNone(p['model_artifact_sha256'])
        for model in m.MODELS:
            for cap in m.CAPS:
                original=next(v for v in self.report['results'][model]['threshold_study']['joint_cap_points'] if v['empirical_fpr_cap']==cap)['threshold']
                self.assertEqual(p['operating_points'][model][cap]['threshold'],original)
                self.assertEqual(float.fromhex(p['operating_points'][model][cap]['threshold_hex']),original)
        self.assertEqual({p.name for p in self.output.iterdir()},{'evaluation-plan.json','manifest.json'})
    def test_tampered_checksum(self):
        with (self.comparison/'report.json').open('a') as f:f.write(' ')
        with self.assertRaises(m.base.TrainingError):self.call()
        self.assertFalse(self.output.exists())
    def test_old_representation_rejected(self):
        self.report['representation_version']='old';self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_opened_final_set_rejected(self):
        self.report['test_file_opened']=True;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_missing_or_duplicate_operating_point(self):
        points=self.report['results']['character_lr']['threshold_study']['joint_cap_points']
        p=next(v for v in points if v['empirical_fpr_cap']=='0.01')
        for changed in ([v for v in points if v is not p],points+[p]):
            self.report['results']['character_lr']['threshold_study']['joint_cap_points']=changed;self.save()
            with self.assertRaises(m.base.TrainingError):self.call()
    def test_nonfinite_or_boolean_threshold(self):
        p=next(v for v in self.report['results']['character_lr']['threshold_study']['joint_cap_points'] if v['empirical_fpr_cap']=='0.01')
        for value in (True,float('nan'),float('inf'),1.01):
            p['threshold']=value
            with self.assertRaises(m.base.TrainingError):m.make_plan(self.report,self.manifest)
    def test_inconsistent_metrics_rejected(self):
        p=next(v for v in self.report['results']['character_lr']['threshold_study']['joint_cap_points'] if v['empirical_fpr_cap']=='0.01')
        p['sources']['external_reused_validation']['recall']=1.;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_source_budget_not_pooled(self):
        p=next(v for v in self.report['results']['character_lr']['threshold_study']['joint_cap_points'] if v['empirical_fpr_cap']=='0.01')
        x=p['sources']['external_reused_validation'];x['confusion_matrix']['fp']+=1;x['confusion_matrix']['tn']-=1;x['fpr']=5/472;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_weights_rejected(self):
        self.report['train_weight_totals']['0:0']=1;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_code_mismatch_rejected(self):
        self.manifest['code_sha256']['stable_url_vectorizer.py']='a'*64;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_dataset_manifest_mismatch(self):
        self.manifest['inputs']['dataset']='0'*64;self.save()
        with self.assertRaises(m.base.TrainingError):self.call()
    def test_no_overwrite(self):
        self.output.mkdir()
        with self.assertRaises(m.base.TrainingError):self.call()

if __name__=='__main__':unittest.main()
