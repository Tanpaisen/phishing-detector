"""TRAIN-only G1.13 vocabulary audit; no classifier, score or final-set access."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import compare_url_char_ngrams as g13
from common import base, rows, checked_file, output_dir, save_manifest, run
VERSION = 'url-ngram-reproducibility-audit-v1'


def vocab_hash(vocabulary):
    payload = sorted((term, int(index)) for term, index in vocabulary.items())
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def text_hash(texts, ordered=True):
    values = [hashlib.sha256(t.encode('utf-8')).digest() for t in texts]
    if not ordered: values.sort()  # multiplicity preserved
    return hashlib.sha256(b''.join(values)).hexdigest()


class AuditVectorizer(g13.TfidfVectorizer):
    def _limit_features(self, X, vocabulary, high=None, low=None, limit=None):
        # Instrument the pinned sklearn implementation; do not change its selection.
        dfs = np.bincount(X.indices, minlength=X.shape[1])
        tfs = np.asarray(X.sum(axis=0)).ravel()
        terms = [''] * len(vocabulary)
        for term, index in vocabulary.items(): terms[index] = term
        eligible = [i for i in range(len(terms)) if (low is None or dfs[i] >= low)
                    and (high is None or dfs[i] <= high)]
        ranked = sorted(eligible, key=lambda i: (-int(tfs[i]), terms[i]))
        chosen = ranked if limit is None else ranked[:limit]
        stable = {terms[i]: n for n, i in enumerate(sorted(chosen, key=lambda i: terms[i]))}
        boundary = int(tfs[chosen[-1]]) if chosen and limit is not None and len(eligible) > limit else None
        tied = {terms[i] for i in eligible if boundary is not None and int(tfs[i]) == boundary}
        above = sum(int(tfs[i]) > boundary for i in eligible) if boundary is not None else 0
        self.audit_ = {'eligible_features': len(eligible), 'boundary_term_frequency': boundary,
                       'boundary_tie_candidates': len(tied),
                       'boundary_slots': len(chosen) - above if boundary is not None else None,
                       'stable_rule': 'raw TRAIN term frequency descending, Unicode code-point lexical ascending; output indices lexical ascending',
                       'stable_vocabulary_sha256': vocab_hash(stable),
                       'eligible_tf_df_sha256': hashlib.sha256(json.dumps(
                           [(terms[i], int(tfs[i]), int(dfs[i])) for i in sorted(eligible, key=lambda i: terms[i])],
                           ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()}
        result = super()._limit_features(X, vocabulary, high, low, limit)
        actual = set(vocabulary); target = set(stable)
        self.audit_.update({'default_vocabulary_sha256': vocab_hash(vocabulary),
                           'stable_replacements': len(target - actual),
                           'selection_changes_only_at_boundary': (actual ^ target) <= tied,
                           'default_boundary_selected': len(actual & tied)})
        return result


def inspect_texts(texts, params=None):
    vectorizer = AuditVectorizer(**(params or g13.VECTORIZER_PARAMS), dtype=np.float64)
    matrix = vectorizer.fit_transform(texts).tocsr()
    return {**vectorizer.audit_, 'ordered_train_text_sha256': text_hash(texts),
            'train_text_multiset_sha256': text_hash(texts, False),
            'default_idf_sha256': hashlib.sha256(np.asarray(vectorizer.idf_, dtype='>f8').tobytes()).hexdigest(),
            'training_matrix': g13.sparse_stats(matrix)}


def audit(dataset, external, g16, comparison, output):
    if output.exists(): raise base.TrainingError('Choose a new output directory.')
    manifest = base.load_json(comparison / 'manifest.json')
    if manifest['version'] != g13.VERSION: raise base.TrainingError('Expected G1.13 comparison.')
    for name in ('report.json', 'protocol.json'): checked_file(comparison, manifest, name)
    report = base.load_json(comparison / 'report.json')
    if report['runtime'] != base.environment(): raise base.TrainingError('Use the original G1.13 runtime.')
    if report['protocol'] != g13.validate_protocol(): raise base.TrainingError('Protocol content differs.')
    for module in (g13, g13.collector, g13.thresholds, g13.ex, g13.ex.features):
        p = Path(module.__file__)
        if base.sha(p) != manifest['code_sha256'][p.name]: raise base.TrainingError('Frozen code changed.')
    watched = [comparison / 'manifest.json']
    for key, folder in [('dataset', dataset), ('external', external), ('g16', g16)]:
        p = folder / 'manifest.json'
        if base.sha(p) != manifest['inputs'][key]: raise base.TrainingError('Input manifest differs.')
        watched.append(p)
    before = {p: base.sha(p) for p in watched}
    base.validate_manifest(dataset)  # hashes train/validation metadata; never opens final test
    em = base.load_json(external / 'manifest.json')
    gm = base.load_json(g16 / 'manifest.json')
    for name in ('development.jsonl', 'report.json'): checked_file(external, em, name)
    checked_file(g16, gm, 'external-assignments.jsonl')
    assignments = list(rows(g16 / 'external-assignments.jsonl'))
    er = base.load_json(external / 'report.json')
    _, ye, meta, records = g13.ex.load_external(external, er, em['source'])
    mask = g13.ex.dg.ms.partition(meta, ye)
    if assignments != g13.ex.dg.assignments(meta, mask): raise base.TrainingError('Assignments differ.')
    print('Verifying TRAIN text fingerprints; no validation vocabulary fit.', file=sys.stderr, flush=True)
    base_rows = list(rows(dataset / 'train.jsonl'))
    texts = g13.verified_texts(base_rows, [r['y'] for r in base_rows])
    texts += g13.verified_texts([r for r, keep in zip(records, mask) if keep], ye[mask])
    if len(texts) != report['train_rows']: raise base.TrainingError('TRAIN count differs.')
    del base_rows, records
    print('Auditing default selection and deterministic tie rule on TRAIN only.', file=sys.stderr, flush=True)
    details = inspect_texts(texts)
    previous = report['timing']['character_details']
    match = {'vocabulary': details['default_vocabulary_sha256'] == previous['vocabulary_sha256'],
             'idf': details['default_idf_sha256'] == previous['idf_sha256'],
             'training_matrix': details['training_matrix'] == previous['training_matrix']}
    # A mismatch is the audit finding, not a reason to hide the diagnostic report.
    for p, digest in before.items():
        if base.sha(p) != digest: raise base.TrainingError('Input changed during audit.')
    base.validate_manifest(dataset)
    for name in ('development.jsonl', 'report.json'): checked_file(external, em, name)
    checked_file(g16, gm, 'external-assignments.jsonl')
    result = {'version': VERSION, 'status': 'AUDIT_ONLY', 'runtime': base.environment(),
              'train_rows': len(texts), 'matches_previous_local_g13': match, 'details': details,
              'classifier_fit': False, 'threshold_tuning': False, 'model_export': False,
              'final_test_read': False, 'external_holdout_read': False,
              'limitations': ['Tie policy is diagnosed, not silently changed in G1.13.',
                             'Cross-machine cause requires matching TRAIN text and TF/DF fingerprints.',
                             'Stable vocabulary does not guarantee bit-identical floating-point IDF or classifier scores.',
                             'No raw URLs or vocabulary terms exported.']}
    with output_dir(output) as stage:
        base.write_json(stage / 'report.json', result)
        save_manifest(stage, {'version': VERSION, 'comparison_manifest_sha256': before[comparison / 'manifest.json'],
                             'script_sha256': base.sha(Path(__file__))})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('dataset', 'external', 'experiment-run', 'comparison-run', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    a = parser.parse_args()
    result = audit(a.dataset, a.external, a.experiment_run, a.comparison_run, a.output)
    print(json.dumps(result, indent=2))


if __name__ == '__main__': run(main)
