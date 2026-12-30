"""Olist Stage 5B: offline sensitivity study, no promotion or model overwrite.
Save in scripts/ next to run_stage5a.py, build_stage4b.py and check_stage4a.py.
The 17 candidate features are hypothetical approval-time snapshots. This local
experiment tests their value, not whether those snapshots existed historically.
"""
import csv
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
import math
import sys
import warnings

try:
    import run_stage5a as a
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    from sklearn.pipeline import make_pipeline
    from sklearn.linear_model import LogisticRegression
    from sklearn.exceptions import ConvergenceWarning
    import numpy as np
except ImportError as exc:
    sys.exit(f'Check the Stage 4 and 5A files in scripts/ and the active environment: {exc}')

f, require = a.features, a.require
REPORT = a.ROOT / 'reports' / 'stage5b_comparison.txt'
NAMES = a.INPUTS + f.CANDIDATES
CATEGORICAL = {'customer_state', 'seller_geography_bucket', 'single_seller_state',
               'category_scope', 'single_product_category'}
TIME = a.INPUTS
GEO = ('customer_state', 'seller_geography_bucket', 'single_seller_state')
CART = ('item_count','distinct_product_count','seller_count','multiple_sellers',
        'log1p_merchandise_brl','log1p_freight_brl','freight_share_of_total','log1p_average_item_brl')
PRODUCT = ('category_scope','single_product_category','log1p_weight_kg','log1p_volume_litres',
           'weight_incomplete','volume_incomplete')
RUNS = [('Timing', TIME), ('+ Destination', TIME + GEO[:1]), ('+ Geography', TIME + GEO),
        ('+ Cart', TIME + CART), ('+ Catalog', TIME + PRODUCT),
        ('+ Geo and cart', TIME + GEO + CART), ('+ All candidates', TIME + GEO + CART + PRODUCT)]
# Previously reported metrics are a consistency check, never an optimization target.
REFERENCE = (0.076492, 0.542663, 0.059254, 0.236118)


def raw(name):
    path = a.ORDERS.parent / ('olist_' + name + '_dataset.csv')
    with path.open(encoding='utf-8-sig', newline='') as h:
        for row in csv.DictReader(h, strict=True):
            yield row


def may_and_customers(train):
    customers, may = {}, {}
    for r in raw('orders'):
        key = r['order_id'].strip()
        if key in train:
            customers[key] = r['customer_id'].strip()
            continue
        stamp = r['order_approved_at'].strip()
        if not stamp or not a.MAY <= (approved := datetime.fromisoformat(stamp)) < a.JUN:
            continue
        actual, due = r['order_delivered_customer_date'].strip(), r['order_estimated_delivery_date'].strip()
        if r['order_status'].strip() != 'delivered' or not actual or not due:
            continue
        delivered, promise = datetime.fromisoformat(actual), datetime.fromisoformat(due).date()
        if not approved < delivered < a.JUL or promise < approved.date():
            continue
        delay = (approved - datetime.fromisoformat(r['order_purchase_timestamp'])).total_seconds()/3600
        may[key] = (f.baseline(approved.hour, approved.isoweekday(), delay),
                    int(delivered.date() > promise))
        customers[key] = r['customer_id'].strip()
    return customers, may


def dimension(table, id_field, wanted, project):
    lookup = {}
    for r in raw(table):
        k = r[id_field].strip()
        if k in wanted:
            require(k not in lookup, f'Duplicate key in {table}.')
            lookup[k] = project(r)
    require(wanted == lookup.keys(), f'Missing keys in {table}.')
    return lookup


def product(r):
    values = [Decimal(r['product_'+k].strip() or '0')
              for k in ('weight_g','length_cm','height_cm','width_cm')]
    w,l,h,b = values
    return r['product_category_name'].strip(), w if w>0 else None, l*h*b if min(l,h,b)>0 else None


def rebuild(customers):
    """Same complete-line sums and distinct counts as 09_training_checked.sql."""
    dest = dimension('customers','customer_id',set(customers.values()),lambda r:r['customer_state'].strip())
    items, keys, sellers, products = defaultdict(list), set(), set(), set()
    for r in raw('order_items'):
        k = r['order_id'].strip()
        if k not in customers:
            continue
        line = (k, int(r['order_item_id']))
        require(line not in keys, 'Duplicate order line.')
        keys.add(line)
        s,p = r['seller_id'].strip(), r['product_id'].strip()
        sellers.add(s)
        products.add(p)
        items[k].append((s,p,Decimal(r['price']),Decimal(r['freight_value'])))
    require(items.keys()==customers.keys(), 'Some selected orders have no lines.')
    states = dimension('sellers','seller_id',sellers,lambda r:r['seller_state'].strip())
    catalog = dimension('products','product_id',products,product)
    for k, lines in items.items():
        n = len(lines)
        customer = dest[customers[k]]
        seller_ids = {s for s,_,_,_ in lines}
        origins = {states[s] for s in seller_ids}
        require(customer and all(origins), 'Missing seller or destination state.')
        geo = ('same_state' if origins=={customer} else
               'mixed' if customer in origins else 'all_interstate')
        prods = [p for _,p,_,_ in lines]
        cats, grams, volumes = zip(*(catalog[p] for p in prods))
        named = set(cats)-{''}
        scope = ('missing_category' if not named else 'partial_category_coverage' if '' in cats
                 else 'multi_category' if len(named)>1 else 'single_category')
        price, freight = sum(x[2] for x in lines), sum(x[3] for x in lines)
        require(price>0, 'Nonpositive merchandise value.')
        # Only checkout and catalog fields are passed into the transform.
        row = dict(customer_state=customer,seller_geography_bucket=geo,
                   single_seller_state=next(iter(origins)) if len(seller_ids)==1 else '',
                   item_count=n,distinct_product_count=len(set(prods)),seller_count=len(seller_ids),
                   total_merchandise_value=price,total_freight_value=freight,
                   freight_to_merchandise_ratio=freight/price,average_item_value=price/n,
                   category_scope=scope,single_product_category=cats[0] if scope=='single_category' else '',
                   total_weight_g='' if None in grams else sum(grams),
                   total_volume_cm3='' if None in volumes else sum(volumes),
                   incomplete_weight_coverage='t' if None in grams else 'f',
                   incomplete_dimension_coverage='t' if None in volumes else 'f')
        yield k, f.candidates(row)


def normalized(vals):
    require(len(vals)==len(f.CANDIDATES), 'Candidate width mismatch.')
    return tuple(str(x) if name in CATEGORICAL else np.nan if x=='' else float(x)
                 for name,x in zip(f.CANDIDATES, vals, strict=True))


def matrices():
    require(len(NAMES)==22 and len(set(NAMES))==22 and TIME+GEO+CART+PRODUCT==NAMES,
            'Unexpected feature definition.')
    train, meta = a.read_train()
    val, eligible = a.reconcile_and_validate(train)
    customers, may = may_and_customers(train)
    require(list(may.values())==val and eligible==6940 and len(val)==6918
            and sum(v[1] for v in val)==437, 'May cohort differs from 5A.')
    source = a.DATA/'candidates_only.csv'
    require(f.digest(source)==meta['sha256'][source.name] and tuple(meta['disabled_candidates'])==f.CANDIDATES,
            'Stage 4B candidates differ from manifest.')
    extra = {}
    with source.open(encoding='utf-8-sig', newline='') as h:
        reader = csv.reader(h, strict=True)
        require(next(reader,[])==['order_id',*f.CANDIDATES], 'Candidate header mismatch.')
        for k,*values in reader:
            require(k in train and k not in extra, 'Bad candidate key.')
            extra[k] = normalized(values)
    require(extra.keys()==train.keys(), 'Missing training candidates.')
    for k, values in rebuild(customers):
        current = normalized(values)
        if k in train:
            for name,x,z in zip(f.CANDIDATES,extra[k],current,strict=True):
                ok = x==z if name in CATEGORICAL else ((math.isnan(x) and math.isnan(z))
                         or math.isclose(x,z,rel_tol=1e-9,abs_tol=1e-11))
                require(ok, f'Raw reconstruction differs from Stage 4B for {name}.')
        else:
            extra[k] = current
    x = np.asarray([v[1]+extra[k] for k,v in train.items()],dtype=object)
    xv = np.asarray([v[0]+extra[k] for k,v in may.items()],dtype=object)
    return x, np.asarray([v[2] for v in train.values()]), xv, np.asarray([v[1] for v in val])


def predict(cols,x,y,xv):
    numeric = [NAMES.index(k) for k in cols if k not in CATEGORICAL]
    categories = [NAMES.index(k) for k in cols if k in CATEGORICAL]
    blocks = [('numeric',make_pipeline(SimpleImputer(strategy='median'),StandardScaler()),numeric)]
    if categories:
        blocks.append(('category',OneHotEncoder(handle_unknown='ignore'),categories))
    pipeline = make_pipeline(ColumnTransformer(blocks, remainder='drop',sparse_threshold=1.0),
                             LogisticRegression(C=1,solver='lbfgs',class_weight=None,
                                                max_iter=1000,tol=1e-7))
    with warnings.catch_warnings():
        warnings.simplefilter('error',ConvergenceWarning)
        pipeline.fit(x,y)
    p = pipeline.predict_proba(xv)[:,1]
    require(np.isfinite(p).all() and np.all((p>=0)&(p<=1)), 'Invalid scores.')
    return p


def review(y,p,k):
    """Expected positives reviewed, breaking boundary ties uniformly."""
    limit = np.partition(p,-k)[-k]
    above, tied = p>limit, p==limit
    return float(y[above].sum()+(k-above.sum())*y[tied].mean())


def run():
    x,y,xv,yv = matrices()
    k = round(len(yv)*0.10)
    lines = ['OLIST | 5B | Retrospective feature comparison only',
        '63,998 training orders. All 17 candidate values checked against raw inputs per order.',
        'May: 6,918 observed, 437 late. 22 unresolved excluded. No June-August approvals evaluated.',
        'Each + row adds only the named block(s) to Timing. Geography includes destination.',
        'Cart includes order counts, seller count, multiple-seller flag and monetary features.',
        'Catalog includes category scope, name, measurements and coverage flags.',
        'Train-only medians, scaling and one-hot encoding. Fixed logistic regression C=1.',
        'AP and AUC higher is better. Brier and log loss lower is better.',
        'Mean = mean predicted risk. Gap = mean minus observed rate, in percentage points.',
        '', 'Model                  AP       AUC      Brier   Log loss     Mean    Gap(pp)']
    ranking = ['', f'Illustrative review of the highest {k} scores among observed May orders (~10%).',
        'Expected late count uses random tie breaking. Lift is precision divided by prevalence.',
        'Model                Late found    Precision     Recall      Lift']
    for name,cols in [('Constant prior',())]+RUNS:
        p = predict(cols,x,y,xv) if cols else np.full(len(yv),y.mean())
        scores = a.metrics(yv,p)
        if name=='Timing':
            require(np.allclose(scores, REFERENCE, atol=2e-6, rtol=0),
                    'Timing metrics differ from the uploaded Stage 5A report. Stop for review.')
        lines.append(f'{name:<17}'+''.join(f'{v:10.6f}' for v in scores)
                     +f'{p.mean():9.3%}{100*(p.mean()-yv.mean()):10.3f}')
        hits = review(yv,p,k)
        ranking.append(f'{name:<17}{hits:13.2f}{hits/k:13.2%}{hits/yv.sum():11.2%}{hits/k/yv.mean():10.2f}x')
    lines += ranking+['','Historical availability of all 17 candidate fields remains unverified.',
        'Only eventually delivered orders qualify. Results are exploratory on one reused validation month.',
        'The 10% review capacity is illustrative. No threshold, deployment, model replacement or final test.',
        'PASS | Cohorts, feature parity and timing baseline verified. No model promoted.','']
    return '\n'.join(lines)


if __name__=='__main__':
    try:
        report = run()
        a.save(REPORT, report)
        print(report)
        print('Saved',REPORT)
    except (ValueError, TypeError, KeyError, OSError, csv.Error, InvalidOperation, ConvergenceWarning) as exc:
        sys.exit(f'FAIL | {exc} Ignore previous results and share this message.')
