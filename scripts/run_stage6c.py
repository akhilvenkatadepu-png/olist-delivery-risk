"""Stage 6C | Conditional research only, using Olist development history.
Place beside run_stage5d.py and run_stage5f.py. No July/August evaluation.
No fitted models, thresholds or rows are saved. The report is aggregate only.
"""
from datetime import datetime
import csv
import warnings
import sys

try:
    import run_stage5d as d
    import run_stage5f as freeze
    import numpy as np
except ImportError as exc:
    sys.exit(f'Check your earlier scripts and Python environment. {exc}')

a,b,f,require = d.a,d.b,d.f,d.require
REPORT = a.ROOT/'reports'/'stage6c_promise_study.txt'
# Same settings as the two historical references. Each matched pair changes
# only the presence of one continuous promised-window feature.
VARIANTS = [('Timing', False, False, 1.), ('Timing+days', False, True, 1.),
            ('Geo', True, False, .01), ('Geo+days', True, True, .01)]
EXPECTED = {'Timing':(427.,123.),'Geo':(628.,244.)}


def development_rows():
    """Build the earlier retrospective cohort. Keep target data out of X."""
    original,_=a.read_train()
    customers,rows={},{}
    for r in b.raw('orders'):
        stamp=r['order_approved_at'].strip()
        if not stamp:
            continue
        approved=datetime.fromisoformat(stamp)
        # No approval from April 2018 onward participates in any comparison.
        if not a.START<=approved<a.APR:
            continue
        due=r['order_estimated_delivery_date'].strip()
        done=r['order_delivered_customer_date'].strip()
        if r['order_status'].strip()!='delivered' or not due or not done:
            continue
        delivered=datetime.fromisoformat(done)
        promised=datetime.fromisoformat(due).date()
        if delivered<=approved or promised<approved.date():
            continue
        key=r['order_id'].strip()
        require(key and key not in rows,'Duplicate or missing order ID.')
        bought=datetime.fromisoformat(r['order_purchase_timestamp'].strip())
        clock=f.baseline(approved.hour,approved.isoweekday(),(approved-bought).total_seconds()/3600)
        # This is a hypothetical approval-time input, conditional on the
        # exported promise being the original date shown at purchase.
        days=(promised-approved.date()).days
        label=int(delivered.date()>promised) if delivered<a.MAY else -1
        if label>=0:
            require(key in original,'Observed order absent from Stage 4B.')
            t,x,y=original[key]
            require(t==approved and label==y and np.allclose(clock,x,rtol=1e-10,atol=1e-11),
                    'Observed row differs from Stage 4B.')
        else:
            require(key not in original,'Pending order has a training outcome.')
        customers[key]=r['customer_id'].strip()
        rows[key]=(approved,delivered,clock,days,label)
    require(len(rows)==64220 and original.keys()<=rows.keys(),'Historical membership changed.')
    geography=freeze.geography(customers)
    x=np.array([r[2]+geography[k] for k,r in rows.items()],dtype=object)
    approved=np.array([r[0] for r in rows.values()],dtype='datetime64[us]')
    delivered=np.array([r[1] for r in rows.values()],dtype='datetime64[us]')
    days=np.array([r[3] for r in rows.values()],dtype=int)
    y=np.array([r[4] for r in rows.values()])
    require(x.shape==(64220,8) and (y<0).sum()==222,'Check feature layout or label masking.')
    return x,days,y,approved,delivered


def score(x,days,fit,score_mask,train_labels,geo,add_days,c):
    # Exact column allowlist. No delivery data, final status, month, ID,
    # geography target encoding, reviewer feedback or actual transit time.
    z=np.column_stack((x,np.log1p(days)))
    numeric=list(range(5))+([8] if add_days else [])
    blocks=[('numeric', b.make_pipeline(b.SimpleImputer(strategy='median'),
                                      b.StandardScaler()), numeric)]
    if geo:
        blocks.append(('geo',b.OneHotEncoder(handle_unknown='ignore'),[5,6,7]))
    pipeline=b.make_pipeline(b.ColumnTransformer(blocks,remainder='drop',sparse_threshold=1.0),
                             b.LogisticRegression(C=c,solver='lbfgs',max_iter=2000,tol=1e-7))
    with warnings.catch_warnings():
        warnings.simplefilter('error',b.ConvergenceWarning)
        pipeline.fit(z[fit],train_labels)
    return pipeline.predict_proba(z[score_mask])[:,1]


def allocation(p):
    k=round(len(p)*.10)
    cut=np.partition(p,-k)[-k]
    weight=(p>cut).astype(float)
    tied=p==cut
    weight[tied]=(k-weight.sum())/tied.sum()
    require(np.isclose(weight.sum(),k),'Invalid review capacity.')
    return weight/k


def paired_bounds(labels,p0,p1):
    diff=allocation(p1)-allocation(p0)
    unknown=diff[labels<0]
    delta=diff@(labels==1)
    return delta+np.minimum(unknown,0).sum(),delta+np.maximum(unknown,0).sum()


def run():
    x,days,y,approved,delivered=development_rows()
    names=[name for name,*_ in VARIANTS]
    metrics={n:[] for n in names}
    pairs={'Timing':[],'Geo':[]}
    output=['OLIST | Stage 6C | Promise-window development study',
            'Exploratory after the original holdout diagnosis. No independent V2 evaluation.',
            'Assumption: the exported date is the original promise known at approval.',
            'The data do not establish that the promise was never revised. Production use stays blocked.',
            'days = log(1 + calendar days remaining at approval). Actual delivery is never a predictor.',
            'Matching fixed C within each pair: Timing 1, Geo 0.01. Training-only transformations.',
            'Monthly top 10% of retrospective eligible approvals. Label masking matches Stage 5D.',
            'Fit7 and Eval7 count orders with 0-7 days remaining. Percentages show their shares.',
            '', 'Month      Fit   Fit7   Fit7%    Eval  Eval7  Eval7%  Pending    K']
    for m,n in zip(d.MONTHS,d.SIZES,strict=True):
        train,test,observed=d.masks(approved,delivered,m)
        require(test.sum()==n and set(y[train])=={0,1} and not (train&test).any(),
                'Training or score dates failed.')
        labels=np.where(observed,y[test],-1)
        require(np.all(labels[observed]>=0),'Observed row is missing its label.')
        fit7=days[train]<=7
        eval7=days[test]<=7
        print('Checking',m,flush=True)
        output.append(f'{m} {train.sum():7d} {fit7.sum():6d} {fit7.mean():7.2%} {n:7d} '
                      f'{eval7.sum():6d} {eval7.mean():7.2%} {(~observed).sum():7d} {round(n*.1):5d}')
        risks={}
        for name,geo,add,c in VARIANTS:
            p=score(x,days,train,test,y[train],geo,add,c)
            risks[name]=p
            metrics[name].append(d.measure(labels,p))
        for name in pairs:
            pairs[name].append(paired_bounds(labels,risks[name],risks[name+'+days']))
    metrics={k:np.array(v) for k,v in metrics.items()}
    for key,expected in EXPECTED.items():
        require(np.allclose(metrics[key][:,4:].sum(axis=0),expected,rtol=0,atol=.01),
                f'{key} did not reproduce Stage 5D queue counts. Preserve the earlier results.')
    output += ['', 'Equal-month means. AP and Brier use observed labels. Lower and upper include pending bounds.',
               'Found and Pending sum the six queues, with fractional ties. Higher AP and lower Brier are better.',
               'Model            Lower     Upper      AP     Brier    Found   Pending']
    for name in names:
        lo,hi,ap,br=metrics[name].mean(axis=0)[:4]
        hits,miss=metrics[name][:,4:].sum(axis=0)
        output.append(f'{name:<13} {lo:9.3%} {hi:9.3%} {ap:8.5f} {br:9.6f} {hits:8.2f} {miss:8.2f}')
    output+=['','Monthly lower-bound precision, with days minus without in percentage points.',
             'Month      Timing  Timing+days   Change       Geo   Geo+days   Change']
    for i,m in enumerate(d.MONTHS):
        t,tw,g,gw=[metrics[k][i,0] for k in names]
        output.append(f'{m} {t:9.2%} {tw:11.2%} {100*(tw-t):+8.3f} {g:9.2%} {gw:10.2%} {100*(gw-g):+8.3f}')
    output+=['','Paired sensitivity to unresolved outcomes. These are not confidence intervals.']
    for name,p in pairs.items():
        diff=metrics[name+'+days'][:,0]-metrics[name][:,0]
        lo,hi=np.mean(p,axis=0)*100
        output.append(f'{name} adding days: change in mean lower bound {100*diff.mean():+.3f} pp, '
                      f'higher in {(diff>1e-12).sum()}/6 months. Paired possible gap [{lo:+.3f}, {hi:+.3f}] pp.')
    output+=['','Short-window cases were sparse in development. Weak evidence cannot resolve later drift.',
             'Retrospective eventually delivered orders only. No operational benefit or causal effect estimated.',
             'PASS | Both reference queues reproduced. No April or later approvals used. No model saved.']
    text='\n'.join(output)+'\n'
    a.save(REPORT,text)
    print(text)
    print('Saved',REPORT)


if __name__=='__main__':
    try:
        run()
    except (OSError,ValueError,TypeError,KeyError,csv.Error,b.ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore any previous diagnostic output and share this message.')
