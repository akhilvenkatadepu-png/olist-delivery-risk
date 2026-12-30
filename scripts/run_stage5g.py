"""Olist Stage 5G. Evaluate the frozen Stage 5F plan once on the local raw CSVs.

Save in scripts/ beside run_stage5f.py and the prior scripts. No fitting or
threshold search. Only aggregate metrics are saved. A changed result cannot
silently replace the original report. No database or network calls.
"""
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

try:
    import run_stage5f as freeze
    import numpy as np
except ImportError as exc:
    sys.exit(f'Check the project venv and the Stage 4/5 scripts: {exc}')

a, b, f, require = freeze.a, freeze.b, freeze.f, freeze.require
REPORT = a.ROOT / 'reports' / 'stage5g_holdout.txt'
MODEL_SHA = '34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee'
MODELS = ('Geo', 'Timing', 'Prior')
CAPACITY = {'2018-07':602, '2018-08':650}


def load_frozen():
    """Stop before reading test data if the selected artifact or definitions changed."""
    path = freeze.MODEL
    require(f.digest(path)==MODEL_SHA, 'Frozen JSON differs from the uploaded Stage 5F model.')
    saved = json.loads(path.read_text(encoding='utf-8'))
    require(saved['format']=='olist-geo-v1' and saved['plan']==freeze.PLAN,
            'Stage 5F policy mismatch.')
    require(saved['training_rows']==77754 and saved['training_late']==5837
            and saved['training_prevalence']==5837/77754, 'Training counts differ.')
    for module in (f,a,b):
        p = Path(module.__file__)
        require(f.digest(p)==saved['source_checksums'][p.name], f'Unexpected version of {p.name}.')
    for name,cols,c in [('Geo',b.TIME+b.GEO,.01),('Timing',b.TIME,1.)]:
        spec = saved['models'][name]
        require(tuple(spec['columns'])==cols and spec['C']==c and min(spec['scales'])>0,
                'Input specification mismatch.')
    return saved


def test_rows(plan):
    """Retrospective eligibility matches Stage 5F. Mask unresolved outcomes before scoring."""
    start,end = [datetime.fromisoformat(plan[k]) for k in
                 ('test_approval_start','test_approval_end_exclusive')]
    months = plan['test_months']
    cutoffs = {m:datetime.fromisoformat(v['delivery_end_exclusive']) for m,v in months.items()}
    rows = {m:{} for m in months}
    customers, seen = {}, set()
    for row in b.raw('orders'):
        key = row['order_id'].strip()
        require(key and key not in seen,'Blank or duplicate raw order ID.')
        seen.add(key)
        value = row['order_approved_at'].strip()
        if not value:
            continue
        approved = datetime.fromisoformat(value)
        if not start <= approved < end:
            continue
        month = approved.strftime('%Y-%m')
        actual = row['order_delivered_customer_date'].strip()
        due = row['order_estimated_delivery_date'].strip()
        if row['order_status'].strip()!='delivered' or not actual or not due:
            continue
        delivered = datetime.fromisoformat(actual)
        promised = datetime.fromisoformat(due).date()
        if delivered<=approved or promised<approved.date():
            continue
        purchase = datetime.fromisoformat(row['order_purchase_timestamp'].strip())
        delay = (approved-purchase).total_seconds()/3600
        inputs = f.baseline(approved.hour,approved.isoweekday(),delay)
        label = int(delivered.date()>promised) if delivered<cutoffs[month] else -1
        rows[month][key] = inputs,label
        customers[key] = row['customer_id'].strip()
    for m, cohort in rows.items():
        require(len(cohort)==months[m]['eligible'],f'{m} cohort mismatch: {len(cohort)} eligible.')
    require(len(customers)==12516,'Holdout membership mismatch.')
    geo = freeze.geography(customers)
    for m,cohort in rows.items():
        keys = sorted(cohort)
        x = np.asarray([cohort[key][0]+geo[key] for key in keys],dtype=object)
        y = np.asarray([cohort[key][1] for key in keys],dtype=int)
        require(x.shape==(len(y),8) and set(y[y>=0])=={0,1}, 'Invalid evaluation matrix.')
        yield m,x,y


def allocation(probs,k):
    """Expected review weights if ties at the boundary are broken uniformly."""
    require(0<k<len(probs) and np.isfinite(probs).all() and ((probs>=0)&(probs<=1)).all(),
            'Invalid scores or review size.')
    limit = np.partition(probs,-k)[-k]
    w = (probs>limit).astype(float)
    tied = probs==limit
    w[tied] = (k-w.sum())/tied.sum()
    require(np.isclose(w.sum(),k) and ((w>=0)&(w<=1)).all(),'Invalid tie allocation.')
    return w


def measure(y,p,k):
    # Selection uses all eligible orders. A pending label never becomes a negative.
    w = allocation(p,k)
    known = y>=0
    actual,prob = y[known],p[known]
    hits = w@(y==1)
    pending = w@(~known)
    reviewed_known = w[known].sum()
    require(reviewed_known>0 and np.isclose(hits,b.review(y==1,p,k)),
            'Review count check failed.')
    ap,auc,brier,loss = a.metrics(actual,prob)
    return dict(w=w, hits=hits, pending=pending, lower=hits/k, upper=(hits+pending)/k,
                recall=hits/actual.sum(), lift=hits/reviewed_known/actual.mean(),
                ap=ap, auc=auc, brier=brier, loss=loss, mean=prob.mean(),
                gap=100*(prob.mean()-actual.mean()))


def paired(y,one,two,k):
    """Shared unresolved orders get the same unknown outcome under both models."""
    delta = (one['w']-two['w'])/k
    observed = delta@(y==1)
    missing = delta[y<0]
    return np.array([observed + np.minimum(missing,0).sum(),
                     observed + np.maximum(missing,0).sum()])


def evaluate(saved):
    plan = saved['plan']
    details, stats = [],[]
    bounds = {name:[] for name in MODELS[1:]}
    for month,x,y in test_rows(plan):
        k = round(plan['review_fraction']*len(y))
        require(k==CAPACITY[month], 'Review capacity mismatch.')
        mapping = saved['models']['Geo']['category_weights']
        unseen = {name:sum(v not in mapping[name] for v in x[:,i])
                  for i,name in enumerate(b.GEO,5)}
        scores = {name:freeze.predict(saved['models'][name],x) for name in ('Geo','Timing')}
        scores['Prior'] = np.full(len(y),saved['training_prevalence'])
        by_model = {name:measure(y,scores[name],k) for name in MODELS}
        stats.append(by_model)
        require(np.isclose(by_model['Prior']['lift'],1.0) and
                np.isclose(by_model['Prior']['lower'],np.mean(y==1)),
                'Constant-score tie handling failed.')
        n = int((y>=0).sum())
        late = int((y==1).sum())
        details.extend(['',f"{month} | deliveries before {plan['test_months'][month]['delivery_end_exclusive']}",
            f'Eligible {len(y):,} | observed {n:,} | pending {len(y)-n:,} | observed late {late:,} ({late/n:.3%}) | review {k}',
            'Unseen geography values (zero contribution): '+', '.join(f'{key}={v}' for key,v in unseen.items()),
            'Model     Late found   Pending    Lower    Upper   Recall   Lift'])
        for name,r in by_model.items():
            details.append(f"{name:<8} {r['hits']:10.2f} {r['pending']:9.2f} {r['lower']:8.2%} "
                           f"{r['upper']:8.2%} {r['recall']:8.2%} {r['lift']:6.2f}x")
        details += ['Model          AP       AUC      Brier    Log loss   Mean risk    Gap(pp)']
        for name,r in by_model.items():
            details.append(f"{name:<8} {r['ap']:9.6f} {r['auc']:9.6f} {r['brier']:10.6f} "
                           f"{r['loss']:10.6f} {r['mean']:10.3%} {r['gap']:+10.3f}")
        for other in bounds:
            bounds[other].append(paired(y,by_model['Geo'],by_model[other],k))
    require(len(stats)==2,'Both months required.')
    lines = ['OLIST | Stage 5G | Frozen July-August 2018 holdout',
             'Stage 5F SHA256 '+MODEL_SHA,
             'Geo = selected C=0.01 logistic model. Timing = C=1. Prior = constant training late rate.',
             'Primary: equal-month mean lower precision at 10%. Upper assumes all selected pending orders were late.',
             'Model       Primary     Upper     Known late found     Queue pending']
    for name in MODELS:
        lo,hi,found,pending = np.array([[m[name][key] for key in ('lower','upper','hits','pending')]
                                        for m in stats]).T
        lines.append(f'{name:<9} {lo.mean():9.3%} {hi.mean():9.3%} {found.sum():19.2f} {pending.sum():17.2f}')
    lines += ['', 'Paired difference in monthly mean precision. Bounds reflect unknown labels, not sampling uncertainty.']
    for other,intervals in bounds.items():
        low,high = np.mean(intervals,axis=0)*100
        lines.append(f'Geo minus {other}: [{low:+.3f}, {high:+.3f}] percentage points')
    lines += details+['','Notes',
        'Review ranks include unresolved outcomes. Ties get fractional credit. Prior is expected random selection.',
        'Recall = known late selected / known late total. Lift compares late rates on observed outcomes only.',
        'AP, ROC AUC, Brier, log loss and probability gaps use observed outcomes. Gap = mean predicted minus actual.',
        'Monthly offline review simulation only. No measured intervention effects. No absolute risk threshold.',
        'Retrospective eventually delivered cohort only. Historical seller and destination snapshots unverified.',
        'Unknown extraction date means recent deliveries can be underrepresented.',
        'PASS | Frozen artifacts and evaluation checks passed. No retraining or parameter changes.', '']
    return '\n'.join(lines)


def main():
    saved = load_frozen()
    print('Verified frozen model and policy. Evaluating July and August...',flush=True)
    report = evaluate(saved)
    require(f.digest(freeze.MODEL)==MODEL_SHA,'Model changed during evaluation.')
    if REPORT.exists():
        require(REPORT.read_text(encoding='utf-8')==report,
                'An existing test report differs. Original retained. Check data and environment.')
    else:
        a.save(REPORT,report)
    print(report)
    print('Saved',REPORT)


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,OSError,TypeError,csv.Error) as exc:
        sys.exit(f'FAIL | {exc} No new results verified. Share the error message.')
