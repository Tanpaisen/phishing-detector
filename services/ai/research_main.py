"""Opt-in loopback research service, separate from legacy inspection and public scans."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
import os
from pathlib import Path
import re
import secrets
import uuid
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from research_worker import ResearchWorker, WorkerError

LIMITATIONS = ['Chỉ là suy luận nghiên cứu, chưa xác minh website.',
    'Điểm dưới ngưỡng không chứng minh URL an toàn.',
    'Không truy cập website, DNS hoặc chuyển hướng; chưa có SHAP.']
HASH_KEYS = ('artifact_set_id','model_sha256','plan_sha256','artifact_manifest_sha256')
PROFILE_KEYS = {'schema_version','policy_version','model_name','threshold',*HASH_KEYS}
RESULT_KEYS = {'schema_version','stage','request_id',*HASH_KEYS,'model_name','policy_version','task_type',
    'score','score_type','calibration_version','threshold','predicted_label','risk_level','explanation_status',
    'evidence','deployment_approved','model_activated','model_loaded','limitations'}


def load_profile(path):
    p = json.loads(Path(path).read_text(encoding='utf-8'))
    if (set(p) != PROFILE_KEYS or p['schema_version'] != 'url-research-profile-v1' or
        p['policy_version'] != 'url-research-review-v1' or p['model_name'] != 'character_lr' or
        any(not isinstance(p[k],str) or not re.fullmatch('[0-9a-f]{64}',p[k]) for k in HASH_KEYS) or
        type(p['threshold']) not in (int,float) or not math.isfinite(p['threshold']) or p['threshold'] < 0):
        raise ValueError('RESEARCH_CONFIG_INVALID')
    return p


def valid_result(value, profile):
    if not isinstance(value,dict) or set(value) != RESULT_KEYS:return False
    if any(value[k] != profile[k] for k in (*HASH_KEYS,'threshold','model_name','policy_version')):return False
    score=value['score']
    if type(score) not in (int,float) or not math.isfinite(score) or not 0 <= score <= 1:return False
    positive = score >= profile['threshold']
    return (value['schema_version']=='url-offline-inference-v1' and value['stage']=='OFFLINE_RESEARCH_INFERENCE' and
        value['task_type']=='PHISHING_DETECTION' and value['score_type']=='MODEL_SCORE' and value['calibration_version'] is None and
        value['predicted_label']==('PHISHING' if positive else 'LEGITIMATE') and
        value['risk_level']==('HIGH_RISK' if positive else 'NEEDS_REVIEW') and value['explanation_status']=='UNAVAILABLE' and
        value['evidence']==[] and value['deployment_approved'] is False and value['model_activated'] is False and
        value['model_loaded'] is True and value['limitations']==LIMITATIONS)


def unique_object(pairs):
    value={}
    for k,v in pairs:
        if k in value:raise ValueError('duplicate')
        value[k]=v
    return value


def create_app(config=None, worker_factory=ResearchWorker):
    config = dict(os.environ if config is None else config)
    enabled=config.get('RESEARCH_INFERENCE_ENABLED')=='1'
    token=config.get('RESEARCH_SERVICE_TOKEN','')
    profile=None
    if enabled:
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',token):raise ValueError('RESEARCH_CONFIG_INVALID')
        try:
            profile=load_profile(config['RESEARCH_PROFILE_PATH'])
            artifact_run=Path(config['RESEARCH_ARTIFACT_RUN'])
        except Exception:raise ValueError('RESEARCH_CONFIG_INVALID') from None
    worker=None
    startup_error='RESEARCH_DISABLED' if not enabled else 'MODEL_NOT_READY'
    tasks=set()

    @asynccontextmanager
    async def lifespan(app):
        nonlocal worker,startup_error
        if enabled:
            worker=worker_factory(artifact_run,profile)
            try:
                await asyncio.to_thread(worker.start)
                startup_error=None
            except Exception:
                startup_error='MODEL_LOAD_FAILED'
        yield
        if worker is not None:await asyncio.to_thread(worker.stop)
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)

    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

    def response(request,status,code):
        return JSONResponse(status_code=status,content={'request_id':request.state.request_id,
            'error':{'code':code,'message':'Không thể xử lý yêu cầu suy luận nghiên cứu.'}},
            headers={'Cache-Control':'no-store','X-Request-ID':request.state.request_id,
                     **({'Retry-After':'1'} if code=='INFERENCE_BUSY' else {})})

    @app.middleware('http')
    async def guarded(request,call_next):
        supplied=request.headers.get('X-Request-ID','')
        try:request.state.request_id=str(uuid.UUID(supplied))
        except ValueError:request.state.request_id=str(uuid.uuid4())
        if not enabled:return response(request,503,'RESEARCH_DISABLED')
        provided=request.headers.get('X-Service-Token','')
        if not secrets.compare_digest(provided.encode(),token.encode()):return response(request,401,'UNAUTHORIZED')
        # Token-only local server-to-server routes; no browser cookies or CORS.
        if request.headers.get('origin') is not None:return response(request,403,'ORIGIN_NOT_ALLOWED')
        try:
            result=await call_next(request)
        except Exception:
            return response(request,500,'INTERNAL_ERROR')
        result.headers['Cache-Control']='no-store'
        result.headers['X-Request-ID']=request.state.request_id
        return result

    @app.get('/internal/v1/research/ready')
    async def ready(request:Request):
        if startup_error or worker is None or not worker.available():return response(request,503,startup_error or 'MODEL_NOT_READY')
        return {'schema_version':'url-research-ready-v1','request_id':request.state.request_id,'status':'ready',
            **{k:profile[k] for k in (*HASH_KEYS,'threshold','model_name','policy_version')},
            'model_loaded':True,'deployment_approved':False,'model_activated':False}

    @app.post('/internal/v1/research/url/predict')
    async def predict(request:Request):
        started=asyncio.get_running_loop().time()
        budget_header=request.headers.get('X-Inference-Timeout-Ms','8000')
        if not re.fullmatch(r'[0-9]{1,4}',budget_header) or not 1 <= int(budget_header) <= 8000:
            return response(request,422,'INVALID_INPUT')
        budget_ms=int(budget_header)
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
            return response(request,415,'UNSUPPORTED_MEDIA_TYPE')
        if request.headers.get('content-encoding','identity')!='identity':return response(request,415,'UNSUPPORTED_MEDIA_TYPE')
        data=bytearray()
        try:
            async with asyncio.timeout(2.0):
                async for chunk in request.stream():
                    data.extend(chunk)
                    if len(data)>65536:return response(request,413,'BODY_TOO_LARGE')
            body=json.loads(data.decode('utf-8'),object_pairs_hook=unique_object)
        except TimeoutError:return response(request,408,'BODY_TIMEOUT')
        except (ValueError,UnicodeError,RecursionError):return response(request,400,'INVALID_JSON')
        if type(body) is not dict or set(body)!={'url'} or not isinstance(body['url'],str) or not 1 <= len(body['url']) <= 4096:
            return response(request,422,'INVALID_INPUT')
        if startup_error or worker is None or not worker.available():return response(request,503,startup_error or 'MODEL_NOT_READY')
        if tasks:return response(request,503,'INFERENCE_BUSY')
        remaining=budget_ms/1000-(asyncio.get_running_loop().time()-started)
        if remaining<=0:return response(request,504,'AI_TIMEOUT')
        # A cancelled HTTP caller cannot release the worker gate early; predict owns it.
        task=asyncio.create_task(asyncio.to_thread(worker.predict,body['url'],remaining))
        tasks.add(task)
        def consume(done):
            tasks.discard(done)
            if not done.cancelled():done.exception()
        task.add_done_callback(consume)
        try:
            value=await asyncio.shield(task)
            if not valid_result(value,profile):
                await asyncio.to_thread(worker.stop)
                return response(request,502,'MODEL_OUTPUT_INVALID')
            return {**value,'schema_version':'url-research-inference-v1','stage':'HTTP_RESEARCH_INFERENCE',
                    'request_id':request.state.request_id}
        except WorkerError as error:
            statuses={'INVALID_URL':422,'AI_TIMEOUT':504,'INFERENCE_BUSY':503,'MODEL_NOT_READY':503,'INFERENCE_FAILED':503}
            code=error.code if error.code in statuses else 'INFERENCE_FAILED'
            return response(request,statuses[code],code)

    return app


load_dotenv(Path(__file__).with_name('.env'))
app=create_app()
