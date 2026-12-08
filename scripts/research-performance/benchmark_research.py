"""G1.20 bounded, local, synthetic HTTP inference benchmark; no dataset/model reads."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import math
import platform
from pathlib import Path
import socket
import sys
import threading
import time
import uuid
import psutil

ROOT=Path(__file__).resolve().parents[2]
HASH_KEYS=('artifact_set_id','model_sha256','plan_sha256','artifact_manifest_sha256')
LIMITATIONS=['Chỉ là suy luận nghiên cứu, chưa xác minh website.', 'Điểm dưới ngưỡng không chứng minh URL an toàn.', 'Không truy cập website, DNS hoặc chuyển hướng; chưa có SHAP.']
IDENTITY=(*HASH_KEYS,'threshold','model_name','policy_version')
BASE_KEYS={'schema_version','request_id',*IDENTITY,'model_loaded','model_activated','deployment_approved'}
RESULT_KEYS=BASE_KEYS|{'stage','task_type','score','score_type','calibration_version','predicted_label','risk_level','explanation_status','evidence','limitations'}


def valid(value,profile,ready=False):
    if type(value) is not dict:return False
    try:uuid.UUID(value['request_id'])
    except (KeyError,ValueError,TypeError,AttributeError):return False
    if any(value.get(k)!=profile[k] for k in IDENTITY):return False
    if value.get('model_loaded') is not True or value.get('model_activated') is not False or value.get('deployment_approved') is not False:return False
    if ready:return set(value)==BASE_KEYS|{'status'} and value['schema_version']=='url-research-ready-v1' and value['status']=='ready'
    score=value.get('score')
    if type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=1:return False
    positive=score>=profile['threshold']
    return (set(value)==RESULT_KEYS and value['schema_version']=='url-research-inference-v1' and value['stage']=='HTTP_RESEARCH_INFERENCE' and
        value['task_type']=='PHISHING_DETECTION' and value['score_type']=='MODEL_SCORE' and value['calibration_version'] is None and
        value['risk_level']==('HIGH_RISK' if positive else 'NEEDS_REVIEW') and value['predicted_label']==('PHISHING' if positive else 'LEGITIMATE') and
        value['explanation_status']=='UNAVAILABLE' and value['evidence']==[] and value['limitations']==LIMITATIONS)


def classify(status,value,profile,request_id,ready=False):
    if type(value) is not dict or value.get('request_id')!=request_id:return 'contract_error'
    if status==200:return 'success' if valid(value,profile,ready) else 'contract_error'
    code=value.get('error',{}).get('code') if isinstance(value.get('error'),dict) else None
    known={(429,'RATE_LIMITED'):'rate_limited',(503,'INFERENCE_BUSY'):'busy',(504,'AI_TIMEOUT'):'server_timeout',
        (503,'MODEL_NOT_READY'):'not_ready',(503,'MODEL_LOAD_FAILED'):'not_ready',(503,'AI_UNAVAILABLE'):'unavailable',
        (503,'INFERENCE_FAILED'):'inference_failed',(502,'MODEL_OUTPUT_INVALID'):'contract_error',(502,'AI_CONTRACT_ERROR'):'contract_error',
        (401,'UNAUTHORIZED'):'unauthorized',(422,'INVALID_URL'):'rejected_url',(422,'INVALID_INPUT'):'rejected_input'}
    return known.get((status,code),'http_error')


def synthetic_url(index):
    bases=('https://example.com/','https://login.example.org/Login','https://bücher.de/ĐăngNhập','http://example.net/path/subpath')
    return bases[index%len(bases)]+f'?sample={index}&case=A%2Fb#Section'


class Client:
    def __init__(self,token,profile,port=3001):
        self.token=token;self.profile=profile;self.port=port;self.connection=None
    def close(self):
        if self.connection is not None:self.connection.close();self.connection=None
    def call(self,index=None):
        started=time.perf_counter();status=None;scheduler=None
        try:
            if self.connection is None:self.connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=12)
            ready=index is None
            headers={'X-Research-Token':self.token,'Content-Type':'application/json'}
            body=None if ready else json.dumps({'url':synthetic_url(index)},ensure_ascii=False).encode('utf-8')
            self.connection.request('GET' if ready else 'POST','/api/v1/research/ready' if ready else '/api/v1/research/url/predict',body,headers)
            response=self.connection.getresponse();status=response.status
            marker=response.getheader('X-Research-Scheduler')
            scheduler=marker if marker=='bounded-fifo-v1' else None
            data=response.read(65537)
            if len(data)>65536 or response.getheader('Content-Type','').split(';')[0].lower()!='application/json':
                outcome='contract_error';self.close()
            else:
                outcome=classify(status,json.loads(data),self.profile,response.getheader('X-Request-ID',''),ready)
        except (TimeoutError,socket.timeout):outcome='transport_timeout';self.close()
        except (OSError,http.client.HTTPException):outcome='transport_error';self.close()
        except (ValueError,TypeError,KeyError,RecursionError):outcome='contract_error';self.close()
        return {'outcome':outcome,'http_status':status,'server_scheduler':scheduler,'latency_ms':(time.perf_counter()-started)*1000}


def percentile(values,q):
    if not values:return None
    values=sorted(values);index=(len(values)-1)*q;low=math.floor(index);high=math.ceil(index)
    return values[low]+(values[high]-values[low])*(index-low)


def summary(results,seconds):
    success=[r['latency_ms'] for r in results if r['outcome']=='success']
    counts=dict(Counter(r['outcome'] for r in results))
    return {'attempts':len(results),'successes':len(success),'outcomes':counts,
        'outcome_fractions':{k:v/len(results) for k,v in counts.items()} if results else {},
        'wall_seconds':seconds,'successful_requests_per_second':len(success)/seconds if seconds>0 else None,
        'success_latency_ms':{'count':len(success),'p50':percentile(success,.5),'p95':percentile(success,.95),'p99':percentile(success,.99),
            'max':max(success) if success else None},
        'all_attempt_latency_ms':{'p50':percentile([r['latency_ms'] for r in results],.5),'p95':percentile([r['latency_ms'] for r in results],.95)},
        'tail_estimate_warning':'Only 24 attempts per case, often fewer successes; p95/p99 are descriptive small-sample estimates, not an SLA.'}


class MemoryMonitor:
    def __init__(self,pids):
        self.roots={};self.errors=0;self.samples=0;self.peak=0;self.per_root={};self.stop_event=threading.Event();self.thread=None
        for label,pid in pids.items():
            if pid is not None:
                process=psutil.Process(pid);self.roots[label]=(process,process.create_time());self.per_root[label]=0
    def sample(self):
        seen={};sums={};complete=True
        for label,(root,created) in self.roots.items():
            try:
                if not root.is_running() or psutil.Process(root.pid).create_time()!=created:raise psutil.NoSuchProcess(root.pid)
                members=[root,*root.children(recursive=True)];rss=0
                for process in members:
                    value=process.memory_info().rss;rss+=value;seen[(process.pid,process.create_time())]=value
                sums[label]=rss
            except (psutil.Error,OSError):self.errors+=1;complete=False
        if complete and self.roots:
            self.samples+=1;self.peak=max(self.peak,sum(seen.values()))
            for label,value in sums.items():self.per_root[label]=max(self.per_root[label],value)
    def start(self):
        if not self.roots:return
        self.sample()
        def loop():
            while not self.stop_event.wait(.1):self.sample()
        self.thread=threading.Thread(target=loop,daemon=True);self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=2)
        return {'status':'UNAVAILABLE' if not self.roots or not self.samples else ('PARTIAL' if self.errors else 'SAMPLED'),
            'sample_interval_ms':100,'valid_samples':self.samples,'sample_errors':self.errors,
            'combined_peak_rss_bytes':self.peak if self.samples else None,
            'peak_rss_bytes_by_root':self.per_root if self.samples else {},
            'roots':{label:p.pid for label,(p,_) in self.roots.items()},
            'scope':'Provided Node/AI PID subtrees only; AI children include model worker. RSS sums can double-count shared pages. Sampling can miss short peaks; not total machine memory.'}


def run_case(token,profile,concurrency,offset,port=3001):
    # Fixed closed-loop, 24 attempts. A persistent connection per lane; no retries.
    barrier=threading.Barrier(concurrency)
    def lane(number):
        client=Client(token,profile,port);barrier.wait()
        try:return [client.call(offset+i) for i in range(number,24,concurrency)]
        finally:client.close()
    started=time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures=[pool.submit(lane,i) for i in range(concurrency)]
        records=[r for future in futures for r in future.result()]
    return {'concurrency':concurrency,'load_model':'closed-loop fixed-attempts, no retries',**summary(records,time.perf_counter()-started)}


def run(config_path,output,node_pid=None,ai_pid=None):
    # Exclusive output created first; failures never silently overwrite an earlier measurement.
    with Path(output).open('x',encoding='utf-8',newline='\n') as stream:
        report={'stage':'G1.20','version':'research-http-benchmark-v1','status':'PREFLIGHT_FAILED',
            'dataset_read':False,'model_files_read':False,'model_training_performed':False,'cases':{},'memory':None,
            'host':{'os':platform.system(),'python':platform.python_version(),'logical_cpus':psutil.cpu_count(),
                'physical_cpus':psutil.cpu_count(logical=False),'total_ram_bytes':psutil.virtual_memory().total}}
        monitor=None
        try:
            config=json.loads(Path(config_path).read_text(encoding='utf-8'));token=config['RESEARCH_CLIENT_TOKEN']
            profile_bytes=Path(config['RESEARCH_PROFILE_PATH']).read_bytes();profile=json.loads(profile_bytes)
            if (type(profile) is not dict or type(profile.get('threshold')) not in (int,float) or
                not math.isfinite(profile['threshold']) or profile['threshold']<0):raise ValueError('INVALID_PROFILE')
            report['profile_sha256']=hashlib.sha256(profile_bytes).hexdigest()
            report['identity']={k:profile[k] for k in IDENTITY}
            report['protocol']={'target':'http://127.0.0.1:3001/api/v1/research','warmup_requests':3,'requests_per_case':24,'concurrency':[1,4],
                'max_http_calls':53,'input_source':'synthetic-url-template-v1','no_auto_retry':True,'proxy_used':False}
            monitor=MemoryMonitor({'node':node_pid,'ai':ai_pid});monitor.start()
            client=Client(token,profile)
            try:
                report['readiness_before']=client.call()
                if report['readiness_before']['outcome']!='success':raise ValueError('PREFLIGHT_FAILED')
                report['warmup_outcomes']=dict(Counter(client.call(i)['outcome'] for i in range(3)))
                if report['warmup_outcomes']!={'success':3}:raise ValueError('WARMUP_FAILED')
                report['cases']['sequential']=run_case(token,profile,1,100)
                report['cases']['concurrent_4']=run_case(token,profile,4,200)
                report['readiness_after']=client.call()
                report['status']='MEASUREMENT_COMPLETE' if report['readiness_after']['outcome']=='success' else 'MEASUREMENT_COMPLETE_SERVICE_NOT_READY'
            finally:client.close()
        except Exception:
            report['status']='MEASUREMENT_ABORTED' if report['cases'] else 'PREFLIGHT_FAILED'
            report['error']='Check local services, profile/config and PID permissions; no secrets or exception details exported.'
        finally:
            if monitor:report['memory']=monitor.stop()
            report['limitations']=['Synthetic URLs are not a representative traffic or accuracy dataset.',
                'Single-admission service deliberately rejects concurrent work; busy/429 are not successful throughput.',
                'Prior requests share the 60/minute rate window; rate-limited measurements must be reported, not counted as inference.',
                'Warm service only; not model startup latency. No production acceptance threshold is inferred.']
            json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')
        return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--node-pid',type=int);p.add_argument('--ai-pid',type=int)
    a=p.parse_args()
    try:r=run(a.config,a.output,a.node_pid,a.ai_pid)
    except OSError:print(json.dumps({'error':'OUTPUT_UNAVAILABLE_OR_ALREADY_EXISTS'}));return 1
    print(json.dumps({'status':r['status'],'server_scheduler':r.get('readiness_before',{}).get('server_scheduler'),'cases':r['cases'],'memory':r['memory']},ensure_ascii=False,indent=2))
    return 0 if r['status']=='MEASUREMENT_COMPLETE' else 1

if __name__=='__main__':raise SystemExit(main())
