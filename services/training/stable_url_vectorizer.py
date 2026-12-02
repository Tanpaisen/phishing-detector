"""Versioned TRAIN-only vocabulary selection for pinned sklearn 1.8.0."""
import hashlib
import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer

VERSION = 'url-char-tfidf-stable-v2'
SELECTION_RULE = 'raw TRAIN term frequency descending; ties Unicode code-point lexical ascending; output indices lexical ascending'


def ordered_text_hash(texts):
    digest = hashlib.sha256()
    for text in texts: digest.update(hashlib.sha256(text.encode('utf-8')).digest())
    return digest.hexdigest()


class StableURLVectorizer(TfidfVectorizer):
    def _limit_features(self, X, vocabulary, high=None, low=None, limit=None):
        # This is an internal sklearn hook, deliberately version-pinned and tested.
        if sklearn.__version__ != '1.8.0':
            raise ValueError('Stable vocabulary requires scikit-learn 1.8.0.')
        X = X.tocsr()
        X.sum_duplicates()
        dfs = np.bincount(X.indices, minlength=X.shape[1])
        tfs = np.asarray(X.sum(axis=0)).ravel()
        if not np.isfinite(tfs).all() or np.any(tfs < 0) or np.any(tfs != np.floor(tfs)):
            raise ValueError('Expected finite nonnegative integer term counts.')
        terms = [''] * len(vocabulary)
        for term, index in vocabulary.items(): terms[index] = term
        eligible = [i for i in range(len(terms)) if (low is None or dfs[i] >= low)
                    and (high is None or dfs[i] <= high)]
        ranked = sorted(eligible, key=lambda i: (-int(tfs[i]), terms[i]))
        chosen = ranked if limit is None else ranked[:limit]
        if not chosen:
            raise ValueError('After pruning, no terms remain.')
        boundary = int(tfs[chosen[-1]]) if limit is not None and len(eligible) > limit else None
        self.selection_metadata_ = {'version': VERSION, 'rule': SELECTION_RULE,
            'eligible_features': len(eligible), 'selected_features': len(chosen),
            'boundary_term_frequency': boundary,
            'boundary_tie_candidates': sum(int(tfs[i]) == boundary for i in eligible) if boundary is not None else 0,
            'boundary_slots': len(chosen) - sum(int(tfs[i]) > boundary for i in eligible) if boundary is not None else None}
        kept = sorted(chosen, key=lambda i: terms[i])
        selected = {terms[i]: n for n, i in enumerate(kept)}
        vocabulary.clear()
        vocabulary.update(selected)
        return X[:, kept]
