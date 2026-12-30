"""Olist 5C: pre-set tree comparison, one retrospective validation month.

Save beside run_stage5b.py. Uses 5B data checks and training-only preprocessing.
No model files are created or replaced. The 10% review budget is illustrative.
"""
import os
for variable in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[variable] = '2'

from datetime import datetime
import sys

try:
    import run_stage5b as b
    import numpy as np
    import sklearn
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.preprocessing import OrdinalEncoder
    from sklearn.pipeline import make_pipeline
except ImportError as error:
    sys.exit(f'Check the Stage 4 and 5 scripts and the project environment. {error}')

a, require = b.a, b.require
REPORT = a.ROOT / 'reports' / 'stage5c_trees.txt'
GROUPS = {
    'Clock': b.TIME,
    'Geo': b.TIME + b.GEO,
    'GeoCart': b.TIME + b.GEO + b.CART,
    'All': b.TIME + b.GEO + b.CART + b.PRODUCT,
}
# Stage 5B checks only. These never determine the training settings.
EXPECTED = {
    'Clock': (.076492, .542663, .059254, .236118, 59),
    'Geo': (.104773, .641372, .058833, .230478, 78),
    'GeoCart': (.104457, .643727, .058885, .230116, 81),
    'All': (.101360, .640032, .059248, .231997, 88),
}
DRAWS, SEED = 1000, 42


def approval_days(xv, yv):
    # Stage 5B builds May rows in raw-file order. Check that order before
    # attaching days for the paired resampling. Dates never enter either model.
    _, may = b.may_and_customers({})
    require(len(may) == len(yv), 'May membership changed.')
    times = {}
    for r in b.raw('orders'):
        k = r['order_id'].strip()
        if k in may:
            require(k not in times, 'Duplicate May approval.')
            dt = datetime.fromisoformat(r['order_approved_at'].strip())
            require(a.MAY <= dt < a.JUN, 'Out-of-window approval.')
            times[k] = dt.day
    for i,(x,y) in enumerate(may.values()):
        require(y == yv[i] and tuple(xv[i,:len(b.TIME)]) == x, 'May sequence changed.')
    days = np.array([times[k] for k in may])
    require(len(np.unique(days)) >= 2, 'Too few May days to resample.')
    return days


def boosted(cols,x,y,xv):
    num = [b.NAMES.index(c) for c in cols if c not in b.CATEGORICAL]
    cat = [b.NAMES.index(c) for c in cols if c in b.CATEGORICAL]
    blocks = [('numeric','passthrough',num)]
    if cat:
        # Encode categories on training rows only. The classifier treats the
        # codes as unordered, and an unseen value follows a missing branch.
        blocks.append(('category',OrdinalEncoder(handle_unknown='use_encoded_value',
                                                  unknown_value=np.nan),cat))
    prep = ColumnTransformer(blocks, remainder='drop')
    tree = HistGradientBoostingClassifier(
        categorical_features=[False]*len(num)+[True]*len(cat),
        learning_rate=.06, max_iter=100, max_leaf_nodes=15, min_samples_leaf=80,
        l2_regularization=2.0, early_stopping=False, random_state=SEED)
    pipe = make_pipeline(prep,tree)
    pipe.fit(x,y)
    p = pipe.predict_proba(xv)[:,1]
    require(np.isfinite(p).all() and ((p>=0)&(p<=1)).all(), 'Invalid tree scores.')
    return p


def summarize(y, p, k):
    ap,auc,brier,loss = a.metrics(y,p)
    found = b.review(y,p,k)
    return (ap,auc,brier,loss,found,found/k,found/y.sum(),found/k/y.mean(),100*(p.mean()-y.mean()))


def sampled_metrics(y,p,day_index,weights):
    """Weighted, tie-aware AP and precision at approximately 10% for each draw."""
    # Sort once. A validation day selected twice gives each of its rows weight 2.
    order = np.argsort(-p,kind='stable')
    starts = np.r_[0, np.flatnonzero(np.diff(p[order]) != 0)+1]
    day, labels = day_index[order],y[order]
    out = np.empty((len(weights),2))
    for i,counts in enumerate(weights):
        w = counts[day]
        size = np.add.reduceat(w,starts)
        pos = np.add.reduceat(w*labels,starts)
        n, hits = size.cumsum(),pos.cumsum()
        k = max(1,round(.1*int(n[-1])))
        cut = np.searchsorted(n,k)
        # Keep a fraction of any group tied at the review boundary.
        selected = hits[cut] - (n[cut]-k)*pos[cut]/size[cut]
        ap = (pos*(hits / np.maximum(n,1))).sum()/hits[-1] if hits[-1] else np.nan
        out[i] = ap, selected/k
    return out


def uncertainty(y, days, predictions):
    unique, idx = np.unique(days,return_inverse=True)
    rng = np.random.default_rng(SEED)
    weights = rng.multinomial(len(unique), np.full(len(unique),1/len(unique)),size=DRAWS)
    sampled = {}
    for name,p in predictions.items():
        # The full sample must agree with the library AP and Stage 5B top-k calculation.
        initial = sampled_metrics(y,p,idx,np.ones((1,len(unique)),dtype=int))[0]
        expected = [a.metrics(y,p)[0], b.review(y,p,692)/692]
        require(np.allclose(initial,expected,atol=1e-10,rtol=0), 'Metric cross-check failed.')
        sampled[name] = sampled_metrics(y,p,idx,weights)
    pairs = [('LR All','LR Geo'),('LR All','LR GeoCart'),('LR All','LR Clock')]
    pairs += [('Tree '+name,'LR '+name) for name in GROUPS]
    pairs += [('Tree Geo','LR All'),('Tree GeoCart','LR All')]
    lines = ['',f'Paired day resampling | {len(unique)} active days | {DRAWS} draws | seed {SEED}',
        'First minus second, in percentage points. Brackets give 2.5th to 97.5th percentiles.',
        'Contrast                          AP change [range]         Precision@10% change [range]']
    for left,right in pairs:
        diff = 100*(sampled[left]-sampled[right])
        lo,hi = np.nanpercentile(diff,[2.5,97.5],axis=0)
        v = [summarize(y,predictions[m],692) for m in (left,right)]
        delta = [100*(v[0][j]-v[1][j]) for j in (0,5)]
        lines.append(f'{left+" - "+right:<28}'+''.join(
            f' {d:+6.2f} [{l:+6.2f}, {h:+6.2f}]   ' for d,l,h in zip(delta,lo,hi)))
    return lines


def run():
    print('Checking raw inputs and Stage 4B training features...',flush=True)
    x,y,xv,yv = b.matrices()
    days = approval_days(xv,yv)
    k = round(len(yv)*.1)
    require((len(y),y.sum(),len(yv),yv.sum(),k)==(63998,4891,6918,437,692),
            'Counts changed since Stage 5B.')
    lines = ['OLIST | 5C | Fixed logistic and gradient-boosted tree comparison',
        f'Python {sys.version.split()[0]}, numpy {np.__version__}, sklearn {sklearn.__version__}',
        '63,998 training orders through March. April follow-up. 4,891 late.',
        '6,918 May orders delivered before July. 437 late. 22 unresolved excluded.',
        'Geo = timing + geography. GeoCart adds cart. All adds catalog. Clock = timing only.',
        'LR uses the existing 5B pipeline. Tree handles missing values and unordered categories directly.',
        'Tree: 100 rounds, 15 leaves, min leaf 80, learning rate 0.06, L2=2. No tuning.',
        'Illustrative review of 692 highest scores. Ties contribute expected fractions.',
        'AP, AUC, precision, recall and lift: higher is better. Brier and log loss: lower is better.',
        'Gap is mean predicted risk minus observed late rate in percentage points. Ideal gap is zero.',
        '', 'Method             AP       AUC     Brier   Log loss    Found   Precision   Recall    Lift   Gap(pp)']
    predictions = {}
    for label,cols in GROUPS.items():
        print('Comparing',label,flush=True)
        lr = b.predict(cols,x,y,xv)
        require(np.allclose(summarize(yv,lr,k)[:5],EXPECTED[label],rtol=0,atol=2e-6),
                f'{label} logistic metrics differ from Stage 5B. Check inputs and package versions.')
        predictions['LR '+label]=lr
        predictions['Tree '+label]=boosted(cols,x,y,xv)
    for name,p in predictions.items():
        ap,auc,br,ll,hits,prec,rec,lift,gap = summarize(yv,p,k)
        lines.append(f'{name:<13} {ap:.6f}  {auc:.6f}  {br:.6f}  {ll:.6f}'
                     f' {hits:8.2f}   {prec:8.2%} {rec:8.2%} {lift:6.2f}x {gap:+8.3f}')
    print('Checking variation across May approval days...',flush=True)
    lines += uncertainty(yv,days,predictions)
    lines += ['', 'Interpretation: a range crossing zero means the advantage changes sign across resamples.',
        'These are exploratory stability checks on fixed predictions. One reused month, no refitting.',
        'Resampling whole days assumes exchangeable days. It misses longer trends and cross-day seller effects.',
        'No correction for multiple comparisons. This review capacity is a scenario, not a live daily policy.',
        'Eligibility depends on eventual delivery. Approval-time availability of extra inputs remains unverified.',
        'No June-August approvals evaluated. No model, threshold, or data file replaced.',
        'PASS | Original logistic results reproduced and metrics cross-checked. No model promoted.', '']
    return '\n'.join(lines)


if __name__=='__main__':
    try:
        result=run()
        a.save(REPORT,result)
        print(result)
        print('Saved',REPORT)
    except (ValueError, OSError, KeyError, TypeError, b.csv.Error, b.InvalidOperation, b.ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore earlier reports and share this error.')
