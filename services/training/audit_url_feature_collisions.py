"""G1.12: exact feature collisions; aggregate audit only, no fitting or label edits."""
import argparse
import csv
from collections import Counter
import json
from pathlib import Path
import sys
import numpy as np
import collect_url_validation_scores as collector
from common import base, rows, output_dir, save_manifest
ex = collector.ex
VERSION = 'url-feature-collision-audit-v1'
PROTOCOL = base.ROOT / 'docs/feature-collision-audit/protocol.json'
REPRESENTATIONS = ('baseline', 'baseline_plus_path_query')
COHORTS = ('phiusiil_train', 'external_train', 'phiusiil_validation', 'external_reused_validation')
KEY_RULE = 'finite nonnegative float64; signed zero canonicalized; big-endian bytes; no rounding or hash grouping'


def vector_key(row):
    a = np.asarray(row, dtype=np.float64)
    if a.ndim != 1 or not len(a) or not np.isfinite(a).all() or np.any(a < 0):
        raise base.TrainingError('Invalid feature vector.')
    a = a.copy(); a[a == 0] = 0.0
    return a.astype('>f8').tobytes()


def counts(x, y):
    x = np.asarray(x); y = np.asarray(y)
    if (x.ndim != 2 or not x.shape[1] or y.ndim != 1 or len(x) != len(y)
        or y.dtype.kind not in 'iu' or not set(y.tolist()) <= {0, 1}):
        raise base.TrainingError('Invalid feature/label arrays.')
    result = {}
    for row, label in zip(x, y):
        key = vector_key(row)
        value = result.setdefault(key, [0, 0]); value[int(label)] += 1
    return result


def merge(*tables):
    result = {}
    for table in tables:
        for key, value in table.items():
            target = result.setdefault(key, [0, 0])
            target[0] += value[0]; target[1] += value[1]
    return result


def summarize(table):
    n = sum(sum(c) for c in table.values())
    mixed = [c for c in table.values() if c[0] and c[1]]
    unavoidable = sum(min(c) for c in mixed)
    return {'rows': n, 'labels': {str(i): sum(c[i] for c in table.values()) for i in (0, 1)},
            'distinct_feature_vectors': len(table),
            'repeated_vectors': sum(sum(c) > 1 for c in table.values()),
            'rows_in_repeated_vectors': sum(sum(c) for c in table.values() if sum(c) > 1),
            'mixed_label_vectors': len(mixed), 'rows_in_mixed_label_vectors': sum(map(sum, mixed)),
            'mixed_label_rows_by_label': {str(i): sum(c[i] for c in mixed) for i in (0, 1)},
            'empirical_min_errors_one_binary_label_per_vector': unavoidable,
            'empirical_min_error_rate_one_binary_label_per_vector': unavoidable / n if n else None}


def overlap(validation, train):
    # Every validation row belongs to exactly one category. No majority vote or label changes.
    categories = {k: [0, 0] for k in ('unseen_vector', 'train_mixed_labels', 'train_same_label_only', 'train_opposite_label_only')}
    for key, vc in validation.items():
        tc = train.get(key)
        for label in (0, 1):
            category = ('unseen_vector' if tc is None else 'train_mixed_labels' if tc[0] and tc[1]
                        else 'train_same_label_only' if tc[label] else 'train_opposite_label_only')
            categories[category][label] += vc[label]
    total = sum(sum(c) for c in validation.values())
    return {'validation_rows': total, 'shared_distinct_vectors': len(validation.keys() & train.keys()),
            'matched_validation_rows': total - sum(categories['unseen_vector']),
            'categories': {k: {'rows': sum(c), 'labels': {'0': c[0], '1': c[1]}} for k, c in categories.items()}}


def source_overlap(left, right):
    shared = left.keys() & right.keys()
    opposite = {k for k in shared if (left[k][0] and right[k][1]) or (left[k][1] and right[k][0])}
    return {'shared_distinct_vectors': len(shared), 'shared_vectors_with_opposite_labels': len(opposite),
            'left_rows_in_shared_vectors': sum(sum(left[k]) for k in shared),
            'right_rows_in_shared_vectors': sum(sum(right[k]) for k in shared),
            'left_rows_in_opposite_label_shared_vectors': sum(sum(left[k]) for k in opposite),
            'right_rows_in_opposite_label_shared_vectors': sum(sum(right[k]) for k in opposite)}


def audit_representation(cohorts):
    if set(cohorts) != set(COHORTS): raise base.TrainingError('Four frozen cohorts required.')
    if len({x.shape[1] for x, _ in cohorts.values()}) != 1: raise base.TrainingError('Feature widths differ.')
    tables = {name: counts(x, y) for name, (x, y) in cohorts.items()}
    pooled_train = merge(tables['phiusiil_train'], tables['external_train'])
    pooled_val = merge(tables['phiusiil_validation'], tables['external_reused_validation'])
    return {'cohorts': {k: summarize(v) for k, v in tables.items()},
            'pooled_train': summarize(pooled_train), 'pooled_validation': summarize(pooled_val),
            'validation_to_train': {name: {train: overlap(tables[name], table) for train, table in
                    [('phiusiil_train', tables['phiusiil_train']), ('external_train', tables['external_train']), ('pooled_train', pooled_train)]}
                for name in ('phiusiil_validation', 'external_reused_validation')},
            'cross_source_train': source_overlap(tables['phiusiil_train'], tables['external_train']),
            'cross_source_validation': source_overlap(tables['phiusiil_validation'], tables['external_reused_validation'])}


def validate_protocol():
    p = base.load_json(PROTOCOL)
    if (p['version'] != VERSION or p['representations'] != list(REPRESENTATIONS)
        or p['cohorts'] != list(COHORTS) or p['equality_rule'] != KEY_RULE
        or p['fit_models'] is not False or p['change_labels'] is not False):
        raise base.TrainingError('Audit protocol differs from implementation.')
    return p


def audit(dataset, external, baseline, primary, g16, g18, output):
    if output.exists(): raise base.TrainingError('Output exists; choose a new directory.')
    protocol = validate_protocol()
    collector.verify_g18(g18, dataset, external, baseline, g16, primary)
    original = ex.dg.verify_run(g16, dataset, external, baseline)
    watched = [p/'manifest.json' for p in (dataset, external, baseline, g16, g18)] + [PROTOCOL]
    snapshot = {str(p): base.sha(p) for p in watched}
    base.validate_manifest(dataset)
    em, _, er, _, _ = ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
    if em['base_dataset_manifest_sha256'] != base.sha(dataset/'manifest.json'):
        raise base.TrainingError('Base dataset differs.')
    dr = base.load_json(dataset/'report.json')
    xt, yt, ti, tg = ex.load_base(dataset, 'train', dr['splits']['train'])
    xv, yv, vi, vg = ex.load_base(dataset, 'validation', dr['splits']['validation'])
    ex.dg.ms.assert_disjoint(ti, tg, vi, vg)
    xe, ye, meta, records = ex.load_external(external, er, em['source'])
    with primary.open(encoding='utf-8-sig', newline='') as f:
        ex.dg.ms.verify_primary_rows(records, list(csv.DictReader(f)))
    ex.dg.ms.assert_disjoint(ti | vi, tg | vg, {r['sample_id'] for r in meta}, {r['group_id'] for r in meta})
    mask = ex.dg.ms.partition(meta, ye)
    if list(rows(g16/'external-assignments.jsonl')) != ex.dg.assignments(meta, mask):
        raise base.TrainingError('Frozen external assignments differ.')
    results = {}
    for name in REPRESENTATIONS:
        print('Auditing exact feature vectors: ' + name, file=sys.stderr, flush=True)
        results[name] = audit_representation({'phiusiil_train': (xt[name], yt), 'external_train': (xe[name][mask], ye[mask]),
                         'phiusiil_validation': (xv[name], yv), 'external_reused_validation': (xe[name][~mask], ye[~mask])})
        for cohort in COHORTS:
            if results[name]['cohorts'][cohort]['rows'] != original['splits'][cohort]['rows']:
                raise base.TrainingError('Cohort row accounting mismatch.')
    # Adding columns cannot merge exact vectors or increase empirical minimum errors.
    for cohort in list(COHORTS) + ['pooled_train', 'pooled_validation']:
        def entry(name):
            r = results[name]; return r['cohorts'][cohort] if cohort in COHORTS else r[cohort]
        a, b = (entry(name) for name in REPRESENTATIONS)
        if (b['distinct_feature_vectors'] < a['distinct_feature_vectors'] or
            b['empirical_min_errors_one_binary_label_per_vector'] > a['empirical_min_errors_one_binary_label_per_vector']):
            raise base.TrainingError('Feature refinement invariant failed.')
    if any(base.sha(Path(p)) != h for p, h in snapshot.items()): raise base.TrainingError('Inputs changed during audit.')
    validate_protocol(); base.validate_manifest(dataset)
    collector.verify_g18(g18, dataset, external, baseline, g16, primary)
    ex.dg.verify_run(g16, dataset, external, baseline)
    ex.dg.ms.ev.validate_inputs(external, baseline, primary, 'mendeley-v3')
    report = {'stage': 'G1.12', 'version': VERSION, 'status': 'FEATURE_REPRESENTATION_AUDIT_ONLY',
              'protocol': protocol, 'protocol_sha256': base.sha(PROTOCOL), 'runtime': base.environment(),
              'splits': original['splits'], 'feature_schemas': {k: ex.features.schema(k) for k in REPRESENTATIONS},
              'results': results, 'domain_and_sample_disjointness_checked': True,
              'test_file_opened': False, 'external_holdout_file_opened': False,
              'model_fit_performed': False, 'labels_changed': False, 'raw_urls_exported': False,
              'limitations': ['Exact equality only; near vectors, model binning and model capacity are not audited.',
                  'A mixed-label vector is not proof of incorrect labeling. Different URLs can have the same structural features.',
                  'Minimum errors are descriptive on this observed cohort for a deterministic binary rule using ONLY these features.',
                  'This is not an estimate of Bayes error, future performance, or a recall ceiling at a chosen FPR.',
                  'Feature overlap is not URL/domain overlap and does not by itself prove data leakage.',
                  'Unweighted row counts; historical labels and previously observed validation; no label correction or model selection.']}
    with output_dir(output) as stage:
        base.write_json(stage/'report.json', report); base.write_json(stage/'protocol.json', protocol)
        save_manifest(stage, {'version': VERSION, 'inputs': {k: base.sha(p/'manifest.json') for k, p in
            [('dataset', dataset), ('external', external), ('baseline', baseline), ('g16', g16), ('g18', g18)]},
            'primary_sha256': base.sha(primary), 'protocol_sha256': base.sha(PROTOCOL),
            'code_sha256': {p.name: base.sha(p) for p in [Path(__file__), Path(collector.__file__), Path(ex.__file__), Path(ex.features.__file__)]}})
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ['dataset', 'external', 'baseline-run', 'primary-file', 'experiment-run', 'feature-run', 'output']:
        p.add_argument('--'+key, type=Path, required=True)
    p.add_argument('--primary-origin', choices=['mendeley-v3'], required=True)
    a = p.parse_args()
    try:
        r = audit(a.dataset, a.external, a.baseline_run, a.primary_file, a.experiment_run, a.feature_run, a.output)
        print(json.dumps({'status': r['status'], 'report_file': str(a.output/'report.json'),
                         'path_query_cohorts': r['results']['baseline_plus_path_query']['cohorts']}, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as e:
        print('ERROR: '+(str(e) if isinstance(e, base.TrainingError) else type(e).__name__+': check inputs/runtime.'), file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__': raise SystemExit(main())
