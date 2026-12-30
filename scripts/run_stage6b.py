"""Stage 6B: decompose the post-test failure. Save beside run_stage6a.py.
Aggregate diagnostics only. Never trains, adjusts scores or changes the holdout.
"""
from datetime import datetime
import csv
import sys
try:
    import run_stage6a as s
    import numpy as np
except ImportError as exc:
    sys.exit(f'Use the project environment and keep earlier scripts in scripts/. {exc}')

g, f, require = s.g, s.f, s.require
REPORT = s.a.ROOT/'reports'/'stage6b_overlap.txt'
BANDS = ('0-7d','8-14d','15-21d','22+d')
ROUTES = ('same_state','all_interstate','mixed')
CHECK = {'Refit':(77754,77754,5837,137), '2018-07':(6021,6003,175,202),
         '2018-08':(6495,6495,406,1278)}


def dataset(name,x,y,ids,cutoff,spec):
    time,due,trip,day = s.enrich(name, ids, y, cutoff)
    require(np.allclose(time,x[:,:5].astype(float)), 'Clock mismatch.')
    require((due>=0).all() and set(x[:,6])<=set(ROUTES),'Unexpected promise or route.')
    p = s.freeze.predict(spec,x)
    w = None if name=='Refit' else g.allocation(p,g.CAPACITY[name])
    d = dict(name=name, known=y>=0, late=y==1, n=len(y), score=p, weight=w, due=due,
             band=np.digitize(due,[8,15,22]), trip=trip, day=day,
             route=x[:,6], sp=x[:,5]=='SP')
    require((len(y),int((y>=0).sum()),int((y==1).sum()),int((due<=7).sum()))==CHECK[name],
            f'{name} counts differ from Stage 6A.')
    return d


def summarize(d,label,mask):
    observed=mask & d['known']
    n=int(mask.sum())
    size=int(observed.sum())
    hits=int((mask & d['late']).sum())
    row=f'{label:<27} {n:6d} {size:6d} {hits:5d}'
    if size:
        row+=f" {hits/size:7.2%} {d['score'][observed].mean():7.2%} {np.median(d['due'][observed]):5.1f} {np.median(d['trip'][observed]):5.1f}"
    else:
        row+='      --      --    --    --'
    if d['weight'] is not None:
        w=d['weight']
        row+=f" {w[mask].sum():7.1f} {hits-w[mask & d['late']].sum():7.1f}"
    return row


def breakdown(d):
    w=d['weight']
    title='Group                        Total  Known  Late    Rate   Score   Due  Trip'
    if w is not None:
        title+='   Queue    Miss'
    out=['', '=== '+d['name']+' ===', 'Route and promise, mutually exclusive cells',title]
    masks=[]
    for route in ROUTES:
        for code,band in enumerate(BANDS):
            mask=(d['route']==route)&(d['band']==code)
            masks.append(mask)
            out.append(summarize(d,route+' '+band,mask))
    require(np.all(np.sum(masks,axis=0)==1),'Route-by-promise cells do not partition orders.')
    if w is None:
        return out
    out+=['','Distinct combinations. SP means state of destination. Other routes include mixed.',title]
    same=d['route']=='same_state'
    short=d['due']<=7
    cells=[]
    for r in [True,False]:
        for sp in [True,False]:
            for h in [True,False]:
                mask=(same==r)&(d['sp']==sp)&(short==h)
                label=('Same' if r else 'Other')+' / '+('SP' if sp else 'non-SP')+' / '+('0-7d' if h else '8+d')
                out.append(summarize(d,label,mask))
                cells.append(mask)
    require(np.all(np.sum(cells,axis=0)==1),'Overlap table double counts orders.')
    misses=(1-w)*d['late']
    union=same|short|d['sp']
    out+=[f"All known misses: {misses.sum():.1f}",
          f"Same state AND SP AND 0-7 days: {misses[same & d['sp'] & short].sum():.1f} misses",
          f"At least one of those attributes: {misses[union].sum():.1f} misses",
          f"Outside all three: {misses[~union].sum():.1f} misses",
          '', 'Short promises by approval day within month',title]
    for lo,hi in [(1,7),(8,14),(15,21),(22,31)]:
        week=(d['day']>=lo)&(d['day']<=hi)
        for h in [True,False]:
            out.append(summarize(d,f"Days {lo}-{hi}, "+('0-7d' if h else '8+d'),week&(short==h)))
    return out


def comparison(d):
    """Symmetric two-factor decomposition conditional on common nonempty cells.
    No imputation of rates in absent cells. Both route populations renormalized.
    """
    out=['',d['name']+' | same-state minus interstate late rate, observed labels only']
    rates=[]; sizes=[]
    for route in ROUTES[:2]:
        masks=[(d['route']==route)&d['known']&(d['band']==i) for i in range(4)]
        sizes.append([m.sum() for m in masks])
        rates.append([d['late'][m].mean() if m.any() else np.nan for m in masks])
    n=np.array(sizes)
    r=np.array(rates)
    common=(n>0).all(axis=0)
    if not common.any():
        return out+['No overlapping bands. Decomposition unavailable.']
    nc,rc=n[:,common],r[:,common]
    share=nc/nc.sum(axis=1,keepdims=True)
    raw=np.nansum(n*r,axis=1)/n.sum(axis=1)
    gap=np.sum(share[0]*rc[0]-share[1]*rc[1])
    mix=np.sum((share[0]-share[1])*rc.mean(axis=0))
    within=np.sum(share.mean(axis=0)*(rc[0]-rc[1]))
    require(np.isclose(gap,mix+within,atol=1e-12),'Decomposition failed.')
    out += [f'All bands: same {raw[0]:.2%}, interstate {raw[1]:.2%}, difference {100*(raw[0]-raw[1]):+.3f} pp',
            'Shared bands: '+', '.join(v for v,ok in zip(BANDS,common) if ok),
            f'Coverage: same {nc[0].sum()}/{n[0].sum()}, interstate {nc[1].sum()}/{n[1].sum()}',
            f'Shared-band gap {100*gap:+.3f} pp = promise mix {100*mix:+.3f} pp + within-band rates {100*within:+.3f} pp']
    if (nc<30).any():
        out.append('Caution: at least one shared cell has fewer than 30 observed orders.')
    return out


def run():
    saved=g.load_frozen()
    original=g.REPORT.read_text(encoding='utf-8-sig')
    require(g.evaluate(saved)==original,'Frozen evaluation differs from the saved Stage 5G report.')
    print('Stage 5G reproduced. Checking group intersections...',flush=True)
    spec=saved['models']['Geo']
    customers,clock,labels,_=s.freeze.training_rows()
    geo=s.freeze.geography(customers)
    ids=sorted(labels)
    x=np.asarray([clock[k]+geo[k] for k in ids],dtype=object)
    y=np.array([labels[k] for k in ids])
    periods=[dataset('Refit',x,y,ids,s.a.JUL,spec)]
    groups=s.holdout_keys(saved['plan'])
    for month,x,y in g.test_rows(saved['plan']):
        cutoff=datetime.fromisoformat(saved['plan']['test_months'][month]['delivery_end_exclusive'])
        periods.append(dataset(month,x,y,sorted(groups[month]),cutoff,spec))
    lines=['OLIST | Stage 6B | Post-test route and promise diagnosis',
           'Original model rejected for operational prioritization. No tuning or alternative policy tested.',
           'Orders eventually delivered only. Historical training rates are in-sample references.',
           'Positive gap means same-state orders had higher late rates. pp = percentage points.',
           'Mix uses differences in promise-band shares times average band rates across the two routes.',
           'Within uses differences in band rates times average band shares. Mixed routes excluded here.',
           'This is descriptive arithmetic. Groups still differ within broad bands. No causal attribution.',
           'The recorded promise is a diagnostic variable only. Its original version at approval is unknown.']
    for d in periods:
        lines+=comparison(d)
    lines+=['','Table guide: Total includes pending. Rate, score and medians use known outcomes.',
            'Due and Trip are median days from approval to promise and to actual delivery.',
            'Queue = expected review count. Miss = known late outside review. Fractional ties allowed.',
            'Each separate table has a different breakdown. Never sum across tables.']
    for d in periods:
        lines+=breakdown(d)
    require(f.digest(s.freeze.MODEL)==g.MODEL_SHA and g.REPORT.read_text(encoding='utf-8-sig')==original,
            'Frozen inputs changed.')
    lines+=['','PASS | Queue inputs reconciled. Groups partitioned. No new test or model changes.','']
    s.a.save(REPORT,'\n'.join(lines))
    print('Saved', REPORT)


if __name__=='__main__':
    try:
        run()
    except (OSError,ValueError,TypeError,KeyError,csv.Error) as exc:
        sys.exit(f'FAIL | {exc} Ignore earlier diagnostic output and share this error.')
