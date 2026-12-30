"""Olist 5D. Expanding-window logistic regression on historical approvals only.
Save beside run_stage5b.py. Local CSVs in, aggregate report out. No final fit.
"""
import os
for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[key] = '2'

import csv
from datetime import datetime
import math
import sys
import warnings

try:
    import run_stage5b as b
    import numpy as np
    import sklearn
    from sklearn.metrics import average_precision_score, brier_score_loss
except ImportError as e:
    sys.exit(f'Check the earlier scripts and active project environment. {e}')

a, f, require = b.a, b.f, b.require
REPORT = a.ROOT/'reports'/'stage5d_temporal_cv.txt'
# The timing-only benchmark stays fixed. Smaller C means stronger regularization.
GROUPS = {'Timing':b.TIME, 'Geo':b.TIME+b.GEO, 'GeoCart':b.TIME+b.GEO+b.CART,
          'All':b.TIME+b.GEO+b.CART+b.PRODUCT}
GRID = (0.01, 0.1, 1.0, 10.0)
MONTHS = ('2017-10','2017-11','2017-12','2018-01','2018-02','2018-03')
SIZES = (4441,7149,5675,6991,6534,7083)


def history():
    """Verify Stage 4B and recover eligibility before filtering on observed labels."""
    train, meta = a.read_train()
    source = a.DATA/'candidates_only.csv'
    require(f.digest(source) == meta['sha256'][source.name] and
            tuple(meta['disabled_candidates']) == f.CANDIDATES, 'Candidate manifest mismatch.')
    extras = {}
    with source.open(encoding='utf-8-sig', newline='') as inp:
        table = csv.reader(inp,strict=True)
        require(next(table,[]) == ['order_id',*f.CANDIDATES], 'Candidate schema changed.')
        for key,*vals in table:
            require(key in train and key not in extras, 'Candidate key mismatch.')
            extras[key] = b.normalized(vals)
    require(extras.keys() == train.keys(),'Incomplete training features.')
    pending, records = {}, {}
    for r in b.raw('orders'):
        stamp = r['order_approved_at'].strip()
        if not stamp:
            continue
        approval = datetime.fromisoformat(stamp)
        # Skip April 2018 onwards before consulting status or delivery.
        if not a.START <= approval < a.APR:
            continue
        done, due = r['order_delivered_customer_date'].strip(), r['order_estimated_delivery_date'].strip()
        if r['order_status'].strip()!='delivered' or not done or not due:
            continue
        delivered = datetime.fromisoformat(done)
        promise = datetime.fromisoformat(due).date()
        if delivered <= approval or promise < approval.date():
            continue
        key = r['order_id'].strip()
        require(key and key not in records, 'Bad historical order key.')
        delay = (approval - datetime.fromisoformat(r['order_purchase_timestamp'])).total_seconds()/3600
        base = f.baseline(approval.hour,approval.isoweekday(),delay)
        if delivered < a.MAY:
            label = int(delivered.date() > promise)
            require(key in train, 'Missing observed order in Stage 4B.')
            stamp4, inputs4, target4 = train[key]
            require(stamp4==approval and target4==label and
                    all(math.isclose(v,w,abs_tol=1e-11,rel_tol=1e-10)
                        for v,w in zip(base,inputs4,strict=True)), 'Raw data differ from Stage 4B.')
        else:
            # No May-or-later delivery labels. Use -1 strictly as a masked sentinel.
            require(key not in train, 'Unresolved order has a Stage 4B training label.')
            label = -1
            pending[key] = r['customer_id'].strip()
        records[key] = (approval, delivered, label, base)
    require(len(records)==64220 and len(pending)==222 and train.keys()<=records.keys(),
            'Expected 63,998 labelled and 222 unresolved orders as of May 1.')
    # This restores candidates for scoring only, without exposing their future labels.
    for key, values in b.rebuild(pending):
        extras[key] = b.normalized(values)
    require(extras.keys()==records.keys(), 'Incomplete retrospective scoring pool.')
    X = np.array([v[3]+extras[k] for k,v in records.items()],dtype=object)
    approval = np.array([v[0] for v in records.values()],dtype='datetime64[us]')
    delivery = np.array([v[1] for v in records.values()],dtype='datetime64[us]')
    y = np.array([v[2] for v in records.values()])
    require(GROUPS['All']==b.NAMES and X.shape==(64220,22), 'Unexpected feature layout.')
    return X, y, approval, delivery


def masks(approved, delivered, month):
    start = np.datetime64(month,'M')
    # Example: for March, train on approvals before Feb 1 delivered before Mar 1.
    # Rank March approvals and observe outcomes up to (excluding) May 1.
    fit = (approved < start-1) & (delivered < start)
    score = (approved >= start) & (approved < start+1)
    observed = delivered[score] < start+2
    return fit, score, observed


def design(cols, train_x, score_x):
    numeric = [b.NAMES.index(c) for c in cols if c not in b.CATEGORICAL]
    cats = [b.NAMES.index(c) for c in cols if c in b.CATEGORICAL]
    steps = [('num',b.make_pipeline(b.SimpleImputer(strategy='median'),b.StandardScaler()),numeric)]
    if cats:
        steps.append(('cat',b.OneHotEncoder(handle_unknown='ignore'),cats))
    transform = b.ColumnTransformer(steps,remainder='drop',sparse_threshold=1.0)
    return transform.fit_transform(train_x), transform.transform(score_x)


def measure(labels,probs):
    """Rank every eligible order. Resolve boundary ties in expectation."""
    require(np.isfinite(probs).all() and ((0<=probs)&(probs<=1)).all(), 'Invalid scores.')
    known = labels>=0
    require(set(labels[known])=={0,1}, 'Need two observed classes.')
    k = round(0.10*len(labels))
    hits = b.review(labels==1,probs,k)
    unresolved = b.review(~known,probs,k)
    require(0<=hits<=hits+unresolved<=k+1e-8, 'Invalid queue bounds.')
    return (hits/k,(hits+unresolved)/k,
            average_precision_score(labels[known],probs[known]),
            brier_score_loss(labels[known],probs[known]),hits,unresolved)


def evaluate(X,y,approved,delivered):
    results, audit = {}, []
    for month,expected in zip(MONTHS,SIZES,strict=True):
        fit,score,observed = masks(approved,delivered,month)
        require(score.sum()==expected and not np.any(fit & score) and set(y[fit])=={0,1},
                f'{month} fold size, time or training label error.')
        labels = np.where(observed,y[score],-1)
        require((labels[observed]>=0).all(), 'Observed outcome absent.')
        k = round(.1*expected)
        print(f'{month} | fitting on {fit.sum():,}, scoring {expected:,}',flush=True)
        audit.append(f'{month} {fit.sum():8d} {expected:8d} {observed.sum():9d} '
                     f'{(~observed).sum():8d} {(labels==1).sum():6d} {k:6d}')
        xfit,xscore,yfit = X[fit],X[score],y[fit]
        for name,cols in GROUPS.items():
            tx,vx = design(cols,xfit,xscore)
            for c in ((1.0,) if name=='Timing' else GRID):
                model = b.LogisticRegression(C=c,solver='lbfgs',class_weight=None,max_iter=2000,tol=1e-7)
                with warnings.catch_warnings():
                    warnings.simplefilter('error',b.ConvergenceWarning)
                    model.fit(tx,yfit)
                probs = model.predict_proba(vx)[:,1]
                results.setdefault((name,c),[]).append(measure(labels,probs))
    return audit,{k:np.array(v) for k,v in results.items()}


def render(audit,results):
    avgs = {key:values.mean(axis=0) for key,values in results.items()}
    # Give each validation month equal weight. Exact ties favour fewer features
    # and then stronger regularization. No May score enters this ranking.
    ranked = sorted(avgs,key=lambda k:(-avgs[k][0],len(GROUPS[k[0]]),k[1]))
    winner = ranked[0]
    def title(key):
        return f'{key[0]} C={key[1]:g}'
    lines = ['OLIST | Stage 5D | Expanding-window validation, logistic regression',
        f'Python {sys.version.split()[0]}, sklearn {sklearn.__version__}, numpy {np.__version__}',
        'Approvals through March 2018 only. No new May validation or final test evaluation.',
        'Training excludes the preceding approval month. Labels must be observed before each fold starts.',
        'Validation outcomes are observed until the end of the following month.',
        'Monthly review capacity = nearest 10% of all eligible approvals, including unresolved orders.',
        'The pool still conditions on eventual delivery. Real-time availability of extra fields is unverified.',
        '', 'Month        Fit    Score  Observed  Pending   Late      K',*audit,
        '', 'Timing = clock and delay. Geo adds geography. GeoCart adds cart. All also adds catalog.',
        'Selection: highest mean lower bound on precision at 10%. Equal month weights.',
        'Lower bound = known late in queue / K. Upper adds all pending in queue. These are not confidence intervals.',
        'AP and Brier use observed outcomes only. Found and pending are sums over queues, with fractional ties.',
        'Model               Lower     Upper       AP     Brier      Found   Pending']
    for key in ranked:
        lo,hi,ap,br = avgs[key][:4]
        hits,pend = results[key][:,4:].sum(axis=0)
        lines.append(f'{title(key):<17} {lo:8.3%} {hi:8.3%} {ap:8.5f} {br:9.6f} {hits:10.2f} {pend:9.2f}')
    lines.extend(['',f'Provisional leader under this rule: {title(winner)}',
        'Each group at its best grid setting, monthly lower-bound precision'])
    best = [next(k for k in ranked if k[0]==group) for group in GROUPS]
    lines.append('Month   '+''.join(f'{title(k):>17}' for k in best))
    for i,month in enumerate(MONTHS):
        lines.append(month+' '+''.join(f'{results[k][i,0]:17.2%}' for k in best))
    lines += ['','Leader compared with other groups at their best grid settings:']
    for key in best:
        if key == winner:
            continue
        delta = results[winner][:,0]-results[key][:,0]
        lines.append(f'vs {title(key)}: mean {100*delta.mean():+.3f} pp, higher in {(delta>1e-12).sum()}/6 months.')
    lines += ['','Sensitivity: leader after dropping one validation month from the mean (no refitting).']
    for i,m in enumerate(MONTHS):
        choice = min(results,key=lambda k:(-np.delete(results[k][:,0],i).mean(),len(GROUPS[k[0]]),k[1]))
        lines.append(f'Without {m}: {title(choice)}')
    lines += ['','Development results only. Earlier May comparisons informed the shortlist.',
        'No production features confirmed, no calibration, no final model fit and no deployment.',
        'PASS | Six folds and 78 fits completed. Existing model and holdout preserved.','']
    return '\n'.join(lines)


if __name__=='__main__':
    try:
        print('Checking Stage 4B and historical approvals...',flush=True)
        report = render(*evaluate(*history()))
        a.save(REPORT,report)
        print(report)
        print('Saved',REPORT)
    except (ValueError, TypeError, KeyError, OSError, csv.Error, b.InvalidOperation, b.ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore earlier reports and share this error.')
