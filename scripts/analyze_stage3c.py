"""Olist Stage 3C.2. Python 3.12 standard library. Run from scripts/.
Reads only the Stage 3C.1 CSV, never queries PostgreSQL or sends data online.
Reports aggregates only. No prediction model is fitted or holdout data used.
"""
import csv
from collections import Counter, defaultdict
from datetime import datetime
from math import erfc, exp, log, sqrt
from pathlib import Path
from statistics import NormalDist
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'data' / 'interim' / 'statistical_training.csv'
REPORT = ROOT / 'reports' / 'stage3c_statistics.txt'
Z = NormalDist().inv_cdf(.975)
NAMES = ('All interstate / same state', 'Freight BRL 40+ / below 15',
         'Weight 10+ kg / below 1 kg', 'Customer RJ / SP',
         'Multiple sellers / single seller', 'Weekend / weekday')
WINDOWS = ('2018-05', '2018-04', '2018-03')  # approval month strictly before each
EXPECTED = [(70844,68277,4947), (64220,63998,4891), (57137,57099,3704)]
# Each row holds [late A, on-time A, late B, on-time B, pending A, pending B].
# A is the first group named. Intermediate groups do not enter the contrast.
def compare(a, b):
    return 0 if a else 1 if b else None


def wilson(k,n):
    if not n:
        return 'n/a'
    p = k/n
    d = 1 + Z**2/n
    c = (p + Z**2/(2*n))/d
    h = Z*sqrt(p*(1-p)/n + Z**2/(4*n*n))/d
    return f'{100*p:.3f}% [{100*(c-h):.3f}, {100*(c+h):.3f}]'


def metrics(cells):
    a,b,c,d = cells[:4]
    n,m = a+b,c+d
    if not n or not m:
        return 'n/a', 'n/a', None, None
    rr = odds = 'n/a'
    if a and c:
        se = sqrt(max(0, 1/a-1/n + 1/c-1/m))
        r = (a/n)/(c/m)
        rr = f'{r:.3f} [{r*exp(-Z*se):.3f}, {r*exp(Z*se):.3f}]'
    if min(a,b,c,d)>0:
        s = sqrt(1/a+1/b+1/c+1/d)
        o = a*d/(b*c)
        odds = f'{o:.3f} [{o*exp(-Z*s):.3f}, {o*exp(Z*s):.3f}]'
    # Pearson 2x2 without continuity correction, one degree of freedom.
    # Skip sparse tests instead of silently relying on the asymptotic p-value.
    if min(n,m)*min(a+c,b+d)/(n+m) < 5:
        return rr,odds,None,None
    x = (n+m)*(a*d-b*c)**2/(n*m*(a+c)*(b+d))
    return rr, odds, x, erfc(sqrt(x/2))


def holm(ps):
    adj = [None]*len(ps)
    floor = 0.
    for rank,i in enumerate(sorted(range(len(ps)), key=lambda j: 1 if ps[j] is None else ps[j])):
        if ps[i] is not None:
            floor = max(floor, min(1.,ps[i]*(len(ps)-rank)))
            adj[i] = floor
    return adj


def stratified(groups):
    # Mantel-Haenszel risk ratio, using strata with both comparison groups present.
    num = den = 0.
    used = strata = 0
    for a,b,c,d in groups.values():
        n,m = a+b,c+d
        if n and m:
            num += a*m/(n+m)
            den += c*n/(n+m)
            used += n+m
            strata += 1
    return f'{num/den:.3f}' if den else 'n/a', used, strata


def analyze(path):
    cells = [[[0]*6 for _ in NAMES] for _ in WINDOWS]
    strata = [[defaultdict(lambda: [0]*4) for _ in NAMES] for _ in WINDOWS]
    counts = [[0,0,0] for _ in WINDOWS]
    ids = set()
    state = Counter()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        header = reader.fieldnames or []
        if len(header)!=28 or len(set(header))!=28:
            raise ValueError('Expected 28 unique columns from the checked training export.')
        for index,r in enumerate(reader,2):
            def check(condition):
                if not condition:
                    raise ValueError(f'Invalid training record {index}. Recheck Stage 3C.1.')
            check(None not in r and None not in r.values())
            oid = r['order_id']
            check(oid and oid not in ids)
            ids.add(oid)
            t = datetime.fromisoformat(r['order_approved_at'])
            check(t.tzinfo is None and datetime(2016,9,15)<=t<datetime(2018,5,1))
            month = t.strftime('%Y-%m')
            check(month==r['approval_month'] and r['is_mature'] in ('t','f'))
            ready = r['is_mature']=='t'
            label = r['late_delivery']
            check(label in ('0','1') if ready else label=='')
            geo = r['seller_geography_bucket']
            check(geo in ('all_interstate','mixed','same_state'))
            state[geo] += 1
            cost = float(r['total_freight_value'])
            weight = r['total_weight_g']
            check((r['incomplete_weight_coverage']=='t' and not weight) or
                  (r['incomplete_weight_coverage']=='f' and weight and int(weight)>0))
            region = r['customer_state']
            sellers = int(r['seller_count'])
            check(sellers>0 and cost>=0 and region)
            groups = (compare(geo=='all_interstate',geo=='same_state'),
                      compare(cost>=40,cost<15),
                      compare(int(weight)>=10000,int(weight)<1000) if weight else None,
                      compare(region=='RJ',region=='SP'),
                      compare(sellers>1,sellers==1),
                      int(t.isoweekday()<6))
            for w,end in enumerate(WINDOWS):
                if month>=end:
                    continue
                counts[w][0] += 1
                counts[w][1] += ready
                counts[w][2] += label=='1'
                for j,side in enumerate(groups):
                    if side is None:
                        continue
                    row = cells[w][j]
                    if not ready:
                        row[4+side] += 1
                        continue
                    pos = 2*side + int(label=='0')
                    row[pos] += 1
                    # Geography is the exposure in comparison 1, so only adjust
                    # for approval month in that comparison.
                    key = month if j==0 else (month,geo)
                    strata[w][j][key][pos] += 1
    if [tuple(c) for c in counts]!=EXPECTED or state!=Counter(all_interstate=46441,same_state=24239,mixed=164):
        raise ValueError('Training cohort changed. Reconcile the input with the Stage 3B and 3C.1 reports.')
    if [r[:4] for r in cells[0]] != [
        [3939,40428,1007,22744],[575,5334,971,20966],[370,3529,2582,35263],
        [1250,7672,1226,26781],[12,798,4935,62532],[1056,14176,3891,49154]]:
        raise ValueError('At least one comparison differs from the verified Stage 3B counts.')

    lines = ['OLIST   /   STAGE 3C.2   /   EXPLORATORY TRAINING ANALYSIS',
             'Approval start 2016-09-15. All windows use deliveries recorded before 2018-05-01.',
             'Only retrospectively eligible orders are represented. Pending outcomes stay blank.',
             'The windows overlap. Shortening the window also changes the calendar mix.',
             '', 'TRAINING WINDOWS',
             'Approval before | Eligible | Mature | Pending | Late | Mature rate [95% Wilson CI] | All-eligible bounds']
    for end,(n,m,k) in zip(WINDOWS,counts):
        lines.append(f'{end}-01 | {n} | {m} | {n-m} | {k} | {wilson(k,m)} | {100*k/n:.3f}% to {100*(k+n-m)/n:.3f}%')
    stats = [metrics(r) for r in cells[0]]
    adjusted = holm([r[-1] for r in stats])
    lines += ['', 'SIX EXPLORATORY COMPARISONS   /   THROUGH APRIL',
              'A is the first group, B is the reference. Rates use observed outcomes only.',
              'RR is the risk ratio and OR is the odds ratio. Intervals are nominal 95% log intervals.',
              'Pearson chi-square uses 1 df. Holm adjusts within these six comparisons only.',
              'Comparisons were chosen after EDA. Intervals and tests assume independent orders.',
              'Shared buyers, sellers and dates can make these intervals too narrow.',
              'Bounds assign every pending order first on time, then late. These are not confidence intervals.']
    for j,name in enumerate(NAMES):
        a,b,c,d,u,v = cells[0][j]
        n,m = a+b,c+d
        rr,odds,x,p = stats[j]
        lines += ['',name, f'A {a}/{n} late, {wilson(a,n)}. B {c}/{m} late, {wilson(c,m)}.',
                  f'Difference {100*(a/n-c/m):+.3f} percentage points. RR {rr}. OR {odds}.',
                  f'Chi-square {x:.4f}, p {p:.5g}, Holm p {adjusted[j]:.5g}.' if p is not None else 'Sparse table. Test skipped.',
                  f'A pending {u}/{n+u}, rate bounds {100*a/(n+u):.3f}% to {100*(a+u)/(n+u):.3f}%.',
                  f'B pending {v}/{m+v}, rate bounds {100*c/(m+v):.3f}% to {100*(c+v)/(m+v):.3f}%.']
    lines += ['', 'SENSITIVITY TO MONTH AND SHIPPING GEOGRAPHY',
              'Mantel-Haenszel RR compares within approval month for interstate vs same state.',
              'Other contrasts compare within month and seller geography. Shared strata have both groups.',
              'Compare both ratios on shared strata to distinguish adjustment from a change of sample.',
              'These are descriptive estimates. Residual confounding and selection bias may remain.',
              'Contrast | Approval before | Late A / total | Late B / total | Crude RR [95% CI] | Shared n | Shared strata | Shared crude RR | MH RR']
    for j,name in enumerate(NAMES):
        for w,end in enumerate(WINDOWS):
            a,b,c,d = cells[w][j][:4]
            groups = strata[w][j]
            mh,used,k = stratified(groups)
            common = [r for r in groups.values() if sum(r[:2]) and sum(r[2:])]
            shared = [sum(col) for col in zip(*common)] if common else [0]*4
            lines.append(f'{name} | {end}-01 | {a}/{a+b} | {c}/{c+d} | {metrics([a,b,c,d])[0]} | {used} | {k} | {metrics(shared)[0].split()[0]} | {mh}')
    lines += ['', 'PASS - cohort and contrast counts reconciled. No validation or test approvals included.']
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    try:
        text = analyze(SOURCE)
        REPORT.parent.mkdir(exist_ok=True,parents=True)
        REPORT.write_text(text, encoding='utf-8')
    except (ValueError, OSError, csv.Error, KeyError) as exc:
        sys.exit(f'STOP - {exc} Ignore any previous report.')
    print('PASS - reports/stage3c_statistics.txt saved')
