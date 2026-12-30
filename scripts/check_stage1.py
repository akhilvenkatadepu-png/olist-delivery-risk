"""Read-only follow-up for the Olist Stage 1 audit. Python 3.10+, standard library.

Run from the project root after scripts/audit_data.py. Source CSVs and the
existing JSON report stay untouched. Outputs only counts, never row data.
Exit 0 = aggregate checks reconciled, 1 = inspect issues, 2 = input error.
"""
import csv
import json
import math
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ORDERS = "olist_orders_dataset.csv"
REVIEWS = "olist_order_reviews_dataset.csv"
PRODUCTS = "olist_products_dataset.csv"
GEO = "olist_geolocation_dataset.csv"
FILES = (ORDERS, REVIEWS, PRODUCTS, GEO, "olist_order_items_dataset.csv",
         "olist_order_payments_dataset.csv", "olist_customers_dataset.csv",
         "olist_sellers_dataset.csv", "product_category_name_translation.csv")
ORDER_FIELDS = ("order_id", "order_status", "order_purchase_timestamp",
                "order_approved_at", "order_delivered_carrier_date",
                "order_delivered_customer_date", "order_estimated_delivery_date")
BOUNDS = {"review_score": (1, 5), "geolocation_lat": (-90, 90),
          "geolocation_lng": (-180, 180)}


def stamp(text):
    """Accept only the two timestamp formats used by the original audit."""
    if not text:
        return None
    try:
        if len(text) in (10, 19):
            value = datetime.fromisoformat(text)
            if len(text) == 10 or text[10] == " ":
                return value
    except ValueError:
        pass
    raise ValueError("invalid timestamp")


def inspect_order(row, statuses, dated, counts, eligible, anomalies):
    oid, status, purchase, approval, carrier, actual, promised = row
    if not oid or not status:
        raise ValueError("missing order ID or status")
    purchase, approval, carrier, actual, promised = map(
        stamp, (purchase, approval, carrier, actual, promised))
    statuses[status] += 1
    counts["missing approval, all orders"] += approval is None
    counts["missing actual, all orders"] += actual is None
    if status != "delivered":
        if actual is not None:
            dated[status] += 1
        return
    if actual is None or promised is None:
        counts["delivered without both dates"] += 1
        return
    late = actual.date() > promised.date()
    counts["comparable"] += 1
    counts["late"] += late
    if approval is None:
        counts["missing approval, comparable"] += 1
        counts["late among missing approvals"] += late
        return

    # Diagnostic flags can overlap. None automatically remove an order.
    if purchase is None:
        anomalies["missing purchase"] += 1
    elif approval < purchase:
        anomalies["approval before purchase"] += 1
    if carrier is None:
        anomalies["missing carrier handoff"] += 1
    else:
        if carrier <= approval:
            anomalies["carrier handoff at/before approval"] += 1
        if actual < carrier:
            anomalies["delivered before carrier handoff"] += 1
    if actual <= approval:
        anomalies["delivered at/before approval"] += 1
    if promised.date() < approval.date():
        anomalies["promise day before approval day"] += 1
    eligible["with approval"] += 1
    eligible["late"] += late


def check(root):
    raw = root / "data" / "raw"
    report = root / "reports" / "data_quality_summary.json"
    saved = json.loads(report.read_text(encoding="utf-8-sig"))
    by_file = {ds["filename"]: ds for ds in saved["datasets"]}
    if len(saved["datasets"]) != 9 or set(by_file) != set(FILES):
        raise ValueError("Expected the nine Olist datasets in the Stage 1 report.")
    missing = [name for name in FILES if not (raw / name).is_file()]
    if missing:
        raise ValueError("Missing CSV files: " + ", ".join(missing))

    statuses, dated, totals, approved, timing = (Counter() for _ in range(5))
    issues, weights = Counter(), Counter()
    review_pairs, review_ids, order_ids = set(), set(), set()
    repeated_pairs = 0
    for name in FILES:
        reference = by_file[name]
        n = 0
        with (raw / name).open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle, strict=True)
            try:
                columns = [s.strip() for s in next(reader, [])]
                if not all(columns) or len(columns) != len(set(columns)) or not columns:
                    raise ValueError("empty or repeated column name")
                if columns != reference["columns"]:
                    raise ValueError("header differs from the Stage 1 JSON")
                idx = {c: i for i, c in enumerate(columns)}
                keys = [idx[c] for c in reference["primary_key"]["columns"]]
                numeric = [(idx[c], c) for c in reference["numeric_quality"]]
                order_idx = [idx[c] for c in ORDER_FIELDS] if name == ORDERS else []
                for row in reader:
                    if len(row) != len(columns):
                        raise ValueError("wrong field count")
                    n += 1
                    if any(not row[k].strip() for k in keys):
                        issues[name + " blank candidate key"] += 1
                    for pos, col in numeric:
                        value = row[pos].strip()
                        if not value:
                            continue
                        try:
                            number = float(value)
                        except ValueError:
                            issues[col + " invalid numeric"] += 1
                            continue
                        if not math.isfinite(number):
                            issues[col + " non-finite"] += 1
                            continue
                        if col in BOUNDS:
                            low, high = BOUNDS[col]
                            if not low <= number <= high or (col == "review_score" and not number.is_integer()):
                                issues[col + " outside domain"] += 1
                        if col == "product_weight_g":
                            if number == 0:
                                weights["zero"] += 1
                            elif number < 0:
                                weights["negative"] += 1
                    if name == ORDERS:
                        values = [row[i].strip() for i in order_idx]
                        if values[0] in order_ids:
                            issues["repeated order_id in orders"] += 1
                        order_ids.add(values[0])
                        inspect_order(values, statuses, dated, totals, approved, timing)
                    elif name == REVIEWS:
                        rid, oid = row[idx["review_id"]].strip(), row[idx["order_id"]].strip()
                        if not oid:
                            issues["review without order_id"] += 1
                        if not row[idx["review_score"]].strip():
                            issues["missing review_score"] += 1
                        review_ids.add(rid)
                        pair = (rid, oid)
                        if pair in review_pairs:
                            repeated_pairs += 1
                        review_pairs.add(pair)
            except (ValueError, csv.Error, KeyError) as exc:
                raise ValueError(f"{name}, near line {reader.line_num}: {exc}") from exc
        if not n:
            issues[name + " has no data"] += 1
        if n != reference["rows"]:
            issues[name + " row count differs from report"] += 1

    op = saved["orders_profile"]
    valid, late = totals["comparable"], totals["late"]
    expected = {
        "status_distribution": dict(statuses),
        "missing_order_approved_at": totals["missing approval, all orders"],
        "missing_order_delivered_customer_date": totals["missing actual, all orders"],
        "delivered_orders": statuses["delivered"],
        "delivered_with_valid_comparison_dates": valid,
        "excluded_delivered_orders": totals["delivered without both dates"],
        "late_deliveries": late,
        "on_time_deliveries": valid-late,
        "late_delivery_pct": round(late / valid * 100, 3) if valid else None,
    }
    for key, value in expected.items():
        if value != op[key]:
            issues["report mismatch: " + key] += 1
    if len(review_ids) != by_file[REVIEWS]["primary_key"]["distinct"]:
        issues["review ID count differs from report"] += 1
    if sum(weights.values()) != by_file[PRODUCTS]["numeric_quality"]["product_weight_g"]["out_of_range"]:
        issues["weight count differs from report"] += 1

    def rate(num, den):
        return f"{num:,}/{den:,} ({100*num/den:.3f}%)" if den else "undefined (no rows)"

    print("STAGE 1 | Read-only local checks")
    print("Orders by status:", dict(statuses))
    print("Non-delivered statuses with delivery timestamp:", dict(dated))
    print("Delivered without both dates:", totals["delivered without both dates"])
    print("Late among comparable deliveries:", rate(late, valid))
    print("Missing approval, all orders:", totals["missing approval, all orders"])
    print("Missing approval, comparable:", totals["missing approval, comparable"])
    print("Late among those missing approval:", totals["late among missing approvals"])
    print("Late among comparable deliveries with approval:",
          rate(approved["late"], approved["with approval"]))
    print("Timing flags within this last group (can overlap):", dict(timing))
    print("Repeated (review_id, order_id) rows beyond first:", repeated_pairs)
    print("Nonpositive product weights: zero =", weights["zero"], "negative =", weights["negative"])
    print("Input or report discrepancies:", dict(issues) or "none found in these checks")
    print("Timing flags need review. No observations were removed or modified.")
    return int(bool(issues))


if __name__ == "__main__":
    try:
        sys.exit(check(Path.cwd()))
    except (OSError, KeyError, ValueError, TypeError, csv.Error) as err:
        print(f"CHECK FAILED: {err}", file=sys.stderr)
        sys.exit(2)
