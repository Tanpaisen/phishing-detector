import asyncio
import concurrent.futures
import copy
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'services/ai'))
from fastapi.testclient import TestClient
from research_main import create_app, LIMITATIONS, load_profile
from research_worker import ResearchWorker, WorkerError
PROFILE={'schema_version':'url-research-profile-v1','policy_version':'url-research-review-v1','model_name':'character_lr',
         'threshold':.9,'artifact_set_id':'a'*64,'model_sha256':'b'*64,'plan_sha256':'c'*64,'artifact_manifest_sha256':'d'*64}
IDENTITY={k:PROFILE[k] for k in ('artifact_set_id','model_sha256','plan_sha256','artifact_manifest_sha256','threshold')}
TOKEN='service-test-'+'a'*32
CLIENT='client-test-'+'b'*32


def result():
    return {'schema_version':'url-offline-inference-v1','stage':'OFFLINE_RESEARCH_INFERENCE','request_id':'test',
        **IDENTITY,'model_name':'character_lr','policy_version':'url-research-review-v1','score':.5,
        'score_type':'MODEL_SCORE','task_type':'PHISHING_DETECTION','calibration_version':None,'predicted_label':'LEGITIMATE',
        'risk_level':'NEEDS_REVIEW','model_loaded':True,'model_activated':False,'deployment_approved':False,
        'explanation_status':'UNAVAILABLE','evidence':[],'limitations':LIMITATIONS}


def child_fixture(pipe,mode,pin):
    if mode=='load-fail':pipe.send(('error','PRIVATE_DETAIL'));pipe.close();return
    pipe.send(('ready',IDENTITY))
    while True:
        try:value=pipe.recv()
        except EOFError:break
        if value=='slow':time.sleep(5)
        if value=='exit':pipe.close();return
        pipe.send(('result',result()))


class WorkerTests(unittest.TestCase):
    def test_spawn_timeout_kills_worker_and_fails_readiness(self):
        w=ResearchWorker('ok',PROFILE,timeout=.05,load_timeout=10,target=child_fixture)
        w.start();self.assertTrue(w.available())
        self.assertEqual(w.predict('ok')['risk_level'],'NEEDS_REVIEW')
        with self.assertRaisesRegex(WorkerError,'AI_TIMEOUT'):w.predict('slow')
        self.assertFalse(w.available());self.assertFalse(w._process.is_alive())
        with self.assertRaisesRegex(WorkerError,'MODEL_NOT_READY'):w.predict('ok')
        w.stop()
    def test_single_admission_and_exit(self):
        w=ResearchWorker('ok',PROFILE,timeout=.2,load_timeout=10,target=child_fixture);w.start()
        try:
            with w._gate:
                with self.assertRaisesRegex(WorkerError,'INFERENCE_BUSY'):w.predict('ok')
            with self.assertRaisesRegex(WorkerError,'INFERENCE_FAILED'):w.predict('exit')
            self.assertFalse(w.available())
        finally:w.stop()
    def test_forwarded_budget_can_only_shorten_worker_deadline(self):
        w=ResearchWorker('ok',PROFILE,timeout=8,load_timeout=10,target=child_fixture);w.start()
        try:
            with self.assertRaisesRegex(WorkerError,'INVALID_DEADLINE'):w.predict('ok',timeout=0)
            started=time.monotonic()
            with self.assertRaisesRegex(WorkerError,'AI_TIMEOUT'):w.predict('slow',timeout=.05)
            self.assertLess(time.monotonic()-started,2);self.assertFalse(w.available())
        finally:w.stop()
    def test_load_failure(self):
        w=ResearchWorker('load-fail',PROFILE,load_timeout=10,target=child_fixture)
        with self.assertRaisesRegex(WorkerError,'MODEL_LOAD_FAILED'):w.start()
        self.assertFalse(w.available());self.assertFalse(w._process.is_alive())


class FakeWorker:
    def __init__(self,*args):self.ready=False;self.calls=0;self.mode='ok';self.entered=threading.Event();self.release=threading.Event()
    def start(self):self.ready=True
    def stop(self):self.ready=False;self.release.set()
    def available(self):return self.ready
    def predict(self,url,timeout=None):
        self.calls+=1
        if self.mode=='wait':self.entered.set();self.release.wait(3)
        if self.mode=='invalid':return {**result(),'raw_url':'SECRET'}
        if self.mode=='timeout':raise WorkerError('AI_TIMEOUT')
        if self.mode=='bad-url':raise WorkerError('INVALID_URL')
        return result()


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'profile.json';self.path.write_text(json.dumps(PROFILE))
        self.config={'RESEARCH_INFERENCE_ENABLED':'1','RESEARCH_SERVICE_TOKEN':TOKEN,'RESEARCH_PROFILE_PATH':str(self.path),'RESEARCH_ARTIFACT_RUN':self.temp.name}
        self.worker=FakeWorker();self.headers={'X-Service-Token':TOKEN,'X-Request-ID':'11111111-1111-4111-8111-111111111111'}
        self.app=create_app(self.config,worker_factory=lambda *args:self.worker)
    def tearDown(self):self.temp.cleanup()
    def test_auth_readiness_contract_and_redaction(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.get('/internal/v1/research/ready').status_code,401)
            self.assertEqual(client.get('/internal/v1/research/ready',headers={**self.headers,'Origin':'http://other'}).status_code,403)
            response=client.get('/internal/v1/research/ready',headers=self.headers)
            self.assertEqual(response.status_code,200);self.assertTrue(response.json()['model_loaded'])
            response=client.post('/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com/?SECRET'})
            self.assertEqual(response.status_code,200);self.assertEqual(response.json()['request_id'],self.headers['X-Request-ID'])
            self.assertEqual(response.json()['schema_version'],'url-research-inference-v1')
            self.assertNotIn('SECRET',response.text);self.assertEqual(response.headers['cache-control'],'no-store')
    def test_input_limits_and_duplicate_keys(self):
        with TestClient(self.app) as c:
            for data,status in [('{',400),('{"url":"a","url":"b"}',400),('"abc"',422),('{"url":42}',422),('{"url":"'+('x'*4097)+'"}',422),(' '*65537,413)]:
                r=c.post('/internal/v1/research/url/predict',headers={**self.headers,'Content-Type':'application/json'},content=data)
                self.assertEqual(r.status_code,status);self.assertNotIn('SECRET',r.text)
            self.assertEqual(c.post('/internal/v1/research/url/predict',headers=self.headers,content='url=foo').status_code,415)
            self.assertEqual(self.worker.calls,0)
    def test_bad_result_invalid_url_and_timeout(self):
        with TestClient(self.app) as c:
            for mode,status in [('bad-url',422),('timeout',504),('invalid',502)]:
                self.worker.mode=mode
                r=c.post('/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com'})
                self.assertEqual(r.status_code,status);self.assertNotIn('SECRET',r.text)
            self.assertEqual(c.get('/internal/v1/research/ready',headers=self.headers).status_code,503)
    def test_concurrent_call_rejected_without_queue(self):
        self.worker.mode='wait'
        with TestClient(self.app) as c, concurrent.futures.ThreadPoolExecutor() as pool:
            first=pool.submit(c.post,'/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com'})
            self.assertTrue(self.worker.entered.wait(2))
            second=c.post('/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com'})
            self.assertEqual(second.status_code,503);self.assertEqual(second.json()['error']['code'],'INFERENCE_BUSY')
            self.worker.release.set();self.assertEqual(first.result(timeout=3).status_code,200);self.assertEqual(self.worker.calls,1)
    def test_cancelled_http_caller_does_not_free_admission(self):
        import httpx
        self.worker.mode='wait'
        async def run():
            async with self.app.router.lifespan_context(self.app):
                transport=httpx.ASGITransport(app=self.app)
                async with httpx.AsyncClient(transport=transport,base_url='http://test',trust_env=False) as c:
                    first=asyncio.create_task(c.post('/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com'}))
                    for _ in range(100):
                        if self.worker.entered.is_set():break
                        await asyncio.sleep(.01)
                    self.assertTrue(self.worker.entered.is_set());first.cancel()
                    try:await first
                    except asyncio.CancelledError:pass
                    second=await c.post('/internal/v1/research/url/predict',headers=self.headers,json={'url':'https://example.com'})
                    self.assertEqual(second.status_code,503);self.assertEqual(self.worker.calls,1)
                    self.worker.release.set()
        asyncio.run(run())
    def test_invalid_deadline_header_rejected_before_prediction(self):
        with TestClient(self.app) as c:
            for value in ('0','-1','8001','nan','1.5','9999999999'):
                response=c.post('/internal/v1/research/url/predict',headers={**self.headers,'X-Inference-Timeout-Ms':value},json={'url':'https://example.com'})
                self.assertEqual(response.status_code,422)
        self.assertEqual(self.worker.calls,0)
    def test_disabled_and_invalid_configuration(self):
        with TestClient(create_app({})) as c:self.assertEqual(c.get('/internal/v1/research/ready').status_code,503)
        with self.assertRaises(ValueError):create_app({**self.config,'RESEARCH_SERVICE_TOKEN':'short'})
        changed={**PROFILE,'threshold':float('nan')};self.path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):load_profile(self.path)


class RealSyntheticStackTests(unittest.TestCase):
    def test_node_fastapi_spawned_worker_with_synthetic_sealed_model(self):
        # No project data/model is used. Reuse the existing tiny synthetic materialization fixture.
        sys.path.insert(0,str(ROOT/'services/training/tests'))
        import test_frozen_url_evaluation as fixtures
        import uvicorn
        import httpx
        fixture=fixtures.FinalEvaluationTests();fixture.setUp()
        def free_port():
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));return sock.getsockname()[1]
        ai_port,node_port=free_port(),free_port()
        manifest=json.loads((fixture.artifacts/'manifest.json').read_text());plan=json.loads((fixture.artifacts/'evaluation-plan.json').read_text())
        import hashlib
        profile={**PROFILE,'artifact_manifest_sha256':hashlib.sha256((fixture.artifacts/'manifest.json').read_bytes()).hexdigest(),
            'artifact_set_id':manifest['artifact_set_id'],'model_sha256':manifest['files']['character-lr-v2.joblib'],
            'plan_sha256':manifest['plan_sha256'],'threshold':plan['operating_points']['character_lr']['0.01']['threshold']}
        path=fixture.f.root/'serving-profile.json';path.write_text(json.dumps(profile))
        sys.path.insert(0,str(ROOT/'scripts/research-serving'))
        import configure_local
        private=fixture.f.root/'private-config.json'
        self.assertEqual(configure_local.configure(fixture.artifacts,private,path)['status'],'LOCAL_RESEARCH_CONFIG_CREATED')
        settings=json.loads(private.read_text());self.assertNotEqual(settings['RESEARCH_CLIENT_TOKEN'],settings['RESEARCH_SERVICE_TOKEN'])
        with self.assertRaises(FileExistsError):configure_local.configure(fixture.artifacts,private,path)
        with self.assertRaises(ValueError):configure_local.configure(fixture.artifacts,ROOT/'should-not-exist.json',path)
        config={'RESEARCH_INFERENCE_ENABLED':'1','RESEARCH_SERVICE_TOKEN':TOKEN,'RESEARCH_PROFILE_PATH':str(path),'RESEARCH_ARTIFACT_RUN':str(fixture.artifacts)}
        server=uvicorn.Server(uvicorn.Config(create_app(config),host='127.0.0.1',port=ai_port,access_log=False,log_level='error'))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        node=None
        try:
            env={**os.environ,**config,'RESEARCH_AI_URL':f'http://127.0.0.1:{ai_port}','RESEARCH_CLIENT_TOKEN':CLIENT,'PORT':str(node_port)}
            node=subprocess.Popen(['node','--import','tsx','tests/helpers/research-server.ts'],cwd=ROOT/'apps/api',env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            url=f'http://127.0.0.1:{node_port}/api/v1/research';headers={'X-Research-Token':CLIENT}
            with httpx.Client(timeout=3,trust_env=False) as client:
                end=time.monotonic()+30
                while True:
                    try:r=client.get(url+'/ready',headers=headers)
                    except httpx.HTTPError:r=None
                    if r is not None and r.status_code==200:break
                    if node.poll() is not None:raise AssertionError(node.stderr.read().decode())
                    if time.monotonic()>end:raise AssertionError('stack readiness timeout')
                    time.sleep(.75)
                r=client.post(url+'/url/predict',headers=headers,json={'url':'https://bücher.de/AbC?A=1'})
                self.assertEqual(r.status_code,200,r.text)
                value=r.json();self.assertEqual(value['artifact_manifest_sha256'],profile['artifact_manifest_sha256'])
                self.assertEqual(value['threshold'],profile['threshold']);self.assertFalse(value['model_activated'])
                self.assertEqual(value['risk_level'],'HIGH_RISK' if value['score']>=value['threshold'] else 'NEEDS_REVIEW')
                self.assertEqual(r.headers['x-request-id'],value['request_id']);self.assertNotIn('bücher',r.text)
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    futures=[pool.submit(client.post,url+'/url/predict',headers=headers,json={'url':f'https://example.com/?case={i}'}) for i in range(4)]
                    replies=[future.result(timeout=15) for future in futures]
                self.assertEqual([reply.status_code for reply in replies],[200]*4)
                self.assertTrue(all(reply.headers.get('x-research-scheduler')=='bounded-fifo-v1' for reply in replies))
        finally:
            if node is not None:
                node.terminate()
                try:node.wait(timeout=5)
                except subprocess.TimeoutExpired:node.kill();node.wait(timeout=5)
                node.stderr.close()
            server.should_exit=True;thread.join(timeout=10)
            fixture.tearDown()
            self.assertFalse(thread.is_alive())

if __name__=='__main__':unittest.main()
