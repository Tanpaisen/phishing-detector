"""Paired domain-group bootstrap; no training, threshold search or URL export."""
import numpy as np
METRICS = ('precision', 'recall', 'f1', 'fpr')
MODELS = ('character_lr', 'random_forest')
CAPS = ('0.01', '0.05')


def rates(cm):
    tn, fp, fn, tp = np.moveaxis(np.asarray(cm, dtype=float), -1, 0)
    def ratio(a, b):
        return np.divide(a, b, out=np.full(np.shape(a), np.nan), where=b > 0)
    return np.stack((ratio(tp,tp+fp), ratio(tp,tp+fn), ratio(2*tp,2*tp+fp+fn), ratio(fp,fp+tn)), axis=-1)


def grouped_counts(y, groups, predictions):
    ordered = sorted(set(groups)); index = {g:i for i,g in enumerate(ordered)}
    gi = np.array([index[g] for g in groups], dtype=np.int64)
    y = np.asarray(y)
    if y.ndim != 1 or len(y) != len(groups) or not len(y) or set(y.tolist()) - {0,1}:
        raise ValueError('Invalid cohort.')
    tables = []
    for pred in predictions:
        pred = np.asarray(pred)
        if pred.shape != y.shape or pred.dtype.kind != 'b': raise ValueError('Boolean predictions required.')
        cell = y.astype(np.int64)*2 + pred.astype(np.int64)
        tables.append(np.bincount(gi*4+cell, minlength=len(ordered)*4).reshape(len(ordered),4))
    return np.concatenate(tables,axis=1)


def interval(values, minimum_valid=1900):
    valid = np.asarray(values)[np.isfinite(values)]
    if len(valid) < minimum_valid:
        return {'low':None,'high':None,'valid_replicates':len(valid),'status':'INSUFFICIENT_DEFINED_REPLICATES'}
    low,high = np.quantile(valid,[.025,.975],method='linear')
    return {'low':float(low),'high':float(high),'valid_replicates':len(valid),'status':'AVAILABLE'}


def paired_bootstrap(y, groups, scores, operating_points, rng, replicates=2000, minimum_valid=1900):
    variants = [(model,cap) for model in MODELS for cap in CAPS]
    predictions = [np.asarray(scores[model]) >= operating_points[model][cap]['threshold'] for model,cap in variants]
    tables = grouped_counts(y,groups,predictions)
    count = len(tables)
    samples = np.empty((replicates,len(variants),len(METRICS)))
    for repeat in range(replicates):
        drawn = rng.integers(0,count,size=count)
        multiplicities = np.bincount(drawn,minlength=count)
        aggregate = (multiplicities @ tables).reshape(len(variants),4)
        samples[repeat] = rates(aggregate)
    intervals = {model:{} for model in MODELS}
    for variant,(model,cap) in enumerate(variants):
        intervals[model][cap] = {metric:interval(samples[:,variant,k],minimum_valid) for k,metric in enumerate(METRICS)}
    differences = {}
    for cap in CAPS:
        candidate=variants.index(('character_lr',cap)); reference=variants.index(('random_forest',cap))
        differences[cap] = {metric:interval(samples[:,candidate,k]-samples[:,reference,k],minimum_valid)
                            for k,metric in enumerate(METRICS)}
    return {'method':'paired domain-group cluster percentile bootstrap','groups':count,'replicates':replicates,
            'confidence_level':0.95,'intervals':intervals,'candidate_minus_reference':differences}
