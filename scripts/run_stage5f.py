"""Stage 5F: freeze the Olist retrospective ranking model and evaluation plan.
Save beside the earlier scripts in scripts/. Run with the project venv.
The code fits on pre-June approvals delivered before July. No test evaluation.
"""
import os
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[key]='2'

from collections import Counter, defaultdict
from datetime import datetime
import csv
import json
from pathlib import Path
import sys
import warnings

try:
    import run_stage5b as b
    import numpy as np
    import sklearn
except ImportError as exc:
    sys.exit(f'Check the previous scripts and active Python environment. {exc}')

a, f, require = b.a, b.f, b.require
MODEL = a.ROOT/'models'/'stage5f_frozen.json'
REPORT = a.ROOT/'reports'/'stage5f_freeze.txt'
PLAN = {
    'scope':'Retrospective Strategy E, eligible eventually delivered orders only',
    'approval_start':'2016-09-15', 'approval_end_exclusive':'2018-06-01',
    'delivery_end_exclusive':'2018-07-01', 'decision_time':'order_approved_at',
    'label':'actual calendar day later than promised calendar day',
    'candidate':'Geo', 'comparators':['Timing','training_prevalence'],
    'calibration':'none', 'use':'ranking only, no absolute risk threshold',
    'review_fraction':0.10, 'capacity':'round(0.1 * eligible month size), nearest integer, ties to even',
    'ties':'fractional credit for uniform tie breaks at the review boundary',
    'test_approval_start':'2018-07-01','test_approval_end_exclusive':'2018-09-01',
    'test_months':{'2018-07':{'eligible':6021,'delivery_end_exclusive':'2018-09-01'},
                   '2018-08':{'eligible':6495,'delivery_end_exclusive':'2018-10-01'}},
    'primary':'equal-month mean of known late in monthly top 10 percent / monthly review capacity',
    'pending':'rank all eligible orders, report lower and upper bounds for unresolved outcomes',
    'secondary':['precision bounds','observed late recall','lift among observed orders',
                 'average precision','ROC AUC','Brier','log loss','mean probability gap'],
    'limitations':['eventual delivery is retrospective','state and seller assignment snapshots unverified',
                   'test extraction date unknown, August may be censored','monthly review is an offline simulation']
}


def training_rows():
    customers, clock, labels = {}, {}, {}
    audit = Counter()
    for row in b.raw('orders'):
        stamp = row['order_approved_at'].strip()
        if not stamp:
            continue
        approved = datetime.fromisoformat(stamp)
        # Filter on approval BEFORE examining any outcome information.
        if not a.START <= approved < a.JUN:
            continue
        date = row['order_delivered_customer_date'].strip()
        due = row['order_estimated_delivery_date'].strip()
        if row['order_status'].strip() != 'delivered' or not date or not due:
            continue
        delivered = datetime.fromisoformat(date)
        promised = datetime.fromisoformat(due).date()
        if delivered <= approved or promised < approved.date():
            continue
        group = 'historical' if approved < a.MAY else 'may'
        audit[group] += 1
        if delivered >= a.JUL:
            audit[group+'_pending'] += 1
            continue
        key = row['order_id'].strip()
        require(key and key not in labels,'Missing or duplicate training key.')
        label = int(delivered.date()>promised)
        if approved < a.MAY and delivered < a.MAY:
            audit['old_observed'] += 1
            audit['old_late'] += label
        if approved >= a.MAY:
            audit['may_late'] += label
        bought = datetime.fromisoformat(row['order_purchase_timestamp'].strip())
        delay = (approved-bought).total_seconds()/3600
        clock[key] = f.baseline(approved.hour, approved.isoweekday(), delay)
        customers[key] = row['customer_id'].strip()
        labels[key] = label
    expected = {'historical':70844,'old_observed':68277,'old_late':4947,
                'may':6940,'may_pending':22,'may_late':437}
    for name, value in expected.items():
        require(audit[name]==value, f'Prior cohort mismatch for {name}: {audit[name]} vs {value}.')
    require(len(labels)+audit['historical_pending']+audit['may_pending']==77784,
            'Refit cohort does not reconcile.')
    return customers, clock, labels, audit


def geography(customers):
    """Use only destination and seller states. No IDs enter either model."""
    dest = b.dimension('customers','customer_id',set(customers.values()),lambda r:r['customer_state'].strip())
    by_order, sellers = defaultdict(set),set()
    for row in b.raw('order_items'):
        key = row['order_id'].strip()
        if key not in customers:
            continue
        seller = row['seller_id'].strip()
        require(seller,'Missing seller.')
        by_order[key].add(seller)
        sellers.add(seller)
    require(by_order.keys()==customers.keys(),'Some orders have no seller.')
    states = b.dimension('sellers','seller_id',sellers,lambda r:r['seller_state'].strip())
    result = {}
    for key,ids in by_order.items():
        customer = dest[customers[key]]
        origins = {states[s] for s in ids}
        require(customer and all(origins), 'Missing state. Review before refitting.')
        bucket = ('same_state' if origins=={customer} else
                  'mixed' if customer in origins else 'all_interstate')
        state = next(iter(origins)) if len(ids)==1 else '__MULTIPLE_SELLERS__'
        result[key]=(customer,bucket,state)
    return result


def verify_earlier(clock,geo,labels):
    original,meta=a.read_train()
    require(original.keys()<=labels.keys(),'Lost earlier training orders.')
    path=a.DATA/'candidates_only.csv'
    require(f.digest(path)==meta['sha256'][path.name],'Candidate checksum changed.')
    seen=set()
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream,strict=True)
        for row in reader:
            k=row['order_id']
            require(k in original and k not in seen,'Invalid Stage 4B reference key.')
            seen.add(k)
            _,inputs,y=original[k]
            require(y==labels[k] and tuple(row[n] for n in b.GEO)==geo[k]
                    and np.allclose(clock[k],inputs,rtol=1e-10,atol=1e-11),
                    'A timing, geography or label value differs from Stage 4B.')
    require(seen==original.keys(),'Incomplete Stage 4B parity check.')


def fit(name,x,y):
    """Export scaler and coefficients as plain JSON, with explicit one-hot maps."""
    use_geo = name=='Geo'
    c = .01 if use_geo else 1.0
    numeric = b.make_pipeline(b.SimpleImputer(strategy='median'),b.StandardScaler())
    blocks=[('time',numeric,list(range(5)))]
    if use_geo:
        blocks.append(('states',b.OneHotEncoder(handle_unknown='ignore'),[5,6,7]))
    prep=b.ColumnTransformer(blocks,remainder='drop',sparse_threshold=1.0)
    features=prep.fit_transform(x)
    model=b.LogisticRegression(C=c,solver='lbfgs',max_iter=2000,tol=1e-7)
    with warnings.catch_warnings():
        warnings.simplefilter('error',b.ConvergenceWarning)
        model.fit(features,y)
    scaler=prep.named_transformers_['time'].steps[-1][1]
    coef=model.coef_[0]
    spec={'C':c,'intercept':float(model.intercept_[0]),'means':scaler.mean_.tolist(),
          'scales':scaler.scale_.tolist(),'time_weights':coef[:5].tolist(),
          'columns':list(b.TIME+(b.GEO if use_geo else ())), 'category_weights':{}}
    j=5
    if use_geo:
        for field,levels in zip(b.GEO,prep.named_transformers_['states'].categories_,strict=True):
            spec['category_weights'][field]={str(v):float(w) for v,w in zip(levels,coef[j:j+len(levels)],strict=True)}
            j+=len(levels)
    require(j==len(coef),'Unexpected design matrix layout.')
    return spec,model.predict_proba(features)[:,1]


def predict(spec,x):
    """Score a matrix with timing columns followed by geography, in Stage 4B order."""
    require(tuple(spec['columns']) in (b.TIME,b.TIME+b.GEO),'Unexpected input order.')
    z=(np.asarray(x[:,:5],dtype=float)-spec['means'])/spec['scales']
    logit=z@spec['time_weights']+spec['intercept']
    for i,field in enumerate(spec['columns'][5:],5):
        mapping=spec['category_weights'][field]
        logit += np.array([mapping.get(str(v),0.) for v in x[:,i]])
    return np.exp(-np.logaddexp(0,-logit))


def run():
    print('Reconciling development approvals and earlier features...',flush=True)
    customers,clock,labels,audit=training_rows()
    geo=geography(customers)
    verify_earlier(clock,geo,labels)
    ids=sorted(labels)
    x=np.asarray([clock[key]+geo[key] for key in ids],dtype=object)
    y=np.asarray([labels[key] for key in ids])
    require(x.shape==(len(y),8) and set(y)=={0,1},'Unexpected training matrix.')
    require(b.TIME==('hour_sin','hour_cos','weekday_sin','weekday_cos','log1p_delay_hours')
            and b.GEO==('customer_state','seller_geography_bucket','single_seller_state'),
            'Feature definitions changed.')
    saved={'format':'olist-geo-v1','plan':PLAN,'training_rows':len(y),'training_late':int(y.sum()),
           'training_prevalence':float(y.mean()),'runtime':[sys.version.split()[0],np.__version__,sklearn.__version__],
           'time_transform':'Clock hour / 24, ISO weekday minus 1 / 7, both sine then cosine, log1p delay in hours',
           'unseen_categories':'zero contribution, report count separately',
           'source_checksums':{Path(m.__file__).name:f.digest(Path(m.__file__)) for m in (a,b,f)},
           'models':{}}
    references={}
    for name in ('Geo','Timing'):
        print('Fitting',name,flush=True)
        saved['models'][name],references[name]=fit(name,x,y)
    payload=json.dumps(saved,indent=2,sort_keys=True,allow_nan=False)+'\n'
    decoded=json.loads(payload)
    for name,ref in references.items():
        actual=predict(decoded['models'][name],x)
        require(np.allclose(ref,actual,rtol=1e-11,atol=1e-12),'Serialized scores differ from sklearn.')
    MODEL.parent.mkdir(parents=True,exist_ok=True)
    if MODEL.exists():
        require(MODEL.read_text(encoding='utf-8')==payload,
                'A different frozen model already exists. It has been preserved.')
    else:
        a.save(MODEL,payload)
    require(MODEL.read_text(encoding='utf-8')==payload,'Saved JSON could not be verified.')
    lines=['OLIST | Stage 5F | Frozen retrospective ranking experiment',
           'Pre-June approvals, outcomes strictly before July 1, 2018. June for delivery follow-up.',
           f"Eligible: 77,784 | pending: {77784-len(y):,} | fitted: {len(y):,}",
           f"Pending through April: {audit['historical_pending']:,} | May pending: {audit['may_pending']:,}",
           f'Observed late: {y.sum():,} | observed on time: {len(y)-y.sum():,} | prior: {y.mean():.3%}',
           'Earlier training cohort: 63,998 timing, geography and target rows reconciled.',
           'Selected: Geo logistic C=0.01. Five timing inputs and three state features.',
           'Benchmarks: timing-only C=1 and training prevalence. Raw scores, no sigmoid.',
           'JSON scores reproduce sklearn for both models on all refit rows.',
           'Planned test: July and August 2018, one month follow-up per approval month.',
           'Monthly top 10% with fractional boundary ties. Primary: equal-month mean lower precision bound.',
           'Conditions on eventual delivery. Historical availability of seller and destination states unconfirmed.',
           'Ranks are exploratory. No fixed probability threshold or operational deployment.',
           'Frozen JSON checksum: '+f.digest(MODEL),
           'PASS | Refit and policy saved. No June or later approval outcomes evaluated.','']
    report='\n'.join(lines)
    a.save(REPORT,report)
    print(report)
    print('Saved',REPORT)


if __name__=='__main__':
    try:
        run()
    except (ValueError,KeyError,OSError,TypeError,csv.Error,b.ConvergenceWarning) as e:
        sys.exit(f'FAIL | {e} Ignore previous reports and share this message.')
