"""Olist 6A: post-test diagnosis only. Save next to run_stage5g.py.
Read the frozen model and original data, write a separate aggregate report.
No training, parameter search, threshold changes, score reversal or row exports.
"""
from datetime import datetime
import csv
import math
import sys
try:
    import run_stage5g as g
    import numpy as np
except ImportError as e:
    sys.exit(f'Check the project environment and previous scripts. {e}')

a,b,f,freeze,require = g.a,g.b,g.f,g.freeze,g.require
REPORT = a.ROOT/'reports'/'stage6a_error_analysis.txt'


def enrich(period, keys, labels, cutoff):
    """Independently verify dates, label direction and clock features.
    Promised days and realized duration are descriptive diagnostics only.
    """
    wanted = set(keys)
    details = {}
    for r in b.raw('orders'):
        key = r['order_id'].strip()
        if key not in wanted:
            continue
        approved = datetime.fromisoformat(r['order_approved_at'])
        purchased = datetime.fromisoformat(r['order_purchase_timestamp'])
        due = datetime.fromisoformat(r['order_estimated_delivery_date']).date()
        actual = datetime.fromisoformat(r['order_delivered_customer_date'])
        if period != 'Refit':
            require(approved.strftime('%Y-%m')==period, 'Approval month mismatch.')
        else:
            require(a.START <= approved < a.JUN, 'Refit date mismatch.')
        promised = (due-approved.date()).days
        observed = actual < cutoff
        days = (actual.date()-approved.date()).days if observed else np.nan
        y = int(days > promised) if observed else -1
        h = 2*math.pi*approved.hour/24
        d = 2*math.pi*approved.weekday()/7
        delay = (approved-purchased).total_seconds()/3600
        time = [math.sin(h),math.cos(h),math.sin(d),math.cos(d),math.log1p(delay)]
        require(key not in details,'Duplicate key in date check.')
        details[key] = y, time, promised, days, approved.day
    require(wanted==details.keys(), 'Date check incomplete.')
    rows = [details[k] for k in keys]
    y,clock,due,days,day = (np.asarray(x) for x in zip(*rows))
    require(np.array_equal(y,labels),'Independent late-label check failed.')
    return clock,due,days,day


def holdout_keys(plan):
    """Reconstruct exactly the sorted ID order used by 5G, without exporting IDs."""
    groups = {m:{} for m in plan['test_months']}
    for r in b.raw('orders'):
        s=r['order_approved_at'].strip()
        if not s:
            continue
        approved=datetime.fromisoformat(s)
        m=approved.strftime('%Y-%m')
        if m not in groups or r['order_status'].strip()!='delivered':
            continue
        due,actual=r['order_estimated_delivery_date'].strip(),r['order_delivered_customer_date'].strip()
        if not due or not actual:
            continue
        if datetime.fromisoformat(due).date()>=approved.date() and datetime.fromisoformat(actual)>approved:
            groups[m][r['order_id'].strip()]=r['customer_id'].strip()
    return groups


def explain(spec,x,p):
    """Each column is one exact additive term in the positive-class log odds."""
    z=(x[:,:5].astype(float)-spec['means'])/spec['scales']
    terms = [z[:,j]*spec['time_weights'][j] for j in range(5)]
    for j,name in enumerate(spec['columns'][5:],5):
        terms.append(np.array([spec['category_weights'][name].get(v,0.) for v in x[:,j]]))
    terms=np.column_stack(terms)
    require(np.allclose(np.log(p/(1-p)),spec['intercept']+terms.sum(axis=1),
                        atol=1e-10,rtol=1e-10), 'Log-odds decomposition mismatch.')
    return terms


def describe(name,mask,y,p,due,days,w=None):
    known = mask & (y>=0)
    n=int(mask.sum())
    if not known.any():
        return f'{name:<19} {n:6d} | no observed labels'
    rate=y[known].mean()
    pred=p[known].mean()
    selected = '' if w is None else f' {w[mask].sum():7.1f} {((1-w[known])*y[known]).sum():7.1f}'
    return (f'{name:<19} {n:6d} {known.sum():6d} {y[known].sum():5d} {rate:7.2%} {pred:7.2%}'
            f' {100*(pred-rate):+7.2f} {np.median(due[known]):6.1f} {np.median(days[known]):6.1f}'+selected)


def weighted_mean(arr,weight):
    if weight.sum()<=0:
        return float('nan')
    return np.average(arr,weights=weight)


def queue_diagnostics(y,p,w,terms,spec):
    known=(y>=0)
    lines=['', 'Review simulation | expected counts include fractional ties',
           'Group               Total    Known   Late  On time Pending  Actual   Score']
    for name,weight in [('Reviewed',w),('Outside review',1-w)]:
        observed=weight*known
        lines.append(f'{name:<17} {weight.sum():7.1f} {observed.sum():8.1f} {weight@(y==1):6.1f} '
                     f'{weight@(y==0):8.1f} {weight@(y<0):7.1f} {weighted_mean(y,observed):7.2%} '
                     f'{weighted_mean(p,observed):7.2%}')
    lines += ['', 'Mean additive log-odds contributions. Larger values raise the score.',
              'Reviewed on-time = false alarms. Unreviewed late = misses.',
              'Feature                       False alarms   Misses   Difference']
    false = w*(y==0)
    missed = (1-w)*(y==1)
    values=[]
    for name,term in zip(spec['columns'],terms.T,strict=True):
        u,v=weighted_mean(term,false),weighted_mean(term,missed)
        values.append((name,u,v,u-v))
    for name,u,v,diff in sorted(values,key=lambda item:-abs(item[-1])):
        lines.append(f'{name:<30} {u:+10.4f} {v:+10.4f} {diff:+10.4f}')
    lines += ['', 'Score bands from highest to lowest, with ties shared across adjacent bands.',
              'Band    Total    Known    Late     Actual   Mean score']
    previous=np.zeros(len(y))
    for j in range(1,11):
        cumulative=g.allocation(p,round(j*len(y)/10)) if j<10 else np.ones(len(y))
        weight=cumulative-previous
        require(np.min(weight)>=-1e-10,'Non-nested risk bands.')
        obs=weight*known
        lines.append(f'{j:4d} {weight.sum():8.1f} {obs.sum():8.1f} {weight@(y==1):7.1f} '
                     f'{weighted_mean(y,obs):9.2%} {weighted_mean(p,obs):10.2%}')
        previous=cumulative
    return lines


def diagnostics(saved):
    plan=saved['plan']
    spec=saved['models']['Geo']
    lines=['OLIST | Stage 6A | Post-test failure analysis | No training or model selection',
           'Frozen Geo SHA256 '+g.MODEL_SHA,
           'Do not deploy for prioritization. Any future revision requires fresh evaluation data.',
           'Refit is in-sample context only. July and August are the already reported holdout.',
           'Aggregate diagnostics are exploratory. Small groups and incomplete follow-up can distort comparisons.',
           'Late = actual calendar day after promised day. Pending outcomes remain unknown.',
           'Total includes pending. Rates, mean scores and medians use observed labels.',
           'Gap = score minus actual, in percentage points. Due and Trip are median days from approval',
           'to promise and actual arrival. Queue = review count. Miss = late orders outside review.',
           'Ties are fractional. Timing and geography are the only score inputs.']
    customers,clock,labels,_=freeze.training_rows()
    geo=freeze.geography(customers)
    keys=sorted(labels)
    train_x=np.asarray([clock[k]+geo[k] for k in keys],dtype=object)
    train_y=np.asarray([labels[k] for k in keys])
    require((len(train_y),int(train_y.sum()))==(saved['training_rows'],saved['training_late']),
            'Training totals changed.')
    groups=holdout_keys(plan)
    all_test={k:v for sub in groups.values() for k,v in sub.items()}
    require(not set(labels).intersection(all_test), 'Training and holdout intersect.')
    origins=freeze.geography(all_test)
    ref_states=sorted(set(train_x[:,5]),key=lambda s:(-np.sum(train_x[:,5]==s),s))[:10]
    periods=[('Refit',train_x,train_y),*g.test_rows(plan)]
    for m,x,y in periods:
        print('Checking',m,flush=True)
        test=m!='Refit'
        ids=sorted(groups[m]) if test else keys
        cutoff=(datetime.fromisoformat(plan['test_months'][m]['delivery_end_exclusive'])
                if test else a.JUL)
        time,due,days,day=enrich(m,ids,y,cutoff)
        require(np.allclose(x[:,:5].astype(float),time,rtol=1e-10,atol=1e-11),'Clock mismatch.')
        if test:
            require(np.array_equal(x[:,5:],np.asarray([origins[k] for k in ids])),
                    'Geography row mismatch.')
        p=freeze.predict(spec,x)
        terms=explain(spec,x,p)
        w=g.allocation(p,g.CAPACITY[m]) if test else None
        lines += ['', '=== '+m+' ===',
                  'Group                Total  Known  Late  Actual   Score Gap(pp)    Due   Trip'+
                  ('   Queue    Miss' if test else '')]
        parts=[('All',np.ones(len(y),dtype=bool))]
        parts += [(s,x[:,6]==s) for s in ('same_state','all_interstate','mixed')]
        parts += [('Multiple sellers',x[:,7]=='__MULTIPLE_SELLERS__')]
        parts += [('Destination '+s,x[:,5]==s) for s in ref_states]
        parts += [('Other destinations',~np.isin(x[:,5],ref_states))]
        parts += [('Promise 0-7d',due<=7),('Promise 8-14d',(due>7)&(due<=14)),
                  ('Promise 15-21d',(due>14)&(due<=21)),('Promise 22+d',due>21)]
        if test:
            parts += [(f'Approval days {lo}-{hi}',(day>=lo)&(day<=hi))
                      for lo,hi in ((1,7),(8,14),(15,21),(22,31))]
        lines += [describe(name,mask,y,p,due,days,w) for name,mask in parts]
        if test:
            lines += queue_diagnostics(y,p,w,terms,spec)
    lines += ['', 'Groups overlap. Destination list was chosen by training volume.',
              'Contributions explain model scores, not what caused a late delivery.',
              'Promise and realized dates are diagnostic only. No reversal, change of review fraction or retuning.',
              'Historical state snapshots and the extraction date remain unverified.',
              'PASS | Stage 5G reproduced. No model or holdout report changed.', '']
    return '\n'.join(lines)


def main():
    saved=g.load_frozen()
    original=g.REPORT.read_text(encoding='utf-8-sig')
    require(g.evaluate(saved)==original,'Stage 5G does not reproduce. Preserve the original and check inputs.')
    text=diagnostics(saved)
    require(f.digest(freeze.MODEL)==g.MODEL_SHA and g.REPORT.read_text(encoding='utf-8-sig')==original,
            'Frozen inputs changed during analysis.')
    a.save(REPORT,text)
    print('PASS | Saved',REPORT)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError,csv.Error) as exc:
        sys.exit(f'FAIL | {exc} Ignore previous diagnostic reports and share this error.')
