"""Olist Stage 3C.1. Python 3.12 standard library, local Git and PostgreSQL 18.
Save in scripts/ and put 09_training_checked.sql in sql/. No credentials in code.
Run interactively. psql reads a password from the console when required.
"""
import csv
import os
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / 'sql' / '09_training_checked.sql'
FINAL = ROOT / 'data' / 'interim' / 'statistical_training.csv'
REPORT = ROOT / 'reports' / 'stage3c_export_validation.txt'
PSQL = r'C:\Program Files\PostgreSQL\18\bin\psql.exe' if os.name == 'nt' else 'psql'
DB = ['-h', 'localhost', '-p', '5432', '-U', 'olist_dev', '-d', 'olist_delivery_risk']
COLUMNS = """order_id customer_unique_id seller_id order_approved_at is_mature
late_delivery approval_month approval_year customer_state single_seller_state
seller_count seller_geography_bucket item_count distinct_product_count
total_merchandise_value total_freight_value freight_to_merchandise_ratio
average_item_value category_scope single_product_category total_weight_g
total_volume_cm3 incomplete_weight_coverage incomplete_dimension_coverage
promised_delivery_days approval_delay_hours approval_weekday approval_hour""".split()
GEO = {'same_state', 'all_interstate', 'mixed', 'unknown', 'no_items'}
SCOPES = {'single_category', 'missing_category', 'partial_category_coverage',
          'multi_category', 'no_items'}
START = datetime(2016, 9, 15)
END = datetime(2018, 5, 1)
MARCH = datetime(2018, 3, 1)
APRIL = datetime(2018, 4, 1)


def verify_ignore():
    """Check effective rules. A substring match can miss exceptions or tracked files."""
    rel = FINAL.relative_to(ROOT).as_posix()
    tracked = subprocess.run(['git', 'ls-files', '--', rel], cwd=ROOT,
                             stdout=subprocess.PIPE, check=True)
    if tracked.stdout.strip():
        raise ValueError('The training CSV is already tracked by Git. Export stopped.')
    if subprocess.run(['git', 'check-ignore', '-q', '--', rel], cwd=ROOT).returncode:
        raise ValueError('Git does not confirm the CSV is ignored. Check /data/ in .gitignore.')


def export(handle):
    query = SQL.read_text(encoding='utf-8-sig').strip()
    if not query.endswith(';') or ';' in query[:-1]:
        raise ValueError('Expected the checked single-statement SQL file.')
    # Use a direct SQL COPY stream, preserving SQL comments and quoted text.
    copy = ("COPY (\n" + query[:-1] +
            "\n) TO STDOUT WITH (FORMAT CSV, HEADER TRUE, FORCE_QUOTE *, ENCODING 'UTF8')")
    cmd = [PSQL, '-X', '-q', '-v', 'ON_ERROR_STOP=1', '--single-transaction', *DB,
           '-c', 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY',
           '-c', "SET LOCAL DateStyle = 'ISO, YMD'", '-c', copy]
    result = subprocess.run(cmd, cwd=ROOT, stdout=handle,
                            env={**os.environ, 'PGCLIENTENCODING': 'UTF8'})
    if result.returncode:
        raise RuntimeError(f'psql returned {result.returncode}. See the first terminal error.')


def validate(path):
    totals, missing, geo, ids = Counter(), Counter(), Counter(), set()
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, strict=True)
        if next(reader, []) != COLUMNS:
            raise ValueError('Header mismatch. Expected exactly the 28 approved columns in order.')
        for i, fields in enumerate(reader, 2):
            if len(fields) != len(COLUMNS):
                raise ValueError(f'Unexpected number of fields in record {i}.')
            row = dict(zip(COLUMNS, fields))
            missing.update(k for k, v in row.items() if not v)
            totals['rows'] += 1
            if row['order_id']:
                ids.add(row['order_id'])
            try:
                approved = datetime.fromisoformat(row['order_approved_at'])
                sellers, items, products = (int(row[k]) for k in
                    ('seller_count', 'item_count', 'distinct_product_count'))
                for key, flag in [('total_weight_g', 'incomplete_weight_coverage'),
                                  ('total_volume_cm3', 'incomplete_dimension_coverage')]:
                    val = row[key]
                    invalid = (val and (not Decimal(val).is_finite() or Decimal(val) <= 0))
                    if invalid or row[flag] != ('f' if val else 't'):
                        totals['physical'] += 1
            except (ValueError, InvalidOperation) as err:
                raise ValueError(f'Invalid date or numeric field in record {i}.') from err
            if approved.tzinfo is not None:
                raise ValueError(f'Unexpected time zone in record {i}.')
            totals['early'] += approved < START
            totals['future'] += approved >= END
            totals['date_errors'] += (
                row['approval_month'] != approved.strftime('%Y-%m')
                or row['approval_year'] != str(approved.year)
                or row['approval_hour'] != str(approved.hour)
                or row['approval_weekday'] != str(approved.isoweekday()))
            target = row['late_delivery']
            if row['is_mature'] == 't':
                totals['mature'] += 1
                totals['late'] += target == '1'
                totals['ontime'] += target == '0'
                totals['bad_label'] += target not in {'0', '1'}
                totals['before_april'] += approved < APRIL
                totals['before_march'] += approved < MARCH
            elif row['is_mature'] == 'f':
                totals['pending'] += 1
                totals['leaks'] += target != ''
                totals['pending_april'] += APRIL <= approved < END
            else:
                totals['bad_maturity'] += 1
            group = row['seller_geography_bucket']
            if group in GEO:
                geo[group] += 1
            seller, state, customer = row['seller_id'], row['single_seller_state'], row['customer_state']
            bad_geo = (group not in GEO or (group == 'no_items') != (items == 0)
                       or (group == 'mixed' and sellers < 2)
                       or (not customer and items > 0 and group != 'unknown'))
            if sellers == 1:
                expected = ('unknown' if not state or not customer else
                            'same_state' if state == customer else 'all_interstate')
                bad_geo |= group != expected or not seller
            else:
                bad_geo |= bool(seller or state)
            totals['bad_geo'] += bad_geo
            scope = row['category_scope']
            totals['bad_category'] += (scope not in SCOPES or (scope == 'no_items') != (items == 0)
                 or (scope == 'single_category') != bool(row['single_product_category']))
            totals['bad_counts'] += not ((items == sellers == products == 0) or
                                         (1 <= sellers <= items and 1 <= products <= items))

    checks = [
        ('Rows', totals['rows'], 70844),
        ('Distinct nonempty order IDs', len(ids), 70844),
        ('Mature orders', totals['mature'], 68277),
        ('Pending orders', totals['pending'], 2567),
        ('Late mature orders', totals['late'], 4947),
        ('On-time mature orders', totals['ontime'], 63330),
        ('Pending targets exposed', totals['leaks'], 0),
        ('Invalid mature labels', totals['bad_label'], 0),
        ('Approvals at or after May 1', totals['future'], 0),
        ('Approvals before September 15, 2016', totals['early'], 0),
        ('Exact approved schema', len(COLUMNS), 28),
        ('Mature before April', totals['before_april'], 63998),
        ('Mature before March', totals['before_march'], 57099),
        ('Pending in April', totals['pending_april'], 2345),
        ('Invalid seller or geography fields', totals['bad_geo'], 0),
        ('Invalid maturity flags', totals['bad_maturity'], 0),
        ('Inconsistent date fields', totals['date_errors'], 0),
        ('Inconsistent category fields', totals['bad_category'], 0),
        ('Inconsistent physical measurements', totals['physical'], 0),
        ('Inconsistent item counts', totals['bad_counts'], 0),
        ('Missing customer identifiers', missing['customer_unique_id'], 0),
    ]
    report = ['Check | observed | expected | result']
    report.extend(f"{label} | {a} | {b} | {'PASS' if a == b else 'FAIL'}" for label,a,b in checks)
    report.extend(['', 'Seller geography across training approvals'])
    report.extend(f'{k} | {geo[k]}' for k in sorted(GEO))
    report.extend(['', 'Missing values by column (blank CSV fields)'])
    report.extend(f'{k} | {missing[k]}' for k in COLUMNS)
    passed = sum(a == b for _,a,b in checks)
    report.append(f'\nValidation checks passed {passed}/{len(checks)}')
    return passed == len(checks), report


def main():
    lines = ['Olist Stage 3C.1 training export', datetime.now().isoformat(timespec='seconds')]
    tmp = None
    success = False
    try:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        FINAL.parent.mkdir(parents=True, exist_ok=True)
        verify_ignore()
        lines.extend(['Git confirmed the output is ignored and untracked.', ''])
        print('Exporting from local PostgreSQL as olist_dev ...', flush=True)
        with tempfile.NamedTemporaryFile(dir=FINAL.parent, prefix='.training-', suffix='.tmp',
                                         delete=False) as handle:
            tmp = Path(handle.name)
            export(handle)
        ok, results = validate(tmp)
        lines.extend(results)
        if not ok:
            raise ValueError('Validation rejected the export. Inspect the FAIL rows in the report.')
        os.replace(tmp, FINAL)
        success = True
    except (OSError, ValueError, RuntimeError, csv.Error, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        lines.append(f'Export stopped. {exc or "Interrupted"}')
        print(lines[-1], file=sys.stderr)
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                lines.append('Temporary CSV cleanup failed. Inspect data/interim locally.')
    lines.append('OVERALL PASS - statistical_training.csv saved' if success
                 else 'OVERALL FAIL - no replacement CSV published')
    try:
        REPORT.write_text('\n'.join(lines)+'\n', encoding='utf-8')
    except OSError as exc:
        print(lines[-1], file=sys.stderr)
        print(f'Could not write validation report. {exc}', file=sys.stderr)
        return 1
    print(lines[-1])
    print('Report: reports/stage3c_export_validation.txt')
    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())
