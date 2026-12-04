"""Offline raw-URL transforms embedded in locally generated research pipelines."""
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
import collect_url_validation_scores as collector
from common import base


def string_batch(values):
    if isinstance(values, (str, bytes)):
        raise ValueError('Expected a batch of URL strings.')
    result = list(values)
    if any(not isinstance(v, str) for v in result):
        raise ValueError('Expected URL strings.')
    return result


class NormalizeURLTransformer(TransformerMixin, BaseEstimator):
    def fit(self, X, y=None):
        return self

    def transform(self, X):
        return [base.inspect_url(raw)['url']['normalized_url'] for raw in string_batch(X)]


class StructuralURLTransformer(TransformerMixin, BaseEstimator):
    def fit(self, X, y=None):
        return self

    def transform(self, X):
        values = [collector.ex.features.extract_all(raw, base.inspect_url)['baseline_plus_path_query']
                  for raw in string_batch(X)]
        return np.asarray(values, dtype=np.float64).reshape((-1, 23))
