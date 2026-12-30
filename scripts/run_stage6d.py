"""Olist 6D | June 2018 historical replay of two fixed research specifications.

Save in scripts/ next to run_stage6c.py. Run from the existing Python venv.
Writes a single aggregate report. No model artifact or previous report changed.
"""
import csv
import sys
from datetime import datetime
try:
    import run_stage6c as c
    import numpy as np
except ImportError as exc:
    sys.exit(f'Check the previous project scripts and Python environment. {exc}')

a,b,f,require = c.a,c.b,c.f,c.require
REPORT = a.ROOT/'reports'/'stage6d_june_replay.txt'
AUG = datetime(2018,8,1)
K = 609
# 1,653 unresolved May-June approvals at July 1 (Stage 3A) less 22 from May (5A).
EXPECTED = (70844, 68277, 4947, 6094, 1631)


def cohorts():
    """Mirror the 5D calendar logic with a June 1 prediction origin."""
    rows, customers = {}, {}
    old_n = old_late = 0
    for r in b.raw('orders'):
        s = r['order_approved_at'].strip()
        if not s:
            continue
        approved = datetime.fromisoformat(s)
        train = a.START <= approved < a.MAY
        # May approvals are embargoed. Ignore July and August approvals
        # before reading status, promise, or delivery information.
        if not (train or a.JUN <= approved < a.JUL):
            continue
        due = r['order_estimated_delivery_date'].strip()
        done = r['order_delivered_customer_date'].strip()
        if r['order_status'].strip()!='delivered' or not due or not done:
            continue
        promised = datetime.fromisoformat(due).date()
        delivery = datetime.fromisoformat(done)
        if delivery<=approved or promised<approved.date():
            continue
        key = r['order_id'].strip()
        require(key and key not in rows,'Blank or repeated order ID.')
        bought = datetime.fromisoformat(r['order_purchase_timestamp'].strip())
        clock = f.baseline(approved.hour,approved.isoweekday(),(approved-bought).total_seconds()/3600)
        days = (promised-approved.date()).days
        limit = a.JUN if train else AUG
        label = int(delivery.date()>promised) if delivery<limit else -1
        if train and delivery<a.MAY:
            old_n += 1
            old_late += label
        customers[key] = r['customer_id'].strip()
        rows[key] = (clock,days,label,train,delivery>=a.JUL)
    history = np.array([r[3] for r in rows.values()],dtype=bool)
    target = np.array([r[2] for r in rows.values()],dtype=int)
    eval_mask = ~history
    fit = history & (target>=0)
    july_pending = sum(not train and pending for _,_,_,train,pending in rows.values())
    observed = (int(history.sum()),old_n,old_late,int(eval_mask.sum()),july_pending)
    require(observed==EXPECTED, f'Cohorts changed. Expected {EXPECTED}, found {observed}.')
    require(not (fit & eval_mask).any() and set(target[fit])=={0,1},'Training split invalid.')
    require(round(.10*eval_mask.sum())==K, 'Capacity mismatch.')
    geo=c.freeze.geography(customers)
    X=np.array([r[0]+geo[key] for key,r in rows.items()],dtype=object)
    days=np.array([r[1] for r in rows.values()],dtype=int)
    require(X.shape==(len(rows),8) and days.min()>=0,'Unexpected features.')
    return X,days,fit,eval_mask,target


def run():
    print('Checking earlier totals and June approval dates...',flush=True)
    x,days,fit,test,y=cohorts()
    target=y[test]
    known=target>=0
    late=target==1
    require(set(target[known])=={0,1},'June requires two observed classes.')
    scores={'Prior':np.full(len(target),y[fit].mean())}
    for name,with_days in [('Geo',False),('Geo+days',True)]:
        print('Fitting fixed',name,flush=True)
        scores[name]=c.score(x,days,fit,test,y[fit],True,with_days,.01)
    w={name:c.allocation(p)*K for name,p in scores.items()}
    lines=['OLIST | 6D | June 2018 retrospective development replay',
           'Fixed logistic C=0.01 with and without log(1 + calendar days remaining).',
           'Fit approvals through April, delivered before June 1. No May approvals.',
           'Score June approvals. Observe deliveries strictly before August 1.',
           'No July or August approvals used. No recalibration or model files written.',
           f'Fit: {fit.sum():,} of 70,844 eligible | late: {y[fit].sum():,} | rate: {y[fit].mean():.3%}',
           f'June: {len(target):,} eligible | observed: {known.sum():,} | pending: {(~known).sum():,} | late: {late.sum():,}',
           f'Review capacity: {K} | observed prevalence: {target[known].mean():.3%}',
           '', 'Review outcomes with pending-case precision bounds and fractional ties.',
           'Model       Known late  Pending    Lower    Upper    Recall      AP     Brier   Mean risk']
    for name,p in scores.items():
        lo,hi,ap,br,hits,u=c.d.measure(target,p)
        require(np.isclose(w[name]@late,hits) and np.isclose(w[name]@(~known),u),'Queue audit failed.')
        lines.append(f'{name:<11}{hits:10.2f} {u:8.2f} {lo:8.2%} {hi:8.2%} {hits/late.sum():9.2%} '
                     f'{ap:8.5f} {br:9.6f} {p[known].mean():10.2%}')
    require(np.isclose(w['Prior']@late,K*late.mean()), 'Prior should match random review in expectation.')
    delta=w['Geo+days']-w['Geo']
    low,high=c.paired_bounds(target,scores['Geo'],scores['Geo+days'])
    lines+=['',f'Additional confirmed late detections: {delta@late:+.2f}',
            f'Lower-bound difference: {100*(delta@late)/K:+.3f} percentage points',
            f'Possible paired difference including pending outcomes: [{100*low:+.3f}, {100*high:+.3f}] pp.',
            'These bounds cover unresolved labels only. They do not quantify sampling uncertainty.',
            '', 'Window breakdown using the same overall review queue. No subgroup re-ranking.',
            'Days      Fit    June   Pending   Late    Rate    GeoQ   DaysQ   GeoHit   DaysHit  HitChange']
    train_band=np.digitize(days[fit],[8,15,22])
    band=np.digitize(days[test],[8,15,22])
    balance=[]
    for i,label in enumerate(['0-7','8-14','15-21','22+']):
        inside=band==i
        n=(inside & known).sum()
        positives=inside & late
        rate=f'{positives.sum()/n:.2%}' if n else 'n/a'
        q0,q1=(w[key][inside].sum() for key in ('Geo','Geo+days'))
        h0,h1=(w[key][positives].sum() for key in ('Geo','Geo+days'))
        balance.append((q0,q1,h1-h0))
        lines.append(f'{label:<7}{(train_band==i).sum():6d} {inside.sum():7d} {(inside & ~known).sum():8d} '
                     f'{positives.sum():6d} {rate:>8} {q0:7.1f} {q1:7.1f} {h0:8.1f} {h1:9.1f} {h1-h0:+10.1f}')
    require(np.allclose(np.sum(balance,axis=0),[K,K,delta@late]),'Window totals disagree.')
    lines+=['',f'0-7 day share: fit {(train_band==0).mean():.3%}, June {(band==0).mean():.3%}.',
            'GeoQ / DaysQ = positions assigned by each model. Hit = confirmed late in those positions.',
            'Recall, average precision (AP), Brier and mean predicted risk use observed labels.',
            'Assumes original promise and geography were available at approval. Export has no revision history.',
            'The cohort depends on eventual delivery. The research question came from later test errors.',
            'June is development evidence only. A fresh independent evaluation is still needed.',
            'PASS | Data and metric checks only. No promotion decision.', '']
    text='\n'.join(lines)
    if REPORT.exists():
        require(REPORT.read_text(encoding='utf-8')==text, 'Existing June report differs. Preserved it.')
    else:
        a.save(REPORT,text)
    print(text)
    print('Saved',REPORT)


if __name__=='__main__':
    try:
        run()
    except (ValueError, TypeError, KeyError, OSError, csv.Error, b.ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore earlier output and share the error.')
