"""G1.15: materialize and validate frozen research artifacts without opening final sets."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import time
import warnings
import joblib
import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits
import freeze_url_evaluation as freeze
import compare_url_char_ngrams_stable as g13
import url_model_artifacts as transforms
from url_model_artifacts import NormalizeURLTransformer, StructuralURLTransformer
from common import base, rows, checked_file, output_dir, save_manifest
VERSION = 'url-frozen-artifacts-v1'
FILENAMES = {'character_lr': 'character-lr-v2.joblib', 'random_forest': 'random-forest-23.joblib'}


def fit_character(texts, y, weights, evaluations, workers):
    if (len(texts) != len(y) or len(y) != len(weights) or set(y.tolist()) != {0, 1}
        or not np.isfinite(weights).all() or np.any(weights <= 0)):
        raise base.TrainingError('Invalid training texts, labels or weights.')
    vectorizer = g13.TfidfVectorizer(**g13.VECTORIZER_PARAMS, dtype=np.float64)
    started = time.perf_counter()
    x = vectorizer.fit_transform(texts).tocsr()  # Vocabulary, document frequencies and IDF: TRAIN only.
    vector_seconds = time.perf_counter() - started
    classifier = g13.LogisticRegression(**g13.CLASSIFIER_PARAMS)
    with threadpool_limits(limits=workers), warnings.catch_warnings():
        warnings.simplefilter('error', ConvergenceWarning)
        started = time.perf_counter()
        classifier.fit(x, y, sample_weight=weights)
        fit_seconds = time.perf_counter() - started
        if list(classifier.classes_) != [0, 1]: raise base.TrainingError('Unexpected class order.')
        scores = {}; times = {}; matrices = {}
        for name, (documents, labels) in evaluations.items():
            started = time.perf_counter()
            features = vectorizer.transform(documents).tocsr()
            values = classifier.predict_proba(features)[:, 1]
            times[name] = time.perf_counter() - started
            g13.thresholds.validate_arrays(labels, values)
            scores[name] = values; matrices[name] = g13.sparse_stats(features)
    # Fingerprints only: vocabulary terms can contain private URL substrings.
    vocabulary_bytes = json.dumps(sorted((term, int(index)) for term, index in vectorizer.vocabulary_.items()), ensure_ascii=False,
                                  separators=(',', ':')).encode('utf-8')
    pipeline = Pipeline([('normalize', NormalizeURLTransformer()), ('tfidf', vectorizer), ('classifier', classifier)])
    return pipeline, scores, {'tfidf_train_seconds': vector_seconds, 'classifier_fit_seconds': fit_seconds,
                   'transform_and_batch_predict_seconds': times, 'iterations': classifier.n_iter_.tolist(),
                   'converged_without_warning': True, 'vocabulary_size': len(vectorizer.vocabulary_),
                   'vocabulary_sha256': hashlib.sha256(vocabulary_bytes).hexdigest(),
                   'idf_sha256': hashlib.sha256(np.asarray(vectorizer.idf_, dtype='>f8').tobytes()).hexdigest(),
                   'training_matrix': g13.sparse_stats(x), 'evaluation_matrices': matrices,
                   'vocabulary_exported': True, 'vocabulary_export_scope': 'PRIVATE_MODEL_ARTIFACT_ONLY', 'selection': vectorizer.selection_metadata_,
                   'ordered_train_text_sha256': g13.stable.ordered_text_hash(texts)}



def load_training(dataset, external, baseline, primary, g16, g18):
    g13.validate_protocol()
    expected = g13.collector.verify_g18(g18, dataset, external, baseline, g16, primary)
    g13.ex.dg.verify_run(g16, dataset, external, baseline)
    base.validate_manifest(dataset)
    em, _, er, _, _ = g13.ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
    if em['base_dataset_manifest_sha256'] != base.sha(dataset / 'manifest.json'):
        raise base.TrainingError('Base dataset differs.')
    dr = base.load_json(dataset / 'report.json')
    xt, yt, ti, tg = g13.ex.load_base(dataset, 'train', dr['splits']['train'])
    xv, yv, vi, vg = g13.ex.load_base(dataset, 'validation', dr['splits']['validation'])
    g13.ex.dg.ms.assert_disjoint(ti, tg, vi, vg)
    xe, ye, meta, records = g13.ex.load_external(external, er, em['source'])
    with primary.open(encoding='utf-8-sig', newline='') as f:
        g13.ex.dg.ms.verify_primary_rows(records, list(csv.DictReader(f)))
    g13.ex.dg.ms.assert_disjoint(ti | vi, tg | vg, {r['sample_id'] for r in meta}, {r['group_id'] for r in meta})
    mask = g13.ex.dg.ms.partition(meta, ye)
    if list(rows(g16 / 'external-assignments.jsonl')) != g13.ex.dg.assignments(meta, mask):
        raise base.TrainingError('Frozen external assignments differ.')
    x = np.concatenate((xt[g13.SCENARIO], xe[g13.SCENARIO][mask]))
    y = np.concatenate((yt, ye[mask]))
    source = np.concatenate((np.zeros(len(yt), dtype=int), np.ones(int(mask.sum()), dtype=int)))
    weights = g13.ex.dg.ms.weights_for(y, source)
    evaluations = {'phiusiil_validation': (xv[g13.SCENARIO], yv),
                   'external_reused_validation': (xe[g13.SCENARIO][~mask], ye[~mask])}
    # Frozen loaders validated normalized fingerprints and row order before text extraction.
    train_texts = g13.verified_texts(list(rows(dataset / 'train.jsonl')), yt)
    val_texts = g13.verified_texts(list(rows(dataset / 'validation.jsonl')), yv)
    external_texts = g13.verified_texts(records, ye)
    train_texts += [text for text, keep in zip(external_texts, mask) if keep]
    text_evaluations = {'phiusiil_validation': (val_texts, yv),
                        'external_reused_validation': ([text for text, keep in zip(external_texts, mask) if not keep], ye[~mask])}
    raw_evaluations = {'phiusiil_validation': ([r['input_url'] for r in rows(dataset / 'validation.jsonl')], yv),
                       'external_reused_validation': ([r['input_url'] for r, keep in zip(records, mask) if not keep], ye[~mask])}
    del xt, xv, xe, records
    return x, y, weights, evaluations, train_texts, text_evaluations, raw_evaluations, expected


def validate_plan(plan_run, comparison, dataset, external):
    pm = base.load_json(plan_run / 'manifest.json')
    if pm['version'] != freeze.VERSION: raise base.TrainingError('Unknown evaluation plan.')
    checked_file(plan_run, pm, 'evaluation-plan.json')
    if pm['script_sha256'] != base.sha(Path(freeze.__file__)):
        raise base.TrainingError('Frozen G1.14 implementation changed.')
    plan = base.load_json(plan_run / 'evaluation-plan.json')
    # Reconstruct from verified G1.13 files and dataset metadata; never trust edited gates.
    with tempfile.TemporaryDirectory(prefix='g115-plan-check-') as directory:
        expected = freeze.freeze(comparison, dataset, external, Path(directory) / 'reconstructed')
    if plan != expected: raise base.TrainingError('Evaluation plan differs from verified frozen sources.')
    return plan


def check_validation(plan, model, labels, scores):
    if set(scores) != set(freeze.SOURCES) or set(labels) != set(freeze.SOURCES):
        raise base.TrainingError('Both validation sources required.')
    results = {}
    for source in freeze.SOURCES:
        y, values = g13.thresholds.validate_arrays(labels[source], scores[source])
        at_half = base.metrics(y, values)
        reference = plan['materialization_before_final_read']['reference_at_0_5'][model][source]
        if at_half['confusion_matrix'] != reference['confusion_matrix']:
            raise base.TrainingError('Validation confusion matrix at 0.5 does not reproduce the plan.')
        for metric in ('average_precision', 'roc_auc'):
            if not math.isclose(at_half[metric], reference[metric], rel_tol=0, abs_tol=1e-8):
                raise base.TrainingError('Validation AP/AUC does not reproduce the plan.')
        operating = {}
        for cap, frozen in plan['operating_points'][model].items():
            threshold = frozen['threshold']
            if float.fromhex(frozen['threshold_hex']) != threshold:
                raise base.TrainingError('Frozen threshold encoding differs.')
            measured = g13.thresholds.point(y, values, threshold)
            if measured['confusion_matrix'] != frozen['validation_sources'][source]['confusion_matrix']:
                raise base.TrainingError('Validation confusion matrix at frozen threshold does not reproduce the plan.')
            operating[cap] = {'threshold': threshold, **measured}
        results[source] = {'at_0_5': at_half, 'frozen_operating_points': operating}
    return results


def checked_local_load(path, digest):
    # Only called for files just written by this process in its private staging directory.
    if base.sha(path) != digest: raise base.TrainingError('Artifact hash differs before reload.')
    return joblib.load(path)


def materialize(plan_run, comparison, dataset, external, baseline, primary, g16, g18, output):
    if output.exists(): raise base.TrainingError('Use a new output directory.')
    watched = [plan_run/'manifest.json', plan_run/'evaluation-plan.json', comparison/'manifest.json',
               comparison/'report.json', comparison/'protocol.json', primary,
               *[p/'manifest.json' for p in (dataset, external, baseline, g16, g18)],
               Path(__file__), Path(transforms.__file__)]
    before = {str(p): base.sha(p) for p in watched}
    plan = validate_plan(plan_run, comparison, dataset, external)
    for name, folder in [('dataset',dataset),('external',external),('baseline',baseline),('g16',g16),('g18',g18)]:
        if base.sha(folder/'manifest.json') != plan['input_manifests_sha256'][name]:
            raise base.TrainingError('Frozen training input changed.')
    if base.sha(primary) != plan['primary_source_sha256']:
        raise base.TrainingError('Primary source changed.')
    workers = plan['workers']
    if type(workers) is not int or not 1 <= workers <= 4:
        raise base.TrainingError('Invalid frozen worker count.')
    x, y, weights, evaluations, texts, text_evaluations, raw_evaluations, expected = load_training(dataset, external, baseline, primary, g16, g18)
    labels = {source: pair[1] for source, pair in evaluations.items()}
    if len(y) != plan['train_rows']: raise base.TrainingError('Frozen TRAIN row count differs.')
    print('Fitting frozen RF on TRAIN only; thresholds are not searched.', file=sys.stderr, flush=True)
    rf = base.estimators(workers)[g13.ex.dg.MODEL]; rf.set_params(class_weight=None)
    with threadpool_limits(limits=workers):
        rf.fit(x, y, sample_weight=weights)
        if list(rf.classes_) != [0,1]: raise base.TrainingError('Unexpected RF class order.')
        rf_scores = {source: rf.predict_proba(values)[:,1] for source,(values,_) in evaluations.items()}
    stored = expected['results'][g13.SCENARIO]
    if stored['feature_count'] != x.shape[1] or stored['max_features_per_split'] != rf.estimators_[0].max_features_:
        raise base.TrainingError('RF feature configuration changed.')
    for source in labels:
        g13.ex.dg.reproduce(base.metrics(labels[source], rf_scores[source]), stored['sources'][source]['metrics'])
    rf_pipeline = Pipeline([('features', StructuralURLTransformer()), ('classifier', rf)])
    validation = {'random_forest': check_validation(plan, 'random_forest', labels, rf_scores)}
    print('Fitting stable character pipeline on TRAIN only.', file=sys.stderr, flush=True)
    char_pipeline, char_scores, details = fit_character(texts, y, weights, text_evaluations, workers)
    for key, value in plan['representation_fingerprints'].items():
        if details[key] != value: raise base.TrainingError('Representation fingerprint differs from the plan.')
    validation['character_lr'] = check_validation(plan, 'character_lr', labels, char_scores)
    pipelines = {'character_lr': char_pipeline, 'random_forest': rf_pipeline}
    original_scores = {'character_lr': char_scores, 'random_forest': rf_scores}
    print('Validation gates passed. Writing private artifacts and checking reload.', file=sys.stderr, flush=True)
    with output_dir(output) as stage:
        hashes = {}
        for name, pipeline in pipelines.items():
            path = stage/FILENAMES[name]
            joblib.dump(pipeline, path, compress=3)
            hashes[name] = base.sha(path)
            restored = checked_local_load(path, hashes[name])
            with threadpool_limits(limits=workers):
                if list(restored.classes_) != [0,1]: raise base.TrainingError('Reloaded class order differs.')
                restored_scores = {source: restored.predict_proba(raw)[:,1] for source,(raw,_) in raw_evaluations.items()}
            for source in labels:
                if not np.allclose(restored_scores[source], original_scores[name][source], rtol=0, atol=1e-12):
                    raise base.TrainingError('Reloaded artifact predictions differ.')
            validation[name] = check_validation(plan, name, labels, restored_scores)
            if base.sha(path) != hashes[name]: raise base.TrainingError('Artifact changed during reload.')
        # Validate source snapshots again before publication, still without final-set access.
        if plan != validate_plan(plan_run, comparison, dataset, external):
            raise base.TrainingError('Plan changed during materialization.')
        base.validate_manifest(dataset)
        g13.collector.verify_g18(g18, dataset, external, baseline, g16, primary)
        g13.ex.dg.verify_run(g16, dataset, external, baseline)
        g13.ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
        if any(base.sha(Path(p)) != h for p,h in before.items()):
            raise base.TrainingError('Inputs changed during materialization.')
        plan_hash = before[str(plan_run/'evaluation-plan.json')]
        artifact_set_id = hashlib.sha256(json.dumps({'plan_sha256':plan_hash,'models':hashes},sort_keys=True,separators=(',',':')).encode()).hexdigest()
        report = {'stage':'G1.15','version':VERSION,'status':'VALIDATED_ARTIFACTS_SEALED_RESEARCH_ONLY',
            'plan_sha256':plan_hash,'artifact_set_id':artifact_set_id,'model_artifacts_sha256':hashes,
            'runtime':base.environment(),'workers':workers,'train_rows':len(y),
            'representation':details,'validation_after_reload':validation,
            'prediction_input':'Batch of original URL strings; both artifacts contain their own offline preprocessing.',
            'positive_class':1,'score_type':'MODEL_SCORE','calibration_version':None,
            'thresholds':{name:{cap:p['threshold'] for cap,p in points.items()} for name,points in plan['operating_points'].items()},
            'threshold_search_performed':False,'artifact_roundtrip_checked':True,
            'final_test_read':False,'external_holdout_read':False,'final_evaluation_started':False,
            'deployment_approved':False,'model_activated':False,
            'limitations':['Research artifacts only, not API releases.','Vocabulary terms are present inside the private TF-IDF artifact; do not publish model files.',
                           'Hashes identify artifacts but do not authenticate arbitrary pickle/joblib files. Load only your own trusted artifacts.',
                           'Validation gates do not establish final-test or real-world performance.']}
        base.write_json(stage/'report.json', report)
        shutil.copyfile(plan_run/'evaluation-plan.json', stage/'evaluation-plan.json')
        code = {**plan['training_code_sha256'],Path(__file__).name:base.sha(Path(__file__)),
                Path(transforms.__file__).name:base.sha(Path(transforms.__file__)),
                'url_analysis.py':base.sha(base.ROOT/'services/ai/url_analysis.py'),
                Path(freeze.__file__).name:base.sha(Path(freeze.__file__)),
                Path(base.__file__).name:base.sha(Path(base.__file__)),
                'url_features.py':base.sha(base.ROOT/'packages/python-core/src/phishing_core/url_features.py')}
        for module in (g13.ex.dg, g13.ex.dg.ms, g13.ex.dg.ms.ev):
            code[Path(module.__file__).name] = base.sha(Path(module.__file__))
        save_manifest(stage, {'version':VERSION,'artifact_set_id':artifact_set_id,'plan_sha256':plan_hash,
            'runtime':base.environment(),'code_sha256':code,'model_filenames':FILENAMES,
            'input_manifests_sha256':plan['input_manifests_sha256'],'primary_sha256':base.sha(primary)})
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('plan-run','comparison-run','dataset','external','baseline-run','primary-file','experiment-run','feature-run','output'):
        p.add_argument('--'+key,type=Path,required=True)
    a = p.parse_args()
    result = materialize(a.plan_run,a.comparison_run,a.dataset,a.external,a.baseline_run,a.primary_file,a.experiment_run,a.feature_run,a.output)
    print(json.dumps({'status':result['status'],'artifact_set_id':result['artifact_set_id'],
        'artifact_roundtrip_checked':True,'final_evaluation_started':False,'report_file':str(a.output/'report.json')},indent=2))


if __name__ == '__main__':
    try: main()
    except (OSError, ValueError, KeyError, TypeError, ConvergenceWarning) as error:
        message = str(error) if isinstance(error, base.TrainingError) else type(error).__name__+': check inputs/runtime.'
        print('ERROR: '+message,file=sys.stderr);raise SystemExit(1)
