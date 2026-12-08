"""G1.13 v2: stable-vocabulary character TF-IDF + Logistic Regression against reproduced RF."""
import argparse
import csv
import json
from pathlib import Path
import sys
import time
import numpy as np
import hashlib
import warnings
import stable_url_vectorizer as stable
from stable_url_vectorizer import StableURLVectorizer as TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.exceptions import ConvergenceWarning
from threadpoolctl import threadpool_limits
import collect_url_validation_scores as collector
import analyze_url_thresholds as thresholds
from common import base, rows, output_dir, save_manifest
ex = collector.ex
VERSION = 'url-character-lr-comparison-v2'
PROTOCOL = base.ROOT / 'docs/stable-character-models/protocol.json'
SCENARIO = 'baseline_plus_path_query'
VECTORIZER_PARAMS = {'analyzer': 'char', 'ngram_range': (3, 5), 'min_df': 2,
                     'max_df': 1.0, 'max_features': 50000, 'lowercase': False,
                     'strip_accents': None, 'norm': 'l2', 'use_idf': True,
                     'smooth_idf': True, 'sublinear_tf': True, 'binary': False}
CLASSIFIER_PARAMS = {'solver': 'liblinear', 'C': 1.0, 'max_iter': 1000, 'tol': 0.0001,
                     'class_weight': None, 'random_state': 42, 'fit_intercept': True,
                     'intercept_scaling': 1., 'dual': False, 'l1_ratio': 0.0}
TEXT_RULE = 'frozen inspector normalized_url; ASCII IDNA hostname and scheme normalization; no global lowercasing, decoding or fragment removal; sklearn char analyzer whitespace handling'


def validate_protocol():
    p = base.load_json(PROTOCOL)
    expected_vectorizer = {**VECTORIZER_PARAMS, 'ngram_range': [3, 5]}
    if (p['version'] != VERSION or p['reference_scenario'] != SCENARIO
        or p['vectorizer_params'] != expected_vectorizer or p['classifier_params'] != CLASSIFIER_PARAMS
        or p['text_rule'] != TEXT_RULE or p['vocabulary_fit_role'] != 'TRAIN_ONLY'
        or p['primary_empirical_fpr_cap'] != '0.01' or p['secondary_empirical_fpr_cap'] != '0.05'
        or p['hyperparameter_search'] is not False
        or p['representation_version'] != stable.VERSION
        or p['vocabulary_selection_rule'] != stable.SELECTION_RULE):
        raise base.TrainingError('G1.13 protocol differs from implementation.')
    thresholds.validate_protocol()
    return p


def verified_texts(records, expected_y):
    texts = []
    for r, y in zip(records, expected_y):
        value = base.inspect_url(r['input_url'])['url']['normalized_url']
        if (not isinstance(value, str) or not value or type(r['y']) is not int or r['y'] != int(y)
            or ('normalized_url' in r and r['normalized_url'] != value)
            or ex.dg.ms.ev.prep.digest_text(value) != r['sample_id']):
            raise base.TrainingError('Text/label alignment or normalized URL fingerprint mismatch.')
        texts.append(value)
    if len(records) != len(expected_y): raise base.TrainingError('Text row count mismatch.')
    return texts


def sparse_stats(matrix):
    return {'rows': matrix.shape[0], 'columns': matrix.shape[1], 'nnz': matrix.nnz,
            'csr_storage_bytes': matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes,
            'zero_feature_rows': int(np.sum(np.diff(matrix.indptr) == 0))}


def fit_char_lr(texts, y, weights, evaluations, workers):
    if (len(texts) != len(y) or len(y) != len(weights) or set(y.tolist()) != {0, 1}
        or not np.isfinite(weights).all() or np.any(weights <= 0)):
        raise base.TrainingError('Invalid training texts, labels or weights.')
    vectorizer = TfidfVectorizer(**VECTORIZER_PARAMS, dtype=np.float64)
    started = time.perf_counter()
    x = vectorizer.fit_transform(texts).tocsr()  # Vocabulary, document frequencies and IDF: TRAIN only.
    vector_seconds = time.perf_counter() - started
    classifier = LogisticRegression(**CLASSIFIER_PARAMS)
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
            thresholds.validate_arrays(labels, values)
            scores[name] = values; matrices[name] = sparse_stats(features)
    # Fingerprints only: vocabulary terms can contain private URL substrings.
    vocabulary_bytes = json.dumps(sorted((term, int(index)) for term, index in vectorizer.vocabulary_.items()), ensure_ascii=False,
                                  separators=(',', ':')).encode('utf-8')
    return scores, {'tfidf_train_seconds': vector_seconds, 'classifier_fit_seconds': fit_seconds,
                   'transform_and_batch_predict_seconds': times, 'iterations': classifier.n_iter_.tolist(),
                   'converged_without_warning': True, 'vocabulary_size': len(vectorizer.vocabulary_),
                   'vocabulary_sha256': hashlib.sha256(vocabulary_bytes).hexdigest(),
                   'idf_sha256': hashlib.sha256(np.asarray(vectorizer.idf_, dtype='>f8').tobytes()).hexdigest(),
                   'training_matrix': sparse_stats(x), 'evaluation_matrices': matrices,
                   'vocabulary_exported': False, 'selection': vectorizer.selection_metadata_,
                   'ordered_train_text_sha256': stable.ordered_text_hash(texts)}


def compare_at_cap(labels, rf_scores, char_scores, rf_points, char_points, cap):
    def at(points): return next(p for p in points['joint_cap_points'] if p['empirical_fpr_cap'] == cap)
    r = at(rf_points); n = at(char_points)
    sources = {}
    for source, y in labels.items():
        b = rf_scores[source] >= r['threshold']; a = char_scores[source] >= n['threshold']
        sources[source] = {
            'recall_delta': n['sources'][source]['recall'] - r['sources'][source]['recall'],
            'fpr_delta': n['sources'][source]['fpr'] - r['sources'][source]['fpr'],
            'corrected_fp': int(np.sum((y == 0) & b & ~a)),
            'introduced_fp': int(np.sum((y == 0) & ~b & a)),
            'corrected_fn': int(np.sum((y == 1) & ~b & a)),
            'introduced_fn': int(np.sum((y == 1) & b & ~a)),
        }
    return {'cap': cap, 'rf_threshold': r['threshold'], 'character_lr_threshold': n['threshold'],
            'sources': sources,
            'minimum_source_recall_delta': min(m['recall'] for m in n['sources'].values()) - min(m['recall'] for m in r['sources'].values()),
            'independent_test_evidence': False}


def experiment(dataset, external, baseline, primary, g16, g18, output, workers=2):
    if output.exists() or not 1 <= workers <= 4:
        raise base.TrainingError('Use a new output directory and workers 1-4.')
    protocol = validate_protocol()
    expected = collector.verify_g18(g18, dataset, external, baseline, g16, primary)
    original = ex.dg.verify_run(g16, dataset, external, baseline)
    watched = [p / 'manifest.json' for p in [dataset, external, baseline, g16, g18]] + [PROTOCOL, thresholds.PROTOCOL]
    before = {str(p): base.sha(p) for p in watched}
    base.validate_manifest(dataset)
    em, _, er, _, _ = ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
    if em['base_dataset_manifest_sha256'] != base.sha(dataset / 'manifest.json'):
        raise base.TrainingError('Base dataset differs.')
    dr = base.load_json(dataset / 'report.json')
    xt, yt, ti, tg = ex.load_base(dataset, 'train', dr['splits']['train'])
    xv, yv, vi, vg = ex.load_base(dataset, 'validation', dr['splits']['validation'])
    ex.dg.ms.assert_disjoint(ti, tg, vi, vg)
    xe, ye, meta, records = ex.load_external(external, er, em['source'])
    with primary.open(encoding='utf-8-sig', newline='') as f:
        ex.dg.ms.verify_primary_rows(records, list(csv.DictReader(f)))
    ex.dg.ms.assert_disjoint(ti | vi, tg | vg, {r['sample_id'] for r in meta}, {r['group_id'] for r in meta})
    mask = ex.dg.ms.partition(meta, ye)
    if list(rows(g16 / 'external-assignments.jsonl')) != ex.dg.assignments(meta, mask):
        raise base.TrainingError('Frozen external assignments differ.')
    x = np.concatenate((xt[SCENARIO], xe[SCENARIO][mask]))
    y = np.concatenate((yt, ye[mask]))
    source = np.concatenate((np.zeros(len(yt), dtype=int), np.ones(int(mask.sum()), dtype=int)))
    weights = ex.dg.ms.weights_for(y, source)
    evaluations = {'phiusiil_validation': (xv[SCENARIO], yv),
                   'external_reused_validation': (xe[SCENARIO][~mask], ye[~mask])}
    labels = {name: pair[1] for name, pair in evaluations.items()}
    # Frozen loaders validated normalized fingerprints and row order before text extraction.
    train_texts = verified_texts(list(rows(dataset / 'train.jsonl')), yt)
    val_texts = verified_texts(list(rows(dataset / 'validation.jsonl')), yv)
    external_texts = verified_texts(records, ye)
    train_texts += [text for text, keep in zip(external_texts, mask) if keep]
    text_evaluations = {'phiusiil_validation': (val_texts, yv),
                        'external_reused_validation': ([text for text, keep in zip(external_texts, mask) if not keep], ye[~mask])}
    del xt, xv, xe, records
    print('Reproducing frozen G1.8 path/query Random Forest', file=sys.stderr, flush=True)
    started = time.perf_counter()
    rf_scores, mtry = ex.fit_scenario(x, y, weights, evaluations, workers)
    rf_seconds = time.perf_counter() - started
    stored = expected['results'][SCENARIO]
    if stored['feature_count'] != x.shape[1] or stored['max_features_per_split'] != mtry:
        raise base.TrainingError('RF configuration mismatch.')
    for name in evaluations:
        ex.dg.reproduce(base.metrics(labels[name], rf_scores[name]), stored['sources'][name]['metrics'])
    print('Fitting fixed character TF-IDF and Logistic Regression on TRAIN only', file=sys.stderr, flush=True)
    started = time.perf_counter()
    char_scores, char_details = fit_char_lr(train_texts, y, weights, text_evaluations, workers)
    char_total_seconds = time.perf_counter() - started
    scores = {'random_forest': rf_scores, 'character_lr': char_scores}
    results = {}
    for model, predictions in scores.items():
        results[model] = {
            'at_0_5': {name: base.metrics(labels[name], predictions[name]) for name in evaluations},
            'threshold_study': thresholds.joint_points({name: (labels[name], predictions[name]) for name in evaluations}),
            'slices_at_0_5': {name: {key: ex.dg.ms.ev.slice_metrics(labels[name], predictions[name], selection)
                for key, selection in ex.dg.masks_for(features[:, :18]).items()}
                for name, (features, _) in evaluations.items()},
        }
    comparison = {cap: compare_at_cap(labels, rf_scores, char_scores,
                    results['random_forest']['threshold_study'], results['character_lr']['threshold_study'], cap)
                  for cap in ('0.01', '0.05')}
    if any(base.sha(Path(p)) != h for p, h in before.items()):
        raise base.TrainingError('Input snapshot changed during run.')
    validate_protocol(); base.validate_manifest(dataset)
    collector.verify_g18(g18, dataset, external, baseline, g16, primary)
    ex.dg.verify_run(g16, dataset, external, baseline)
    ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
    report = {'stage': 'G1.13-v2', 'version': VERSION, 'status': 'EXPLORATORY_MODEL_COMPARISON_ONLY',
              'protocol': protocol, 'protocol_sha256': base.sha(PROTOCOL),
              'threshold_protocol_sha256': base.sha(thresholds.PROTOCOL),
              'runtime': base.environment(),
              'representation_version': stable.VERSION, 'vocabulary_selection_rule': stable.SELECTION_RULE,
              'workers': workers, 'reference_feature_schema': ex.features.schema(SCENARIO), 'character_text_rule': TEXT_RULE,
              'splits': original['splits'], 'train_rows': len(y),
              'train_weight_totals': {f'{s}:{label}': float(weights[(source == s) & (y == label)].sum())
                                      for s in (0, 1) for label in (0, 1)},
              'random_forest_params': {**base.PARAMS[ex.dg.MODEL], 'class_weight': None},
              'vectorizer_params': protocol['vectorizer_params'], 'classifier_params': CLASSIFIER_PARAMS,
              'rf_reproduced_g18': True, 'results': results, 'comparison': comparison,
              'timing': {'random_forest_fit_and_batch_predict_seconds': rf_seconds,
                         'character_tfidf_fit_classifier_fit_and_batch_predict_seconds': char_total_seconds,
                         'character_details': char_details, 'api_latency_measured': False},
              'score_type': 'MODEL_SCORE', 'calibration_version': None,
              'test_file_opened': False, 'external_holdout_file_opened': False,
              'frozen_labels_changed': False, 'model_exported': False, 'model_activated': False,
              'automatic_winner_selected': False, 'deployment_threshold': None,
              'limitations': ['Feature choice and hypotheses were informed by previously observed validation.',
                 'Thresholds are selected and measured on the same validation; empirical caps are not population guarantees.',
                 'Historical labels, one seed, no confidence interval or causal algorithm-superiority claim.',
                 'This is one fixed configuration per model, not an exhaustive comparison or deployment acceptance.',
                 'Character representation and classifier both differ from RF; this is not an isolated feature-effect test.',
                 'Stable vocabulary selection does not guarantee bit-identical floating-point IDF or scores across runtimes.',
                 'No external API inference, Big Data training claim or calibrated confidence.']}
    code_paths = [Path(__file__), Path(stable.__file__), Path(collector.__file__), Path(thresholds.__file__),
                  Path(ex.__file__), Path(ex.features.__file__)]
    with output_dir(output) as stage:
        base.write_json(stage / 'report.json', report)
        base.write_json(stage / 'protocol.json', protocol)
        save_manifest(stage, {'version': VERSION, 'inputs': {k: base.sha(p / 'manifest.json')
            for k, p in [('dataset', dataset), ('external', external), ('baseline', baseline), ('g16', g16), ('g18', g18)]},
            'primary_sha256': base.sha(primary), 'protocol_sha256': base.sha(PROTOCOL),
            'threshold_protocol_sha256': base.sha(thresholds.PROTOCOL),
            'code_sha256': {p.name: base.sha(p) for p in code_paths}})
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ['dataset', 'external', 'baseline-run', 'primary-file', 'experiment-run', 'feature-run', 'output']:
        p.add_argument('--' + key, type=Path, required=True)
    p.add_argument('--primary-origin', choices=['mendeley-v3'], required=True)
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()
    try:
        r = experiment(a.dataset, a.external, a.baseline_run, a.primary_file, a.experiment_run, a.feature_run, a.output, a.workers)
        print(json.dumps({'status': r['status'], 'rf_reproduced_g18': True,
                          'report_file': str(a.output / 'report.json'), 'comparison': r['comparison']}, indent=2))
    except (OSError, ValueError, KeyError, TypeError, ConvergenceWarning) as e:
        print('ERROR: ' + (str(e) if isinstance(e, base.TrainingError) else type(e).__name__ + ': check inputs/runtime.'), file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__': raise SystemExit(main())
