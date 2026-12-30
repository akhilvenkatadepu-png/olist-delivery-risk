"""One-time local Olist import. Put in scripts/ and run with Python 3.12.

Requires the Stage 1 JSON, original CSVs and the three reviewed SQL scripts.
No extra packages. psql handles the password prompt. No data is sent online.
"""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SQL_FILES = ("01_create_raw_tables.sql", "02_load_raw_data.sql", "03_validate_raw_data.sql")
TRANSLATION = "product_category_name_translation.csv"

# Keep the checks in the same psql transaction as the import.
CHECKS = """
DO $checks$
DECLARE
    m record;
    x record;
BEGIN
    -- Compare like with like. Only delivered orders with both dates and approval.
    WITH eligible AS (
        SELECT order_approved_at AS approval, order_delivered_carrier_date AS handoff,
               order_delivered_customer_date AS actual, order_estimated_delivery_date AS due
        FROM raw.orders
        WHERE order_status = 'delivered' AND order_approved_at IS NOT NULL
          AND order_delivered_customer_date IS NOT NULL AND order_estimated_delivery_date IS NOT NULL
    )
    SELECT count(*) AS n,
           count(*) FILTER (WHERE actual::date > due) AS late,
           count(*) FILTER (WHERE handoff <= approval) AS early_handoff,
           count(*) FILTER (WHERE actual <= approval) AS early_delivery,
           count(*) FILTER (WHERE actual < handoff) AS reversed,
           count(*) FILTER (WHERE due < approval::date) AS early_promise,
           count(*) FILTER (WHERE handoff IS NULL) AS missing_handoff,
           count(*) FILTER (WHERE handoff <= approval OR actual <= approval OR actual < handoff
                               OR due < approval::date OR handoff IS NULL) AS flagged
    INTO m FROM eligible;

    FOR x IN SELECT * FROM (VALUES
        ('Comparable with approval', m.n, 96456),
        ('Late with approval', m.late, 6534),
        ('Handoff at/before approval', m.early_handoff, 1350),
        ('Delivery at/before approval', m.early_delivery, 61),
        ('Delivery before handoff', m.reversed, 23),
        ('Promise day before approval day', m.early_promise, 4),
        ('Missing handoff with approval', m.missing_handoff, 1),
        ('Missing approvals overall', (SELECT count(*) FROM raw.orders WHERE order_approved_at IS NULL), 160),
        ('Distinct review IDs', (SELECT count(DISTINCT review_id) FROM raw.order_reviews), 98410),
        ('Distinct ZIP prefixes', (SELECT count(DISTINCT geolocation_zip_code_prefix) FROM raw.geolocation), 19015),
        ('orders missing customer_id reference', (SELECT count(*) FROM raw.orders a
            WHERE NOT EXISTS (SELECT FROM raw.customers b WHERE b.customer_id=a.customer_id)), 0),
        ('order_items missing order_id reference', (SELECT count(*) FROM raw.order_items a
            WHERE NOT EXISTS (SELECT FROM raw.orders b WHERE b.order_id=a.order_id)), 0),
        ('order_items missing product_id reference', (SELECT count(*) FROM raw.order_items a
            WHERE NOT EXISTS (SELECT FROM raw.products b WHERE b.product_id=a.product_id)), 0),
        ('order_items missing seller_id reference', (SELECT count(*) FROM raw.order_items a
            WHERE NOT EXISTS (SELECT FROM raw.sellers b WHERE b.seller_id=a.seller_id)), 0),
        ('order_payments missing order_id reference', (SELECT count(*) FROM raw.order_payments a
            WHERE NOT EXISTS (SELECT FROM raw.orders b WHERE b.order_id=a.order_id)), 0),
        ('order_reviews missing order_id reference', (SELECT count(*) FROM raw.order_reviews a
            WHERE NOT EXISTS (SELECT FROM raw.orders b WHERE b.order_id=a.order_id)), 0),
        ('Products without translation', (SELECT count(*) FROM raw.products p WHERE p.product_category_name IS NOT NULL
            AND NOT EXISTS (SELECT FROM raw.category_translation t WHERE t.product_category_name=p.product_category_name)), 13),
        ('Customers without ZIP match', (SELECT count(*) FROM raw.customers c WHERE NOT EXISTS
            (SELECT FROM raw.geolocation g WHERE g.geolocation_zip_code_prefix=c.customer_zip_code_prefix)), 278),
        ('Sellers without ZIP match', (SELECT count(*) FROM raw.sellers s WHERE NOT EXISTS
            (SELECT FROM raw.geolocation g WHERE g.geolocation_zip_code_prefix=s.seller_zip_code_prefix)), 7)
    ) AS checks(label, observed, expected)
    LOOP
        IF x.observed IS DISTINCT FROM x.expected THEN
            RAISE EXCEPTION '% expected %, found %', x.label, x.expected, x.observed;
        END IF;
    END LOOP;

    -- Reject duplicate or missing candidate keys without changing any raw rows.
    IF EXISTS (SELECT FROM raw.orders GROUP BY order_id HAVING order_id IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.customers GROUP BY customer_id HAVING customer_id IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.products GROUP BY product_id HAVING product_id IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.sellers GROUP BY seller_id HAVING seller_id IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.category_translation GROUP BY product_category_name
                  HAVING product_category_name IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.order_items GROUP BY order_id, order_item_id
                  HAVING order_id IS NULL OR order_item_id IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.order_payments GROUP BY order_id, payment_sequential
                  HAVING order_id IS NULL OR payment_sequential IS NULL OR count(*) > 1)
       OR EXISTS (SELECT FROM raw.order_reviews GROUP BY review_id, order_id
                  HAVING review_id IS NULL OR order_id IS NULL OR count(*) > 1) THEN
        RAISE EXCEPTION 'Missing or repeated candidate key. Inspect the key reports above.';
    END IF;
    RAISE NOTICE 'Late among comparable orders with approval: % / % (% percent).',
        m.late, m.n, round(100.0 * m.late / m.n, 3);
    RAISE NOTICE 'Orders with one or more of the five timing flags: %. All retained.', m.flagged;
END
$checks$;
"""


def preflight():
    for file in SQL_FILES:
        if not (ROOT / "sql" / file).is_file():
            raise ValueError(f"Missing sql/{file}")
    report = ROOT / "reports" / "data_quality_summary.json"
    datasets = json.loads(report.read_text(encoding="utf-8-sig"))["datasets"]
    headers = {item["filename"]: item["columns"] for item in datasets}
    if len(headers) != 9 or headers.get(TRANSLATION) != [
        "product_category_name", "product_category_name_english"
    ]:
        raise ValueError("Unexpected Stage 1 dataset list or translation columns.")
    for name, expected in headers.items():
        if Path(name).name != name:
            raise ValueError("Stage 1 filenames must be plain CSV filenames.")
        encoding = "utf-8-sig" if name == TRANSLATION else "utf-8"
        with (ROOT / "data" / "raw" / name).open(encoding=encoding, newline="") as f:
            if next(csv.reader(f, strict=True), []) != expected:
                raise ValueError(f"CSV header differs from Stage 1 in {name}. Check the column order and BOM.")


def main():
    try:
        preflight()
        psql = (r"C:\Program Files\PostgreSQL\18\bin\psql.exe" if os.name == "nt"
                else shutil.which("psql"))
        if not psql or not Path(psql).is_file():
            raise ValueError("PostgreSQL 18 psql executable missing.")
        cmd = [psql, "-X", "-h", "localhost", "-p", "5432", "-U", "olist_dev",
               "-d", "olist_delivery_risk", "-P", "pager=off", "-v", "ON_ERROR_STOP=1",
               "--single-transaction"]
        for name in SQL_FILES:
            cmd.extend(["-f", "sql/" + name])
        cmd.extend(["-c", CHECKS])
        print("All nine CSV headers matched. Starting local import as olist_dev.", flush=True)
        status = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "PGCLIENTENCODING": "UTF8"}).returncode
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        print(f"STOPPED before import. {exc}", file=sys.stderr)
        return 1
    if status:
        print("Import not confirmed. Stop and inspect the first error above.", file=sys.stderr)
        return status
    print("STAGE 2.3 PASS - committed 1,550,922 rows across 9 raw tables.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
