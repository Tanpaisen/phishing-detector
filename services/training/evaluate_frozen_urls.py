"""G1.16: evaluate sealed local research artifacts under a frozen final protocol."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import numpy as np
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits
import materialize_url_models as materializer
import url_final_statistics as statistics
from common import base, rows, checked_file, output_dir, save_manifest
m = materializer
g13 = m.g13
VERSION = 'url-final-evaluation-v1'
SOURCES = ('phiusiil_test','external_holdout')
BATCH_SIZE = 512


def code_paths():
    modules=(m,m.transforms,base,m.freeze,g13,g13.stable,g13.collector,g13.thresholds,
             g13.ex,g13.ex.features,g13.ex.dg,g13.ex.dg.ms,g13.ex.dg.ms.ev)
    paths={Path(module.__file__).name:Path(module.__file__) for module in modules}
    paths['url_analysis.py']=base.ROOT/'services/ai/url_analysis.py'
    paths['url_features.py']=base.ROOT/'packages/python-core/src/phishing_core/url_features.py'
    return paths


def preflight(artifacts,plan_run,comparison,dataset,external):
    plan=m.validate_plan(plan_run,comparison,dataset,external)
    am=base.load_json(artifacts/'manifest.json')
    if am['version']!=m.VERSION or am['model_filenames']!=m.FILENAMES:
        raise base.TrainingError('Unknown artifact package.')
    names={'report.json','evaluation-plan.json',*m.FILENAMES.values()}
    if set(am['files'])!=names:raise base.TrainingError('Unexpected artifact filenames.')
    if am['runtime']!=base.environment() or am['runtime']!=plan['runtime']:
        raise base.TrainingError('Use the frozen artifact runtime.')
    paths=code_paths()
    if set(paths)!=set(am['code_sha256']):raise base.TrainingError('Artifact code inventory differs.')
    for name,path in paths.items():
        if base.sha(path)!=am['code_sha256'][name]:raise base.TrainingError('Artifact runtime code changed.')
    for name in sorted(names):checked_file(artifacts,am,name)
    report=base.load_json(artifacts/'report.json')
    if base.load_json(artifacts/'evaluation-plan.json')!=plan:raise base.TrainingError('Artifact plan differs.')
    plan_hash=base.sha(plan_run/'evaluation-plan.json')
    if am['plan_sha256']!=plan_hash or report['plan_sha256']!=plan_hash or am['files']['evaluation-plan.json']!=plan_hash:
        raise base.TrainingError('Plan hash link differs.')
    if report['status']!='VALIDATED_ARTIFACTS_SEALED_RESEARCH_ONLY' or report['artifact_roundtrip_checked'] is not True:
        raise base.TrainingError('Unvalidated artifacts.')
    for key in ('final_test_read','external_holdout_read','final_evaluation_started','deployment_approved','model_activated','threshold_search_performed'):
        if report[key] is not False:raise base.TrainingError('Unexpected artifact lifecycle state.')
    if report['runtime']!=plan['runtime'] or report['train_rows']!=plan['train_rows'] or report['workers']!=plan['workers']:
        raise base.TrainingError('Artifact training metadata differs.')
    for key,value in plan['representation_fingerprints'].items():
        if report['representation'][key]!=value:raise base.TrainingError('Artifact representation differs.')
    if set(report['validation_after_reload'])!=set(m.FILENAMES):raise base.TrainingError('Artifact validation models differ.')
    for model,filename in m.FILENAMES.items():
        if set(report['validation_after_reload'][model])!=set(plan['materialization_before_final_read']['reference_at_0_5'][model]):
            raise base.TrainingError('Artifact validation sources differ.')
        if report['model_artifacts_sha256'][model]!=am['files'][filename]:raise base.TrainingError('Model hash link differs.')
        for cap,point in plan['operating_points'][model].items():
            if report['thresholds'][model][cap]!=point['threshold']:raise base.TrainingError('Artifact threshold differs.')
        for source,measured in report['validation_after_reload'][model].items():
            expected=plan['materialization_before_final_read']['reference_at_0_5'][model][source]
            if measured['at_0_5']['confusion_matrix']!=expected['confusion_matrix']:raise base.TrainingError('Artifact validation differs.')
            for metric in ('average_precision','roc_auc'):
                if not np.isclose(measured['at_0_5'][metric],expected[metric],rtol=0,atol=1e-8):raise base.TrainingError('Artifact validation ranking differs.')
            for cap,point in plan['operating_points'][model].items():
                actual=measured['frozen_operating_points'][cap]
                if actual['threshold']!=point['threshold'] or actual['confusion_matrix']!=point['validation_sources'][source]['confusion_matrix']:
                    raise base.TrainingError('Artifact frozen-point validation differs.')
    identity=hashlib.sha256(json.dumps({'plan_sha256':plan_hash,'models':report['model_artifacts_sha256']},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if identity!=am['artifact_set_id'] or identity!=report['artifact_set_id']:raise base.TrainingError('Artifact-set identity differs.')
    if am['input_manifests_sha256']!=plan['input_manifests_sha256'] or am['primary_sha256']!=plan['primary_source_sha256']:
        raise base.TrainingError('Artifact source provenance differs.')
    dm=base.validate_manifest(dataset)  # validates known train/validation; does not read final test
    em=base.load_json(external/'manifest.json')
    ev=g13.ex.dg.ms.ev
    if em['runtime']!=ev.prep.runtime() or em['code_sha256']!=base.sha(Path(ev.intake.__file__)) or em['source']!=base.load_json(ev.intake.LOCK):
        raise base.TrainingError('External intake environment/source differs.')
    if em['source']['sha256']!=plan['primary_source_sha256'] or em['base_dataset_manifest_sha256']!=base.sha(dataset/'manifest.json'):
        raise base.TrainingError('External base/primary source link differs.')
    for name in ('development.jsonl','report.json'):checked_file(external,em,name)
    for source,folder,manifest in [('phiusiil_test',dataset,dm),('external_holdout',external,em)]:
        final=plan['final_sets'][source]
        if final['stored_sha256']!=manifest['files'][final['filename']]:raise base.TrainingError('Stored final-file hash differs.')
        if not (folder/final['filename']).is_file():raise base.TrainingError('Final file missing; no final data opened.')
    return plan,am,dm,em,paths


def cohort(path,expected,kind,source=None,role=None):
    raw=[];labels=[];groups=[];ids=set();group_set=set();coverage=Counter()
    for r in rows(path):
        inspected=base.inspect_url(r['input_url']);canonical=inspected['url']['normalized_url']
        sid=g13.ex.dg.ms.ev.prep.digest_text(canonical);group=g13.ex.dg.ms.ev.prep.grouping(inspected)
        if r['sample_id']!=sid or r['group_id']!=group or r.get('normalized_url',canonical)!=canonical or sid in ids:
            raise base.TrainingError('Cohort fingerprint, grouping or uniqueness differs.')
        if type(r['y']) is not int or r['y'] not in (0,1):raise base.TrainingError('Invalid cohort label.')
        if kind=='base':
            if r['source_label'] not in ('0','1') or r['y']!=1-int(r['source_label']):raise base.TrainingError('Base label mapping differs.')
        else:
            if r['role']!=role or g13.ex.dg.ms.ev.intake.role(group)!=role:raise base.TrainingError('External role mismatch.')
            if r['source_id']!=source['source_id'] or r['source_label'] not in source['label_map'] or r['y']!=source['label_map'][r['source_label']]:
                raise base.TrainingError('External source/label mapping differs.')
            if r['scheme']!=inspected['url']['scheme'] or r['url_length']!=inspected['features']['url_length']:
                raise base.TrainingError('External URL metadata differs.')
        coverage['http_legitimate']+=int(inspected['url']['scheme']=='http' and r['y']==0)
        coverage['https_phishing']+=int(inspected['url']['scheme']=='https' and r['y']==1)
        coverage['legitimate_length_ge_34']+=int(r['y']==0 and inspected['features']['url_length']>=34)
        ids.add(sid);group_set.add(group);raw.append(r['input_url']);labels.append(r['y']);groups.append(group)
    counts=dict(Counter(str(y) for y in labels))
    if len(raw)!=expected['rows'] or len(group_set)!=expected['groups'] or counts!=expected['labels'] or set(labels)!={0,1}:
        raise base.TrainingError('Cohort counts/classes differ from frozen metadata.')
    if 'coverage' in expected and dict(coverage)!=expected['coverage']:raise base.TrainingError('Frozen coverage accounting differs.')
    return {'raw':raw,'y':np.asarray(labels,dtype=np.int64),'groups':groups,'ids':ids,'group_set':group_set,
            'coverage':{'input_rows':len(raw),'scored_rows':len(raw),'rejected_rows':0,'fraction':1.0,'scope':'Previously cleaned frozen cohort; not all original source rows.'}}


def known_index(dataset,external,em):
    dr=base.load_json(dataset/'report.json');er=base.load_json(external/'report.json')
    ids=set();groups=set()
    for path,expected,kind,source,role in [(dataset/'train.jsonl',dr['splits']['train'],'base',None,None),
        (dataset/'validation.jsonl',dr['splits']['validation'],'base',None,None),
        (external/'development.jsonl',er['splits']['development'],'external',em['source'],'development')]:
        c=cohort(path,expected,kind,source,role)
        g13.ex.dg.ms.assert_disjoint(ids,groups,c['ids'],c['group_set'])
        ids.update(c['ids']);groups.update(c['group_set'])
    return ids,groups


def load_models(artifacts,manifest,plan):
    models={}
    for model,filename in m.FILENAMES.items():
        # Only fixed files from the user's own sealed G1.15 package, after all preflight checks.
        pipeline=m.checked_local_load(artifacts/filename,manifest['files'][filename])
        if not isinstance(pipeline,Pipeline) or list(pipeline.classes_)!=[0,1]:raise base.TrainingError('Unexpected artifact pipeline/classes.')
        keys=['normalize','tfidf','classifier'] if model=='character_lr' else ['features','classifier']
        if list(pipeline.named_steps)!=keys:raise base.TrainingError('Artifact pipeline steps differ.')
        if model=='character_lr':
            if not isinstance(pipeline.named_steps['normalize'],m.NormalizeURLTransformer) or not isinstance(pipeline.named_steps['tfidf'],g13.TfidfVectorizer):
                raise base.TrainingError('Character preprocessing type differs.')
            vector=pipeline.named_steps['tfidf']
            digest=hashlib.sha256(json.dumps(sorted((term,int(i)) for term,i in vector.vocabulary_.items()),ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
            idf=hashlib.sha256(np.asarray(vector.idf_,dtype='>f8').tobytes()).hexdigest()
            if digest!=plan['representation_fingerprints']['vocabulary_sha256'] or idf!=plan['representation_fingerprints']['idf_sha256']:
                raise base.TrainingError('Loaded representation fingerprint differs.')
        elif not isinstance(pipeline.named_steps['features'],m.StructuralURLTransformer):raise base.TrainingError('RF preprocessing type differs.')
        expected=plan['classifier_params'] if model=='character_lr' else plan['random_forest_params']
        actual=pipeline.named_steps['classifier'].get_params()
        if any(actual[k]!=v for k,v in expected.items()):raise base.TrainingError('Artifact classifier parameters differ.')
        models[model]=pipeline
    return models


def write_event(path,event):
    with path.open('x',encoding='utf-8',newline='\n') as f:
        json.dump(event,f,sort_keys=True,indent=2,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())


def journal_location(dataset,plan):
    pair={k:plan['input_manifests_sha256'][k] for k in ('dataset','external')}
    key=hashlib.sha256(json.dumps(pair,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return dataset/'evaluation-history'/key


def begin_journal(path,metadata):
    path.parent.mkdir(parents=True,exist_ok=True)
    try:path.mkdir()
    except FileExistsError:raise base.TrainingError('Evaluation history already exists for these datasets; do not delete it or retry with another output directory.')
    write_event(path/'started.json',{'event':'FINAL_EVALUATION_STARTED','recorded_at':datetime.now(timezone.utc).isoformat(),**metadata})


def score(models,cohort_data,workers):
    scores={}
    with threadpool_limits(limits=workers):
        for name,model in models.items():
            parts=[]
            for start in range(0,len(cohort_data['raw']),BATCH_SIZE):
                values=np.asarray(model.predict_proba(cohort_data['raw'][start:start+BATCH_SIZE]))
                if values.shape!=(min(BATCH_SIZE,len(cohort_data['raw'])-start),2):raise base.TrainingError('Unexpected prediction shape.')
                parts.append(values[:,1])
            scores[name]=np.concatenate(parts)
            g13.thresholds.validate_arrays(cohort_data['y'],scores[name])
    return scores


def evaluate(artifacts,plan_run,comparison,dataset,external,output):
    if output.exists():raise base.TrainingError('Use a new output directory.')
    plan,am,dm,em,paths=preflight(artifacts,plan_run,comparison,dataset,external)
    journal=journal_location(dataset,plan)
    if journal.exists():raise base.TrainingError('Final evaluation history already exists; preserve it and investigate before any retry.')
    known_ids,known_groups=known_index(dataset,external,em)
    models=load_models(artifacts,am,plan)
    watched=[*paths.values(),Path(__file__),Path(statistics.__file__),
        artifacts/'manifest.json',*[artifacts/name for name in am['files']],
        plan_run/'manifest.json',plan_run/'evaluation-plan.json',comparison/'manifest.json',comparison/'report.json',comparison/'protocol.json',
        dataset/'manifest.json',dataset/'report.json',dataset/'train.jsonl',dataset/'validation.jsonl',
        external/'manifest.json',external/'report.json',external/'development.jsonl']
    snapshot={str(p):base.sha(p) for p in watched}
    # Repeat preflight before marking the irreversible observation boundary.
    if preflight(artifacts,plan_run,comparison,dataset,external)[0]!=plan:raise base.TrainingError('Plan changed during preflight.')
    begun=False
    try:
        with output_dir(output) as stage:
            begin_journal(journal,{'plan_sha256':am['plan_sha256'],'artifact_set_id':am['artifact_set_id'],
                'artifacts_manifest_sha256':base.sha(artifacts/'manifest.json'),
                'evaluator_sha256':base.sha(Path(__file__)),'statistics_sha256':base.sha(Path(statistics.__file__)),
                'input_manifests_sha256':{k:plan['input_manifests_sha256'][k] for k in ('dataset','external')}})
            begun=True
            cohorts={}
            ids=set(known_ids);groups=set(known_groups)
            for source,folder,manifest,kind,role in [('phiusiil_test',dataset,dm,'base',None),('external_holdout',external,em,'external','holdout')]:
                final=plan['final_sets'][source]
                checked_file(folder,manifest,final['filename'])  # FIRST final-file read, after durable STARTED
                cohorts[source]=cohort(folder/final['filename'],final['expected_counts'],kind,em['source'] if kind=='external' else None,role)
                g13.ex.dg.ms.assert_disjoint(ids,groups,cohorts[source]['ids'],cohorts[source]['group_set'])
                ids.update(cohorts[source]['ids']);groups.update(cohorts[source]['group_set'])
            rng=np.random.Generator(np.random.PCG64(plan['evaluation']['confidence_intervals']['seed']))
            results={}
            for source in SOURCES:
                print('Scoring frozen final source: '+source,file=sys.stderr,flush=True)
                c=cohorts[source];scores=score(models,c,plan['workers']);metrics={}
                for model in statistics.MODELS:
                    ranking=base.metrics(c['y'],scores[model])
                    points={}
                    for cap in statistics.CAPS:
                        threshold=plan['operating_points'][model][cap]['threshold']
                        measured=g13.thresholds.point(c['y'],scores[model],threshold)
                        points[cap]={'threshold':threshold,**measured,'exceeds_validation_fpr_cap':measured['fpr']>float(cap)}
                    metrics[model]={'average_precision':ranking['average_precision'],'roc_auc':ranking['roc_auc'],'operating_points':points}
                intervals=statistics.paired_bootstrap(c['y'],c['groups'],scores,plan['operating_points'],rng)
                differences={}
                for cap in statistics.CAPS:
                    a=metrics['character_lr']['operating_points'][cap];b=metrics['random_forest']['operating_points'][cap]
                    differences[cap]={k:None if a[k] is None or b[k] is None else a[k]-b[k] for k in statistics.METRICS}
                results[source]={'rows':len(c['raw']),'groups':len(c['group_set']),'labels':dict(Counter(str(v) for v in c['y'])),
                    'coverage':c['coverage'],'models':metrics,'candidate_minus_reference':differences,'uncertainty':intervals}
            for source,folder,manifest in [('phiusiil_test',dataset,dm),('external_holdout',external,em)]:
                checked_file(folder,manifest,plan['final_sets'][source]['filename'])
            if any(base.sha(Path(p))!=digest for p,digest in snapshot.items()):raise base.TrainingError('Frozen inputs/code changed during evaluation.')
            summary={cap:{model:min(results[s]['models'][model]['operating_points'][cap]['recall'] for s in SOURCES)
                          for model in statistics.MODELS} for cap in statistics.CAPS}
            report={'stage':'G1.16','version':VERSION,'status':'FINAL_EVALUATION_COMPLETE_RESEARCH_ONLY',
                'plan_sha256':am['plan_sha256'],'artifact_set_id':am['artifact_set_id'],
                'artifacts_manifest_sha256':snapshot[str(artifacts/'manifest.json')],
                'runtime':base.environment(),'workers':plan['workers'],'prediction_batch_size':BATCH_SIZE,
                'score_kind':'MODEL_SCORE','positive_class':1,'calibration':None,
                'results':results,'minimum_source_recall':summary,'confidence_interval_protocol':plan['evaluation']['confidence_intervals'],
                'thresholds':{model:{cap:p['threshold'] for cap,p in points.items()} for model,points in plan['operating_points'].items()},
                'final_test_read':True,'external_holdout_read':True,'training_performed':False,'threshold_search_performed':False,
                'deployment_approved':False,'model_activated':False,'journal_directory':str(journal),
                'limitations':['Historical source labels and prepared-cohort coverage; not real-world recall or all-source-row performance.',
                    'Group separation does not prove campaign independence.','Bootstrap intervals do not include source/label/adaptive-selection uncertainty.',
                    'Final sets are now observed; do not tune on them or claim a later reuse is an untouched test.',
                    'No production acceptance decision or model activation.']}
            base.write_json(stage/'report.json',report)
            save_manifest(stage,{'version':VERSION,'plan_sha256':am['plan_sha256'],'artifact_set_id':am['artifact_set_id'],
                'artifacts_manifest_sha256':snapshot[str(artifacts/'manifest.json')],
                'code_sha256':{Path(__file__).name:base.sha(Path(__file__)),Path(statistics.__file__).name:base.sha(Path(statistics.__file__))},
                'final_files_sha256':{source:plan['final_sets'][source]['stored_sha256'] for source in SOURCES}})
        write_event(journal/'completed.json',{'event':'FINAL_EVALUATION_COMPLETED','recorded_at':datetime.now(timezone.utc).isoformat(),
            'report_sha256':base.sha(output/'report.json'),'manifest_sha256':base.sha(output/'manifest.json'),'output_directory':str(output)})
        return report
    except BaseException as error:
        if begun:
            write_event(journal/'failed.json',{'event':'FINAL_EVALUATION_FAILED','recorded_at':datetime.now(timezone.utc).isoformat(),
                'error_type':type(error).__name__,'final_data_may_have_been_observed':True,'retry_automatically_allowed':False})
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('artifact-run','plan-run','comparison-run','dataset','external','output'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();r=evaluate(a.artifact_run,a.plan_run,a.comparison_run,a.dataset,a.external,a.output)
    print(json.dumps({'status':r['status'],'artifact_set_id':r['artifact_set_id'],'minimum_source_recall':r['minimum_source_recall'],
                      'report_file':str(a.output/'report.json'),'journal_directory':r['journal_directory']},indent=2))


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:
        print('ERROR: '+(str(error) if isinstance(error,base.TrainingError) else type(error).__name__+': check frozen inputs/runtime.'),file=sys.stderr)
        raise SystemExit(1)
