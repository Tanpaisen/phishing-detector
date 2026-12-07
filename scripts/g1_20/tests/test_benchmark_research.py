import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import benchmark_research as b
PROFILE={'artifact_set_id':'a'*64,'model_sha256':'b'*64,'plan_sha256':'c'*64,'artifact_manifest_sha256':'d'*64,
 'threshold':.9,'model_name':'character_lr','policy_version':'url-research-review-v1'}
ID='11111111-1111-4111-8111-111111111111'
def response():
 return {**PROFILE,'request_id':ID,'schema_version':'url-research-inference-v1','stage':'HTTP_RESEARCH_INFERENCE','model_loaded':True,
 'model_activated':False,'deployment_approved':False,'score':.5,'score_type':'MODEL_SCORE','task_type':'PHISHING_DETECTION',
 'calibration_version':None,'predicted_label':'LEGITIMATE','risk_level':'NEEDS_REVIEW','explanation_status':'UNAVAILABLE','evidence':[],
 'limitations':b.LIMITATIONS}

class Tests(unittest.TestCase):
 def test_only_success_counts_throughput_and_latency(self):
  r=b.summary([{'outcome':'success','latency_ms':10},{'outcome':'busy','latency_ms':1},{'outcome':'rate_limited','latency_ms':2}],2)
  self.assertEqual(r['successful_requests_per_second'],.5);self.assertEqual(r['success_latency_ms']['p99'],10)
  self.assertIsNone(b.summary([],0)['success_latency_ms']['p50'])
 def test_quantile_linear(self):
  self.assertEqual(b.percentile([0,10],.95),9.5);self.assertIsNone(b.percentile([],.99))
 def test_contract_pins_risk_and_identity(self):
  self.assertEqual(b.classify(200,response(),PROFILE,ID),'success')
  for change in ({'score':float('nan')},{'risk_level':'SAFE'},{'model_sha256':'wrong'},{'raw_url':'SECRET'},{'limitations':['SECRET']}):
   self.assertEqual(b.classify(200,{**response(),**change},PROFILE,ID),'contract_error')
  self.assertEqual(b.classify(200,response(),PROFILE,'wrong'),'contract_error')
 def test_error_classes_not_success(self):
  for status,code,expected in [(429,'RATE_LIMITED','rate_limited'),(503,'INFERENCE_BUSY','busy'),(504,'AI_TIMEOUT','server_timeout')]:
   self.assertEqual(b.classify(status,{'request_id':ID,'error':{'code':code}},PROFILE,ID),expected)
 def test_http_no_redirect_bounded_response_and_success(self):
  mode=['success'];calls=[]
  class Handler(BaseHTTPRequestHandler):
   protocol_version='HTTP/1.1'
   def log_message(self,*args):pass
   def do_POST(self):
    body=self.rfile.read(int(self.headers['Content-Length']));calls.append(body)
    self.assert_token=self.headers.get('X-Research-Token')
    data=json.dumps(response()).encode() if mode[0]=='success' else b'x'*65537
    status=302 if mode[0]=='redirect' else 200
    self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('X-Request-ID',ID);self.send_header('X-Research-Scheduler','bounded-fifo-v1')
    self.send_header('Content-Length',str(len(data)));self.send_header('Location','http://example.com/');self.end_headers();self.wfile.write(data)
  server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  client=b.Client('private-token',PROFILE,server.server_port)
  try:
   measured=client.call(0);self.assertEqual(measured['outcome'],'success');self.assertEqual(measured['server_scheduler'],'bounded-fifo-v1')
   mode[0]='oversize';self.assertEqual(client.call(1)['outcome'],'contract_error')
   mode[0]='redirect';self.assertNotEqual(client.call(2)['outcome'],'success')
   self.assertEqual(len(calls),3)
  finally:client.close();server.shutdown();server.server_close();thread.join()
 def test_fixed_attempts_per_case(self):
  with patch.object(b.Client,'call',return_value={'outcome':'success','http_status':200,'latency_ms':1}) as call:
   report=b.run_case('secret',PROFILE,4,0)
  self.assertEqual(call.call_count,24);self.assertEqual(report['successes'],24)
 def test_preflight_failure_report_no_secret_and_no_overwrite(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);profile=root/'profile.json';profile.write_text(json.dumps(PROFILE));config=root/'config.json'
   config.write_text(json.dumps({'RESEARCH_CLIENT_TOKEN':'SECRET','RESEARCH_PROFILE_PATH':str(profile)}));out=root/'report.json'
   with patch.object(b.Client,'call',return_value={'outcome':'transport_error','latency_ms':1,'http_status':None}):
    r=b.run(config,out)
   self.assertEqual(r['status'],'PREFLIGHT_FAILED');self.assertNotIn('SECRET',out.read_text());self.assertFalse(r['dataset_read'])
   with self.assertRaises(FileExistsError):b.run(config,out)
 def test_full_protocol_budget_and_no_url_export(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);profile=root/'profile.json';profile.write_text(json.dumps(PROFILE));config=root/'config.json'
   config.write_text(json.dumps({'RESEARCH_CLIENT_TOKEN':'SECRET','RESEARCH_PROFILE_PATH':str(profile)}))
   with patch.object(b.Client,'call',return_value={'outcome':'success','latency_ms':1,'http_status':200}) as call:
    r=b.run(config,root/'out.json')
   self.assertEqual(call.call_count,53);self.assertEqual(r['status'],'MEASUREMENT_COMPLETE')
   text=(root/'out.json').read_text();self.assertNotIn('SECRET',text);self.assertNotIn('sample=',text)
 def test_memory_missing_is_unavailable(self):
  m=b.MemoryMonitor({'node':None,'ai':None});m.start();r=m.stop()
  self.assertEqual(r['status'],'UNAVAILABLE');self.assertIsNone(r['combined_peak_rss_bytes'])
 def test_memory_real_process_sampling(self):
  import os
  m=b.MemoryMonitor({'node':os.getpid(),'ai':None});m.start();r=m.stop()
  self.assertEqual(r['status'],'SAMPLED');self.assertGreater(r['combined_peak_rss_bytes'],0)

if __name__=='__main__':unittest.main()
