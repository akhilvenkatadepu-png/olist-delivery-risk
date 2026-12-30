"""Olist 5E. Save beside run_stage5d.py, with the earlier scripts intact.
Development only. No May or later approvals. No model or row-level outputs.
Keep monthly review capacity at 10%. Evaluate calibration separately from ranking.
"""
import sys
import warnings
try:
    import run_stage5d as d
    import numpy as np
    from sklearn.metrics import log_loss, brier_score_loss
except ImportError as exc:
    sys.exit(f'Check the Stage 4 and 5 scripts and virtual environment. {exc}')

a, b, require = d.a, d.b, d.require
REPORT = a.ROOT/'reports'/'stage5e_calibration.txt'
# Stage 5D reconciliation checks. No fitting depends on the expected results.
EXPECTED = {'Geo': (628,244), 'GeoCart': (596,266), 'All': (599,275)}
EXPECTED_MONTHS = [(22165,4408,155),(26319,6864,599),(30750,5605,381),
                   (37648,6819,259),(43528,6239,603),(50412,6899,1187)]


def logistic(x,y,c):
    model = b.LogisticRegression(solver='lbfgs', C=c, max_iter=2000, tol=1e-7)
    with warnings.catch_warnings():
        warnings.simplefilter('error',b.ConvergenceWarning)
        model.fit(x,y)
    return model


def weights(p):
    """Top-decile inclusion probabilities with uniform tie breaking."""
    k = round(len(p)*.1)
    cut = np.partition(p,-k)[-k]
    w = (p>cut).astype(float)
    tied = p==cut
    w[tied] = (k-w.sum())/tied.sum()
    require(np.isclose(w.sum(),k), 'Queue size mismatch.')
    return w


def build_folds():
    X,y,approved,delivered = d.history()
    folds = []
    for month,n,expected in zip(d.MONTHS,d.SIZES,EXPECTED_MONTHS,strict=True):
        fit,score,known = d.masks(approved,delivered,month)
        labels = y[score]
        require(score.sum()==n and (fit.sum(),known.sum(),labels[known].sum())==expected,
                f'Unexpected cohort in {month}.')
        require(np.all(labels[known]>=0) and np.all(y[fit]>=0) and not (fit & score).any(),
                'Unavailable training or validation label.')
        print('Reconstructing',month,flush=True)
        fold = dict(month=month,labels=labels,known=known,delivery=delivered[score],queues={})
        for name in EXPECTED:
            xt,xv = d.design(d.GROUPS[name],X[fit],X[score])
            model = logistic(xt,y[fit],.01)
            p = model.predict_proba(xv)[:,1]
            require(np.isfinite(p).all(), 'Invalid score.')
            fold['queues'][name] = weights(p)
            if name=='Geo':
                fold['p'] = p
                fold['logit'] = model.decision_function(xv)
        folds.append(fold)
    return folds


def check_queues(folds):
    lines = ['Queue follow-up | same orders, same scores, same 10% capacity',
             'Original = each monthly outcome cutoff. Updated = deliveries before May 1, 2018.',
             'Each row shows known late and pending in the queue, then mean monthly precision bounds.',
             'Model        Original        Updated      Original bounds       Updated bounds']
    for name,expected in EXPECTED.items():
        rows = []
        for fold in folds:
            w = fold['queues'][name]
            y,known = fold['labels'],fold['known']
            rows.append([w.sum(), w@((y==1)&known), w@(~known), w@(y==1), w@(y<0)])
        k,old,miss,new,left = np.asarray(rows).T
        require(np.allclose([old.sum(),miss.sum()],expected,rtol=0,atol=.01),
                f'{name} differs from your Stage 5D queue totals. Check the original inputs.')
        require(np.all(new>=old-1e-7) and np.all(new+left<=old+miss+1e-7),
                'Follow-up counts are inconsistent.')
        lines.append(f'{name:<9} {old.sum():6.1f}/{miss.sum():5.1f}   {new.sum():6.1f}/{left.sum():5.1f}  '
                     f'{np.mean(old/k):7.2%}..{np.mean((old+miss)/k):7.2%}    '
                     f'{np.mean(new/k):7.2%}..{np.mean((new+left)/k):7.2%}')
    lines += ['','Paired difference in mean precision, Geo minus comparator, after follow-up.',
              'Shared pending orders cancel. Bounds cover possible outcomes, not sampling variation.']
    for name in ('GeoCart','All'):
        bounds = []
        for fold in folds:
            geo = fold['queues']['Geo']
            diff = (geo-fold['queues'][name])/geo.sum()
            y = fold['labels']
            observed = diff[y==1].sum()
            pending = diff[y<0]
            bounds.append((observed+np.minimum(pending,0).sum(),
                           observed+np.maximum(pending,0).sum()))
        lo,hi = 100*np.mean(bounds,axis=0)
        lines.append(f'Geo minus {name}: [{lo:+.3f}, {hi:+.3f}] percentage points')
    return lines


def earlier_examples(folds,start):
    """Fit only on prior out-of-fold predictions with one full follow-up month.
    Use as-of labels, never eventual labels unavailable at the forecast date.
    """
    eligible = [f for f in folds if np.datetime64(f['month'],'M') < start-1]
    require(len(eligible)>=2, 'Insufficient prior months for recalibration.')
    z,y = [],[]
    for fold in eligible:
        known = fold['delivery']<start
        z.append(fold['logit'][known])
        y.append(fold['labels'][known])
    y = np.concatenate(y)
    require(set(y)=={0,1}, 'Calibration labels invalid.')
    return np.concatenate(z)[:,None],y


def assess(folds):
    lines = ['', 'Forward calibration check | Geo, C=0.01 | 3 development months',
        'Sigmoid uses earlier out-of-fold scores with one intervening month and available labels.',
        'Reported rates and losses use observed outcomes only. Lower Brier and log loss are better.',
        'Month     Cal N  Eval N  Actual    Raw    Sigmoid    Brier raw / sigmoid    Log loss raw / sigmoid']
    results, rejected = [], []
    for i in (3,4,5):
        fold=folds[i]
        start=np.datetime64(fold['month'],'M')
        z,y=earlier_examples(folds[:i],start)
        cal=logistic(z,y,1.0)
        calibrated=cal.predict_proba(fold['logit'][:,None])[:,1]
        if cal.coef_[0,0] <= 0 or not np.allclose(weights(calibrated),fold['queues']['Geo']):
            rejected.append(fold['month'])
        known=fold['known']
        target=fold['labels'][known]
        raw,adjusted=fold['p'][known],calibrated[known]
        br0,br1 = [brier_score_loss(target,v) for v in (raw,adjusted)]
        ll0,ll1 = [log_loss(target,v) for v in (raw,adjusted)]
        results.append([br0,br1,ll0,ll1])
        lines.append(f"{fold['month']} {len(y):7d} {len(target):7d} {target.mean():7.2%} {raw.mean():7.2%} "
                     f"{adjusted.mean():7.2%}    {br0:.6f} / {br1:.6f}      {ll0:.6f} / {ll1:.6f}")
    r=np.array(results)
    br0,br1,ll0,ll1=r.mean(axis=0)
    wins=int(((r[:,1]<r[:,0])&(r[:,3]<r[:,2])).sum())
    use=not rejected and br1<br0 and ll1<ll0 and wins>=2
    lines += [f'Equal-month mean Brier: raw {br0:.6f}, sigmoid {br1:.6f}',
              f'Equal-month mean log loss: raw {ll0:.6f}, sigmoid {ll1:.6f}',
              f'Both losses improved in {wins}/3 months.',
              'Rule: preserve ranking and queues, reduce both mean losses and improve both in at least 2 months.',
              'Provisional probability choice for Geo: '+('sigmoid' if use else 'raw logistic'),
              ('Rejected sigmoid: slope or queue check failed for '+', '.join(rejected) if rejected else
               'Positive slope verified. All three 10% queues were unchanged.'),
              'A fixed probability threshold needs an intervention cost and benefit. None was fitted.']
    return lines


def run():
    folds=build_folds()
    lines=['OLIST | Stage 5E | Historical follow-up and probability calibration',
           f'Python {sys.version.split()[0]}, sklearn {d.sklearn.__version__}, numpy {np.__version__}',
           'Six original ranking folds. All three configurations use C=0.01.'] 
    lines += check_queues(folds) + assess(folds)
    lines += ['', 'Development diagnostics only. Model selection used these months, so estimates may be optimistic.',
              'Changing late rates, unresolved outcomes and eventual-delivery selection limit interpretation.',
              'Extra features still require approval-time verification. No May or later approvals evaluated.',
              'PASS | Queue counts reconciled. No saved model changed. No final test performed.', '']
    return '\n'.join(lines)


if __name__=='__main__':
    try:
        report=run()
        a.save(REPORT,report)
        print(report)
        print('Saved', REPORT)
    except (ValueError,TypeError,KeyError,OSError,d.csv.Error,b.InvalidOperation,b.ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore earlier reports and share this error.')
