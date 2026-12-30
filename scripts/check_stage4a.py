"""Olist 4A | run from scripts/ with Python 3.12. No packages or database needed.

Audit the checked Stage 3C.1 export and declare explicit feature roles.
No training or holdout data retrieval. This cannot verify historical snapshots.
"""
from collections import Counter
import csv
from datetime import datetime
from math import isfinite
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'data' / 'interim' / 'statistical_training.csv'
REPORT = ROOT / 'reports' / 'stage4a_feature_audit.txt'
START, STOP, AS_OF = datetime(2016,9,15), datetime(2018,4,1), datetime(2018,5,1)
# Use a positive list. Never build X by simply dropping the label from the CSV.
BASELINE = ('approval_weekday', 'approval_hour', 'approval_delay_hours')
ROLES = {
    'Baseline | approval clock and time since purchase': BASELINE,
    'Conditional | require original checkout cart, seller assignment and quoted prices': (
        'item_count', 'distinct_product_count', 'seller_count', 'total_merchandise_value',
        'total_freight_value', 'freight_to_merchandise_ratio', 'average_item_value'),
    'Conditional | require order-time destination and seller state snapshots': (
        'customer_state', 'single_seller_state', 'seller_geography_bucket'),
    'Conditional | require order-time catalog values and missingness': (
        'category_scope', 'single_product_category', 'total_weight_g', 'total_volume_cm3',
        'incomplete_weight_coverage', 'incomplete_dimension_coverage'),
    'Hold | require evidence that this was the original promise at approval': (
        'promised_delivery_days',),
    'Grouping or joins only | exclude raw IDs': ('order_id', 'customer_unique_id', 'seller_id'),
    'Chronology and diagnostics only | keep absolute dates out of the first model': (
        'order_approved_at', 'approval_month', 'approval_year'),
    'Cohort filter only | derived from a future delivery': ('is_mature',),
    'Target only | observed delivery after the promised calendar day': ('late_delivery',)
}
FIELDS = [name for group in ROLES.values() for name in group]
EXPECTED = {'training_late':4891, 'training_on_time':59107, 'pending_through_march':222,
            'april_delivered':4279, 'april_pending':2345}


def audit(source):
    if len(set(FIELDS)) != len(FIELDS) or len(FIELDS) != 28:
        raise ValueError('The feature role definitions must cover 28 distinct fields.')
    seen, totals, blanks = set(), Counter(), Counter()
    with source.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        if Counter(reader.fieldnames or []) != Counter(FIELDS):
            raise ValueError('Unexpected, duplicate or missing column. Use the checked 28-field export.')
        for line, row in enumerate(reader, 2):
            if None in row or None in row.values():
                raise ValueError(f'Wrong field count at record {line}.')
            key = row['order_id'].strip()
            if not key or key in seen:
                raise ValueError(f'Blank or repeated order ID at record {line}.')
            seen.add(key)
            try:
                stamp = datetime.fromisoformat(row['order_approved_at'])
            except ValueError:
                raise ValueError(f'Invalid approval timestamp at record {line}.') from None
            if stamp.tzinfo is not None or not START <= stamp < AS_OF:
                raise ValueError(f'Approval outside the checked training export at record {line}.')
            flag, y = row['is_mature'], row['late_delivery']
            if not ((flag == 't' and y in ('0','1')) or (flag == 'f' and y == '')):
                raise ValueError(f'Label and maturity disagree at record {line}.')
            if stamp >= STOP:
                totals['april_delivered' if flag == 't' else 'april_pending'] += 1
                continue
            if flag == 'f':
                totals['pending_through_march'] += 1
                continue
            if (row['approval_weekday'] != str(stamp.isoweekday())
                    or row['approval_hour'] != str(stamp.hour)
                    or row['approval_month'] != stamp.strftime('%Y-%m')
                    or row['approval_year'] != str(stamp.year)):
                raise ValueError(f'Approval calendar fields disagree at record {line}.')
            try:
                delay = float(row['approval_delay_hours'])
            except ValueError:
                raise ValueError(f'Invalid approval delay at record {line}.') from None
            if not isfinite(delay) or delay < 0:
                raise ValueError(f'Negative or nonfinite approval delay at record {line}. Review source timestamps.')
            totals['training_late' if y == '1' else 'training_on_time'] += 1
            blanks.update(k for k,v in row.items() if not v.strip())
    if totals != Counter(EXPECTED):
        raise ValueError(f'Counts differ from Stage 3C.2. Observed {dict(totals)}. Expected {EXPECTED}.')
    size = totals['training_late'] + totals['training_on_time']
    lines = ['OLIST | STAGE 4A | Feature audit', f'{len(seen):,} distinct orders in the checked export.',
             'Approvals from 2016-09-15 through 2018-03-31. Deliveries before 2018-05-01.',
             f"{size:,} training rows | {totals['training_late']:,} late | {totals['training_on_time']:,} on time",
             f"Excluded {totals['pending_through_march']:,} unresolved orders and all April approvals.",
             '', 'Field roles and blank counts in the training rows']
    for description, names in ROLES.items():
        lines.append('\n' + description)
        lines.extend(f'  {name:<34} {blanks[name]:>6,} blank' for name in names)
    lines += ['', 'Limits and rules for the first model',
              'This export represents eligible, eventually delivered orders. It excludes cancellations.',
              'The CSV omits delivery timestamps. The cutoff depends on 09_training_checked.sql.',
              'Baseline assumes the recorded purchase and approval times are available at approval.',
              'Conditional fields remain off by default. The CSV cannot prove source version history.',
              'Never use status, handoff, actual delivery, timing flags or reviews as predictors.',
              'Fit transformations on training rows only. Keep all validation and test data separate.',
              'PASS | Stage 4A schema, cohort and baseline input checks. No model fitted.']
    return '\n'.join(lines) + '\n'


def main():
    try:
        result = audit(SOURCE)
        REPORT.parent.mkdir(exist_ok=True)
        tmp = REPORT.with_suffix('.txt.tmp')
        tmp.write_text(result, encoding='utf-8')
        tmp.replace(REPORT)
    except (ValueError, csv.Error, OSError) as exc:
        print(f'FAIL | {exc}\nNo new report saved. Ignore any older report.', file=sys.stderr)
        return 1
    print(result, end='')
    print('Saved', REPORT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
