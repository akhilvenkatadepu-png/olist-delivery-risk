"""Olist 4B. Save next to check_stage4a.py in scripts/ and run with Python 3.12.

Each CSV has order_id as a join key. Only BASE_COLUMNS are enabled for the first
model. Call baseline() on the same three inputs at scoring time. Candidates
require historical source evidence or an explicitly labelled sensitivity study.
"""
import csv
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

if __name__ == '__main__' and not Path(__file__).with_name('check_stage4a.py').is_file():
    sys.exit('Place this file in scripts/ beside check_stage4a.py.')
import check_stage4a as prior

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data' / 'processed' / 'stage4b'
REPORT = ROOT / 'reports' / 'stage4b_feature_report.txt'
BASE_COLUMNS = ('hour_sin', 'hour_cos', 'weekday_sin', 'weekday_cos', 'log1p_delay_hours')
CANDIDATES = (
    'customer_state', 'seller_geography_bucket', 'single_seller_state',
    'item_count', 'distinct_product_count', 'seller_count', 'multiple_sellers',
    'log1p_merchandise_brl', 'log1p_freight_brl', 'freight_share_of_total',
    'log1p_average_item_brl', 'category_scope', 'single_product_category',
    'log1p_weight_kg', 'log1p_volume_litres', 'weight_incomplete', 'volume_incomplete')
TABLES = {'baseline.csv': BASE_COLUMNS, 'candidates_only.csv': CANDIDATES,
          'outcomes.csv': ('order_approved_at', 'late_delivery')}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    x = float(value)
    require(math.isfinite(x) and x >= 0, 'Expected a finite nonnegative number.')
    return x


def baseline(hour, weekday, delay_hours):
    """Times are local Olist clock values. Monday is 1. Sunday is 7."""
    hour, weekday = int(hour), int(weekday)
    require(0 <= hour <= 23 and 1 <= weekday <= 7, 'Invalid clock value.')
    # Neighbouring hours (23 and 0) and days (Sun and Mon) stay close on a circle.
    h, d = math.tau * hour / 24, math.tau * (weekday - 1) / 7
    return (math.sin(h), math.cos(h), math.sin(d), math.cos(d),
            math.log1p(number(delay_hours)))


def physical(raw, flag):
    require(flag == ('f' if raw else 't'), 'Physical coverage flag disagrees with value.')
    if not raw:
        return '', 1
    x = number(raw)
    require(x > 0, 'Invalid physical measurement.')
    # Grams to kg or cubic centimetres to litres.
    return math.log1p(x / 1000), 0


def candidates(r):
    """Receives only checkout, location and catalog fields. No labels or timestamps."""
    items, products, sellers = (int(r[k]) for k in
                               ('item_count', 'distinct_product_count', 'seller_count'))
    require(1 <= products <= items and 1 <= sellers <= items, 'Invalid order counts.')
    dest, state, geo = (r[k].strip() for k in
                        ('customer_state', 'single_seller_state', 'seller_geography_bucket'))
    require(dest and geo in {'same_state', 'all_interstate', 'mixed'}, 'Unknown geography.')
    if sellers == 1:
        require(state and geo == ('same_state' if state == dest else 'all_interstate'),
                'Unexpected single-seller geography.')
    else:
        require(not state, 'Multiple sellers have a single-seller state.')
        state = '__MULTIPLE_SELLERS__'
    scope, category = r['category_scope'], r['single_product_category'].strip()
    require(scope in {'single_category', 'multi_category', 'missing_category',
                      'partial_category_coverage'} and
            (scope == 'single_category') == bool(category), 'Category and scope disagree.')
    # Keep mixed, partially covered and unnamed categories distinct.
    if not category:
        category = '__' + scope.upper() + '__'
    price, freight = number(r['total_merchandise_value']), number(r['total_freight_value'])
    require(price > 0 and math.isfinite(price + freight), 'Review order value.')
    require(math.isclose(price / items, number(r['average_item_value']), rel_tol=1e-9)
            and math.isclose(freight / price, number(r['freight_to_merchandise_ratio']),
                             rel_tol=1e-9, abs_tol=1e-12), 'Financial totals disagree.')
    weight, wm = physical(r['total_weight_g'], r['incomplete_weight_coverage'])
    volume, vm = physical(r['total_volume_cm3'], r['incomplete_dimension_coverage'])
    return (dest, geo, state, items, products, sellers, int(sellers > 1),
            math.log1p(price), math.log1p(freight), freight / (price + freight),
            math.log1p(price / items), scope, category, weight, volume, wm, vm)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def ensure_ignored(*paths):
    for path in paths:
        rel = path.relative_to(ROOT).as_posix()
        status = subprocess.run(['git', 'check-ignore', '-q', '--', rel], cwd=ROOT)
        require(status.returncode == 0, f'Git does not confirm {rel} is ignored. Check /data/.')


def generate(folder):
    source = prior.SOURCE
    fingerprint = digest(source)
    prior.audit(source)  # Recheck schema, distinct IDs, cutoff, outcome masking and split sizes.
    columns = {k for group, fields in prior.ROLES.items()
               if group.startswith('Conditional |') for k in fields}
    require(len(columns) == 16 and not columns.intersection(
        ('is_mature','late_delivery','order_id','promised_delivery_days')), 'Review 4A roles.')
    counts = Counter()
    scopes = Counter()
    with ExitStack() as stack:
        writers = {}
        for name, header in TABLES.items():
            handle = stack.enter_context((folder / name).open('w', newline='', encoding='utf-8'))
            writers[name] = csv.writer(handle)
            writers[name].writerow(('order_id', *header))
        f = stack.enter_context(source.open(encoding='utf-8-sig', newline=''))
        for i, row in enumerate(csv.DictReader(f, strict=True), 2):
            stamp = datetime.fromisoformat(row['order_approved_at'])
            if not prior.START <= stamp < prior.STOP or row['is_mature'] != 't':
                continue
            try:
                base = baseline(row['approval_hour'], row['approval_weekday'], row['approval_delay_hours'])
                extra = candidates({k: row[k] for k in columns})
                require(bool(row['seller_id']) == (int(row['seller_count']) == 1),
                        'Seller ID disagrees with seller count.')
            except (ValueError, OverflowError) as e:
                raise ValueError(f'Record {i}: {e}') from e
            key = row['order_id']
            writers['baseline.csv'].writerow((key, *base))
            writers['candidates_only.csv'].writerow((key, *extra))
            writers['outcomes.csv'].writerow((key, row['order_approved_at'], row['late_delivery']))
            counts['multi'] += int(row['seller_count']) > 1
            scopes[row['category_scope']] += 1
            counts['category_blank'] += not row['single_product_category']
            counts['weight_blank'] += not row['total_weight_g']
            counts['volume_blank'] += not row['total_volume_cm3']
            counts['both_blank'] += not row['total_weight_g'] and not row['total_volume_cm3']
    require(digest(source) == fingerprint, 'Input changed during execution.')
    expected = dict(multi=718, category_blank=1604, weight_blank=16, volume_blank=16)
    require(all(counts[k] == n for k,n in expected.items()), f'Stage 4A discrepancy: {dict(counts)}')
    # Read files back together. IDs are keys only, never inputs to a model.
    seen, late = set(), 0
    with ExitStack() as stack:
        readers = []
        for name, header in TABLES.items():
            f = stack.enter_context((folder / name).open(encoding='utf-8', newline=''))
            reader = csv.reader(f, strict=True)
            require(next(reader, []) == ['order_id', *header], 'Output header mismatch.')
            readers.append(reader)
        for b, c, y in zip(*readers, strict=True):
            require(len(b)==1+len(BASE_COLUMNS) and len(c)==1+len(CANDIDATES) and len(y)==3,
                    'Output width mismatch.')
            require(b[0] == c[0] == y[0] and b[0] and b[0] not in seen, 'Output keys disagree.')
            require(all(math.isfinite(float(x)) for x in b[1:]), 'Invalid timing input.')
            require(y[2] in ('0','1') and prior.START <= datetime.fromisoformat(y[1]) < prior.STOP,
                    'Output label or time mismatch.')
            seen.add(b[0])
            late += int(y[2])
    require((len(seen),late)==(63998,4891), 'Unexpected output counts.')
    manifest = dict(schema_version=1, source_sha256=fingerprint, join_key='order_id',
                    baseline_features=BASE_COLUMNS, disabled_candidates=CANDIDATES,
                    target='late_delivery', rows=len(seen), positives=late,
                    approval_start=prior.START.isoformat(), approval_end_exclusive=prior.STOP.isoformat(),
                    delivery_end_exclusive=prior.AS_OF.isoformat(),
                    sha256={k:digest(folder/k) for k in TABLES})
    (folder/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    return '\n'.join([
        'OLIST | Stage 4B | Training features only',
        f'{len(seen):,} unique aligned orders | {late:,} late | {len(seen)-late:,} on time',
        'Approvals through March 2018. Delivery before May 2018 per checked SQL and maturity flag.',
        '222 unresolved through March and 6,624 April approvals excluded.',
        'The cohort covers eligible, eventually delivered orders. No holdout inputs.',
        'Baseline inputs: ' + ', '.join(BASE_COLUMNS),
        'Clock cycles encode adjacent hours and weekdays. Delay uses log(1 + hours).',
        'Baseline assumes recorded purchase and approval times were available at approval.',
        'Disabled candidates: ' + ', '.join(CANDIDATES),
        'Checkout, seller, location and catalog snapshots need evidence before operational use.',
        'Freight share = freight / (merchandise + freight). No promised date used as a predictor.',
        f"Multiple sellers: {counts['multi']:,}. Every blank single-seller state checked.",
        f"Blank single-category names: {counts['category_blank']:,}. Scope breakdown follows.",
        *[f'  {k}: {v:,}' for k,v in sorted(scopes.items())],
        f"Missing weight: {counts['weight_blank']}. Missing volume: {counts['volume_blank']}. Both: {counts['both_blank']}.",
        'Physical blanks retained with indicators. No imputation, fitted encoding or model.',
        'Use order_id for one-to-one joins only. Outcomes and timestamps are separate.',
        'Source SHA256: '+fingerprint,
        'PASS | Stage 4B training files validated. Candidate inputs remain disabled.',''])


def main():
    try:
        require(ROOT == prior.ROOT, 'Place both scripts in the same scripts folder.')
        ensure_ignored(prior.SOURCE, *(OUT / n for n in (*TABLES, 'manifest.json')))
        OUT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=OUT.parent) as temp:
            folder = Path(temp)/'validated'
            folder.mkdir()
            report = generate(folder)
            if OUT.exists():
                # Reruns can reuse identical results but cannot overwrite differing data.
                require(all((OUT/p.name).is_file() and digest(OUT/p.name)==digest(p)
                            for p in folder.iterdir()), 'Existing stage4b files differ. Kept them unchanged.')
            else:
                folder.rename(OUT)
        tmp = REPORT.with_suffix('.tmp')
        tmp.write_text(report, encoding='utf-8')
        tmp.replace(REPORT)
        print(report, end='')
        print('Saved report:', REPORT)
        return 0
    except (ValueError, OSError, csv.Error, OverflowError) as e:
        print(f'FAIL | {e}\nIgnore any earlier report. Share this error message.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
