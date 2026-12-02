"""G1.14: freeze a research evaluation plan; never read test/holdout contents."""
import argparse
import copy
import math
from pathlib import Path
import re
import compare_url_char_ngrams_stable as g13
from common import base, checked_file, output_dir, save_manifest, run
VERSION = 'url-final-evaluation-plan-v1'
SOURCES = ('phiusiil_validation', 'external_reused_validation')
MODELS = ('character_lr', 'random_forest')
CAPS = ('0.01', '0.05')


def sha_value(value):
    if not isinstance(value, str) or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise base.TrainingError('Invalid SHA-256 metadata.')
    return value


def operating_point(report, model, cap):
    matches = [p for p in report['results'][model]['threshold_study']['joint_cap_points']
               if p['empirical_fpr_cap'] == cap]
    if len(matches) != 1: raise base.TrainingError('Missing or duplicate operating point.')
    point = matches[0]
    threshold = point['threshold']
    if type(threshold) not in (float, int) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise base.TrainingError('Invalid threshold or reject-all sentinel.')
    if set(point['sources']) != set(SOURCES): raise base.TrainingError('Both sources required.')
    if set(point['allowed_false_positives']) != set(SOURCES): raise base.TrainingError('FPR budgets missing.')
    for source in SOURCES:
        m = point['sources'][source]; cm = m['confusion_matrix']; counts = report['splits'][source]['labels']
        if set(cm) != {'tn', 'fp', 'fn', 'tp'} or any(type(v) is not int or v < 0 for v in cm.values()):
            raise base.TrainingError('Invalid confusion matrix.')
        n0, n1 = counts['0'], counts['1']
        if type(n0) is not int or type(n1) is not int or min(n0, n1) <= 0:
            raise base.TrainingError('Both labels required.')
        if cm['tn']+cm['fp'] != n0 or cm['fn']+cm['tp'] != n1 or m['rows'] != n0+n1:
            raise base.TrainingError('Cohort accounting differs.')
        budget = g13.thresholds.allowed_fp(cap, n0)
        if point['allowed_false_positives'][source] != budget or cm['fp'] > budget:
            raise base.TrainingError('Per-source empirical FPR constraint violated.')
        for key, expected in [('fpr', cm['fp']/n0), ('recall', cm['tp']/n1)]:
            actual = m[key]
            if type(actual) not in (float,int) or not math.isfinite(actual) or not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-12):
                raise base.TrainingError('Inconsistent derived metric.')
    return {'threshold': threshold, 'threshold_hex': float(threshold).hex(),
            'validation_fpr_cap': cap, 'validation_sources': copy.deepcopy(point['sources'])}


def make_plan(report, manifest):
    if report['version'] != g13.VERSION or report['representation_version'] != g13.stable.VERSION:
        raise base.TrainingError('Stable G1.13 v2 required.')
    if report['protocol'] != g13.validate_protocol(): raise base.TrainingError('G1.13 protocol content differs.')
    if report['runtime'] != base.environment(): raise base.TrainingError('Use the original training environment.')
    if report['rf_reproduced_g18'] is not True or report['status'] != 'EXPLORATORY_MODEL_COMPARISON_ONLY':
        raise base.TrainingError('Unverified comparison.')
    for flag in ('test_file_opened', 'external_holdout_file_opened', 'model_activated', 'frozen_labels_changed'):
        if report[flag] is not False: raise base.TrainingError('Unexpected experiment state.')
    if report['score_type'] != 'MODEL_SCORE' or report['calibration_version'] is not None:
        raise base.TrainingError('Expected uncalibrated model scores.')
    n = report['train_rows']
    if type(n) is not int or n <= 0 or n != sum(report['splits'][k]['rows'] for k in ('phiusiil_train','external_train')):
        raise base.TrainingError('TRAIN accounting differs.')
    weights = report['train_weight_totals']
    if set(weights) != {'0:0','0:1','1:0','1:1'} or any(type(w) not in (int,float) or not math.isfinite(w) or not math.isclose(w,n/4,rel_tol=0,abs_tol=1e-8) for w in weights.values()):
        raise base.TrainingError('Source-class weights differ.')
    if report['random_forest_params'] != {**base.PARAMS[g13.ex.dg.MODEL], 'class_weight':None}:
        raise base.TrainingError('Reference RF parameters differ.')
    details = report['timing']['character_details']
    if details['converged_without_warning'] is not True: raise base.TrainingError('Convergence required.')
    if report['vectorizer_params'] != report['protocol']['vectorizer_params'] or report['classifier_params'] != g13.CLASSIFIER_PARAMS:
        raise base.TrainingError('Model parameters differ.')
    points = {model: {cap: operating_point(report, model, cap) for cap in CAPS} for model in MODELS}
    minimum = {model: min(m['recall'] for m in points[model]['0.01']['validation_sources'].values()) for model in MODELS}
    if minimum['character_lr'] < minimum['random_forest']:
        raise base.TrainingError('Candidate does not satisfy the recorded validation selection rationale.')
    return {'version': VERSION, 'status': 'PROTOCOL_FROZEN_ARTIFACT_PENDING',
        'purpose': 'RESEARCH_EVALUATION_ONLY', 'candidate': 'character_lr', 'reference_model': 'random_forest',
        'selection_basis': 'G1.13 v2 higher minimum-source validation recall at the primary joint-source 1% empirical FPR cap; exploratory selection after repeated validation use.',
        'validation_minimum_recall': minimum,
        'primary_operating_point': '0.01', 'secondary_operating_point': '0.05',
        'prediction_rule': 'MODEL_SCORE >= frozen threshold', 'operating_points': points,
        'representation_version': g13.stable.VERSION,
        'vectorizer_params': report['vectorizer_params'], 'classifier_params': report['classifier_params'],
        'random_forest_params': report['random_forest_params'], 'training_protocol': report['protocol'],
        'train_rows': report['train_rows'], 'train_weight_totals': report['train_weight_totals'],
        'runtime': report['runtime'], 'workers': report['workers'],
        'representation_fingerprints': {k: sha_value(details[k]) for k in
            ('vocabulary_sha256', 'idf_sha256', 'ordered_train_text_sha256')},
        'input_manifests_sha256': copy.deepcopy(manifest['inputs']),
        'primary_source_sha256': sha_value(manifest['primary_sha256']),
        'training_code_sha256': copy.deepcopy(manifest['code_sha256']),
        'materialization_before_final_read': {
            'fit_on': 'Frozen PhiUSIIL TRAIN + external TRAIN only; never add validation.',
            'retune_or_reselect_thresholds': False,
            'representation_gate': 'Exact vocabulary/IDF/ordered-TRAIN hashes.',
            'validation_gate': 'Exact confusion matrices at 0.5 and both frozen operating points; AP/AUC absolute tolerance 1e-8. Failure stops before any final-set read.',
            'reference_at_0_5': {model: report['results'][model]['at_0_5'] for model in MODELS},
            'artifact_seal': 'Persist both fitted pipelines, runtime and SHA-256 before reading final data; reuse those exact artifacts for evaluation.'},
        'evaluation': {
            'primary': 'Recall and FPR separately per final source at the frozen primary threshold; also report minimum-source recall.',
            'secondary': 'Same metrics at the frozen secondary threshold; paired comparison with RF at its own frozen thresholds.',
            'all_metrics': ['confusion_matrix','precision','recall','f1','fpr','average_precision','roc_auc','coverage'],
            'confidence_intervals': {'method': 'paired domain-group cluster percentile bootstrap within each source',
                'replicates': 2000, 'rng': 'numpy PCG64', 'seed': 20261202, 'level': 0.95,
                'source_order': ['phiusiil_test','external_holdout'], 'group_order': 'lexical group_id',
                'sampling': 'Draw G groups with replacement per source/replicate; include every row in each drawn group with multiplicity; share draws across both models and operating points.',
                'metrics': ['precision','recall','f1','fpr'], 'quantile_method': 'linear',
                'undefined': 'Exclude undefined replicates per metric; report valid replicate count; fewer than 1900 valid means interval unavailable.',
                'limitation': 'Intervals do not capture historical-label errors, source bias or adaptive selection bias.'},
            'no_post_test_selection': True,
            'failure_policy': 'Report all results including FPR above validation cap or low recall; do not retune, filter difficult cases or select a replacement using final results.',
            'integrity_policy': 'Verify hashes, IDs, group disjointness and accounting; invalid records stop evaluation, never silently drop rows.',
            'opening_record': 'Write FINAL_EVALUATION_STARTED with plan/artifact hashes before opening final files; a failed or repeated attempt must remain recorded.'},
        'model_artifact_sha256': None, 'final_evaluation_started': False,
        'deployment_approved': False, 'automatic_activation': False,
        'limitations': ['This freezes the plan, not a fitted model artifact or a production release.',
                       'Validation caps are not guarantees for final or real-world FPR.',
                       'No production pass/fail threshold is invented from these research results.']}


def freeze(comparison, dataset, external, output):
    if output.exists(): raise base.TrainingError('Use a new output directory.')
    watched = [comparison/'manifest.json', comparison/'report.json', comparison/'protocol.json',
               dataset/'manifest.json', dataset/'report.json', external/'manifest.json', external/'report.json']
    snapshot = {str(p): base.sha(p) for p in watched}
    manifest = base.load_json(comparison/'manifest.json')
    if manifest['version'] != g13.VERSION: raise base.TrainingError('Expected G1.13 v2 manifest.')
    for name in ('report.json','protocol.json'): checked_file(comparison, manifest, name)
    report = base.load_json(comparison/'report.json')
    if base.load_json(comparison/'protocol.json') != report['protocol']:
        raise base.TrainingError('Report/protocol mismatch.')
    modules = (g13, g13.stable, g13.collector, g13.thresholds, g13.ex, g13.ex.features)
    for module in modules:
        p = Path(module.__file__)
        if base.sha(p) != manifest['code_sha256'][p.name]: raise base.TrainingError('Training code changed.')
    if set(manifest['inputs']) != {'dataset','external','baseline','g16','g18'}:
        raise base.TrainingError('Incomplete input provenance.')
    for key, path in [('protocol_sha256',g13.PROTOCOL),('threshold_protocol_sha256',g13.thresholds.PROTOCOL)]:
        if manifest[key] != base.sha(path) or report[key] != manifest[key]:
            raise base.TrainingError('Frozen protocol fingerprint differs.')
    for value in manifest['inputs'].values(): sha_value(value)
    plan = make_plan(report, manifest)
    final_sets = {}
    for key, folder, final_file, split in [('dataset', dataset, 'test.jsonl','test'), ('external', external,'holdout.jsonl','holdout')]:
        if base.sha(folder/'manifest.json') != manifest['inputs'][key]: raise base.TrainingError('Dataset manifest differs.')
        dm = base.load_json(folder/'manifest.json'); checked_file(folder, dm, 'report.json')
        metadata = base.load_json(folder/'report.json')
        final_sets['phiusiil_test' if key == 'dataset' else 'external_holdout'] = {
            'filename': final_file, 'stored_sha256': sha_value(dm['files'][final_file]),
            'expected_counts': metadata['splits'][split], 'contents_read': False}
    plan['final_sets'] = final_sets
    plan['comparison_report_sha256'] = base.sha(comparison/'report.json')
    plan['comparison_manifest_sha256'] = base.sha(comparison/'manifest.json')
    with output_dir(output) as stage:
        base.write_json(stage/'evaluation-plan.json', plan)
        if any(base.sha(Path(p)) != h for p,h in snapshot.items()): raise base.TrainingError('Inputs changed during freeze.')
        save_manifest(stage, {'version': VERSION, 'inputs_sha256': snapshot,
                             'script_sha256': base.sha(Path(__file__))})
    return plan


def main():
    import json
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('comparison-run','dataset','external','output'): p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();r=freeze(a.comparison_run,a.dataset,a.external,a.output)
    print(json.dumps({'status':r['status'],'candidate':r['candidate'],
        'thresholds':{m:{c:v['threshold'] for c,v in points.items()} for m,points in r['operating_points'].items()},
        'model_artifact_pending':True,'final_evaluation_started':False,'plan_file':str(a.output/'evaluation-plan.json')},indent=2))

if __name__=='__main__':run(main)
