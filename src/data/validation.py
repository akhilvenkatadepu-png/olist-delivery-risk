"""Data quality audit for the nine raw Olist datasets.

Read-only: every statistic is measured by streaming each CSV exactly
once. No cleaning, imputation, deletion or merging is performed. Grain
is respected per dataset (e.g. order_id is NOT assumed unique in order
items, payments or reviews; geolocation ZIP prefixes are NOT assumed
unique).
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from src.data import loader
from src.data.loader import open_dataset

DATE_FORMATS: tuple[str, ...] = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


@dataclass(frozen=True)
class DatasetSpec:
    filename: str
    grain: str
    primary_key: tuple[str, ...]
    required_columns: tuple[str, ...]
    numeric_columns: tuple[str, ...] = ()
    positive_columns: tuple[str, ...] = ()
    non_negative_columns: tuple[str, ...] = ()
    date_columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReferentialCheck:
    child: str
    child_col: str
    parent: str
    parent_col: str
    label: str


SPECS: dict[str, DatasetSpec] = {
    "olist_geolocation_dataset.csv": DatasetSpec(
        filename="olist_geolocation_dataset.csv",
        grain="Many rows per ZIP prefix — the prefix is NOT unique (multiple lat/lng entries per prefix)",
        primary_key=("geolocation_zip_code_prefix",),
        required_columns=(
            "geolocation_zip_code_prefix",
            "geolocation_lat",
            "geolocation_lng",
            "geolocation_city",
            "geolocation_state",
        ),
        numeric_columns=("geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng"),
    ),
    "olist_sellers_dataset.csv": DatasetSpec(
        filename="olist_sellers_dataset.csv",
        grain="One row per seller_id (unique)",
        primary_key=("seller_id",),
        required_columns=("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"),
    ),
    "product_category_name_translation.csv": DatasetSpec(
        filename="product_category_name_translation.csv",
        grain="One row per Portuguese category name (unique)",
        primary_key=("product_category_name",),
        required_columns=("product_category_name", "product_category_name_english"),
    ),
    "olist_products_dataset.csv": DatasetSpec(
        filename="olist_products_dataset.csv",
        grain="One row per product_id (unique)",
        primary_key=("product_id",),
        required_columns=(
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ),
        numeric_columns=(
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ),
        positive_columns=("product_weight_g",),
        non_negative_columns=(
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ),
    ),
    "olist_customers_dataset.csv": DatasetSpec(
        filename="olist_customers_dataset.csv",
        grain="One row per customer_id (unique); customer_unique_id may repeat for repeat buyers",
        primary_key=("customer_id",),
        required_columns=(
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ),
    ),
    "olist_orders_dataset.csv": DatasetSpec(
        filename="olist_orders_dataset.csv",
        grain="One row per order_id (unique)",
        primary_key=("order_id",),
        required_columns=(
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ),
        date_columns=(
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ),
    ),
    "olist_order_items_dataset.csv": DatasetSpec(
        filename="olist_order_items_dataset.csv",
        grain="One row per order line item; unique by (order_id, order_item_id) — order_id repeats",
        primary_key=("order_id", "order_item_id"),
        required_columns=(
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ),
        numeric_columns=("order_item_id", "price", "freight_value"),
        non_negative_columns=("price", "freight_value"),
        date_columns=("shipping_limit_date",),
    ),
    "olist_order_payments_dataset.csv": DatasetSpec(
        filename="olist_order_payments_dataset.csv",
        grain="One row per payment instalment within an order; unique by (order_id, payment_sequential) — order_id repeats",
        primary_key=("order_id", "payment_sequential"),
        required_columns=(
            "order_id",
            "payment_sequential",
            "payment_type",
            "payment_installments",
            "payment_value",
        ),
        numeric_columns=("payment_sequential", "payment_installments", "payment_value"),
        non_negative_columns=("payment_installments", "payment_value"),
    ),
    "olist_order_reviews_dataset.csv": DatasetSpec(
        filename="olist_order_reviews_dataset.csv",
        grain="One row per review_id (unique); order_id may repeat when an order has multiple review rows",
        primary_key=("review_id",),
        required_columns=(
            "review_id",
            "order_id",
            "review_score",
            "review_creation_date",
            "review_answer_timestamp",
        ),
        numeric_columns=("review_score",),
        date_columns=("review_creation_date", "review_answer_timestamp"),
    ),
}

AUDIT_ORDER: tuple[str, ...] = (
    "olist_geolocation_dataset.csv",
    "olist_sellers_dataset.csv",
    "product_category_name_translation.csv",
    "olist_products_dataset.csv",
    "olist_customers_dataset.csv",
    "olist_orders_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
)

KEY_SET_COLUMNS: dict[str, tuple[str, ...]] = {
    "olist_geolocation_dataset.csv": ("geolocation_zip_code_prefix",),
    "olist_sellers_dataset.csv": ("seller_id",),
    "product_category_name_translation.csv": ("product_category_name",),
    "olist_products_dataset.csv": ("product_id",),
    "olist_customers_dataset.csv": ("customer_id",),
    "olist_orders_dataset.csv": ("order_id",),
}

RI_CHECKS: tuple[ReferentialCheck, ...] = (
    ReferentialCheck(
        child="olist_orders_dataset.csv",
        child_col="customer_id",
        parent="olist_customers_dataset.csv",
        parent_col="customer_id",
        label="orders.customer_id -> customers.customer_id",
    ),
    ReferentialCheck(
        child="olist_order_items_dataset.csv",
        child_col="order_id",
        parent="olist_orders_dataset.csv",
        parent_col="order_id",
        label="order_items.order_id -> orders.order_id",
    ),
    ReferentialCheck(
        child="olist_order_items_dataset.csv",
        child_col="product_id",
        parent="olist_products_dataset.csv",
        parent_col="product_id",
        label="order_items.product_id -> products.product_id",
    ),
    ReferentialCheck(
        child="olist_order_items_dataset.csv",
        child_col="seller_id",
        parent="olist_sellers_dataset.csv",
        parent_col="seller_id",
        label="order_items.seller_id -> sellers.seller_id",
    ),
    ReferentialCheck(
        child="olist_order_payments_dataset.csv",
        child_col="order_id",
        parent="olist_orders_dataset.csv",
        parent_col="order_id",
        label="order_payments.order_id -> orders.order_id",
    ),
    ReferentialCheck(
        child="olist_order_reviews_dataset.csv",
        child_col="order_id",
        parent="olist_orders_dataset.csv",
        parent_col="order_id",
        label="order_reviews.order_id -> orders.order_id",
    ),
    ReferentialCheck(
        child="olist_products_dataset.csv",
        child_col="product_category_name",
        parent="product_category_name_translation.csv",
        parent_col="product_category_name",
        label="products.product_category_name -> category translation",
    ),
    ReferentialCheck(
        child="olist_customers_dataset.csv",
        child_col="customer_zip_code_prefix",
        parent="olist_geolocation_dataset.csv",
        parent_col="geolocation_zip_code_prefix",
        label="customers.zip_prefix -> geolocation.zip_prefix (coverage)",
    ),
    ReferentialCheck(
        child="olist_sellers_dataset.csv",
        child_col="seller_zip_code_prefix",
        parent="olist_geolocation_dataset.csv",
        parent_col="geolocation_zip_code_prefix",
        label="sellers.zip_prefix -> geolocation.zip_prefix (coverage)",
    ),
)


def parse_date(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_float(value: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class _OrdersProfile:
    """Accumulates order-status and delivery-timeliness statistics."""

    def __init__(self, index: dict[str, int]) -> None:
        self.status_counts: Counter[str] = Counter()
        self.purchase_min: datetime | None = None
        self.purchase_max: datetime | None = None
        self.missing_approved = 0
        self.missing_carrier = 0
        self.missing_delivered = 0
        self.delivered = 0
        self.cancelled = 0
        self.valid_compared = 0
        self.late = 0
        self.on_time = 0
        self.excluded = 0
        self._i_status = index["order_status"]
        self._i_purchase = index["order_purchase_timestamp"]
        self._i_approved = index["order_approved_at"]
        self._i_carrier = index["order_delivered_carrier_date"]
        self._i_delivered = index["order_delivered_customer_date"]
        self._i_estimated = index["order_estimated_delivery_date"]

    def feed(self, row: list[str]) -> None:
        status = row[self._i_status].strip()
        self.status_counts[status] += 1
        if status == "delivered":
            self.delivered += 1
        elif status == "canceled":
            self.cancelled += 1

        purchase = parse_date(row[self._i_purchase])
        if purchase is not None:
            if self.purchase_min is None or purchase < self.purchase_min:
                self.purchase_min = purchase
            if self.purchase_max is None or purchase > self.purchase_max:
                self.purchase_max = purchase

        if not row[self._i_approved].strip():
            self.missing_approved += 1
        if not row[self._i_carrier].strip():
            self.missing_carrier += 1
        if not row[self._i_delivered].strip():
            self.missing_delivered += 1

        if status == "delivered":
            delivered_dt = parse_date(row[self._i_delivered])
            estimated_dt = parse_date(row[self._i_estimated])
            if delivered_dt is None or estimated_dt is None:
                self.excluded += 1
            else:
                self.valid_compared += 1
                if delivered_dt.date() > estimated_dt.date():
                    self.late += 1
                else:
                    self.on_time += 1

    def to_dict(self) -> dict:
        valid = self.valid_compared
        return {
            "status_distribution": dict(
                sorted(self.status_counts.items(), key=lambda kv: -kv[1])
            ),
            "earliest_purchase": _iso(self.purchase_min),
            "latest_purchase": _iso(self.purchase_max),
            "missing_order_approved_at": self.missing_approved,
            "missing_order_delivered_carrier_date": self.missing_carrier,
            "missing_order_delivered_customer_date": self.missing_delivered,
            "delivered_orders": self.delivered,
            "cancelled_orders": self.cancelled,
            "unavailable_orders": self.status_counts.get("unavailable", 0),
            "delivered_with_valid_comparison_dates": valid,
            "excluded_delivered_orders": self.excluded,
            "late_deliveries": self.late,
            "on_time_deliveries": self.on_time,
            "late_delivery_pct": round(self.late / valid * 100, 3) if valid else None,
        }


def audit_dataset(
    spec: DatasetSpec,
    parent_key_sets: dict[str, set[str]],
) -> tuple[dict, dict[str, set[str]]]:
    """Stream one dataset once and compute all quality statistics.

    Returns (stats_dict, key_value_sets). key_value_sets holds distinct
    values of columns that later child datasets reference during
    referential-integrity checks.
    """
    path = loader.get_raw_path(spec.filename)
    size_bytes = path.stat().st_size
    header, rows = open_dataset(spec.filename, spec.required_columns)
    index = {col: i for i, col in enumerate(header)}
    n_header = len(header)

    missing: Counter[str] = Counter()
    row_hashes: set[bytes] = set()
    duplicate_rows = 0
    malformed_rows = 0
    total_rows = 0

    numeric_invalid: Counter[str] = Counter()
    numeric_out_of_range: Counter[str] = Counter()
    date_invalid: Counter[str] = Counter()

    pk_index = tuple(index[col] for col in spec.primary_key)
    pk_values: set = set()

    numeric_rules = tuple(
        (
            col,
            index[col],
            "positive" if col in spec.positive_columns else "nonneg" if col in spec.non_negative_columns else None,
        )
        for col in spec.numeric_columns
        if col in index
    )
    date_idx = tuple((col, index[col]) for col in spec.date_columns if col in index)

    child_checks = [chk for chk in RI_CHECKS if chk.child == spec.filename]
    orphan_rows: Counter[str] = Counter()
    orphan_keys: dict[str, set[str]] = {chk.child_col: set() for chk in child_checks}

    keep_cols = KEY_SET_COLUMNS.get(spec.filename, ())
    keep_sets: dict[str, set[str]] = {col: set() for col in keep_cols}

    is_orders = spec.filename == "olist_orders_dataset.csv"
    orders_profile = _OrdersProfile(index) if is_orders else None

    single_pk = len(pk_index) == 1
    pk_i = pk_index[0] if single_pk else None

    for row in rows:
        if len(row) != n_header:
            malformed_rows += 1
            continue
        total_rows += 1

        for i, value in enumerate(row):
            if not value.strip():
                missing[header[i]] += 1

        digest = hashlib.md5("\x1f".join(row).encode("utf-8")).digest()
        if digest in row_hashes:
            duplicate_rows += 1
        else:
            row_hashes.add(digest)

        if single_pk:
            pk_values.add(row[pk_i])
        else:
            pk_values.add(tuple(row[i] for i in pk_index))

        for col, i, rule in numeric_rules:
            value = row[i].strip()
            if not value:
                continue
            number = parse_float(value)
            if number is None:
                numeric_invalid[col] += 1
            elif rule == "positive" and number <= 0:
                numeric_out_of_range[col] += 1
            elif rule == "nonneg" and number < 0:
                numeric_out_of_range[col] += 1

        for col, i in date_idx:
            if row[i].strip() and parse_date(row[i]) is None:
                date_invalid[col] += 1

        for chk in child_checks:
            value = row[index[chk.child_col]].strip()
            if value and value not in parent_key_sets[chk.child_col]:
                orphan_rows[chk.child_col] += 1
                orphan_keys[chk.child_col].add(value)

        for col in keep_cols:
            value = row[index[col]].strip()
            if value:
                keep_sets[col].add(value)

        if orders_profile is not None:
            orders_profile.feed(row)

    stats: dict = {
        "filename": spec.filename,
        "grain": spec.grain,
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "rows": total_rows,
        "malformed_rows": malformed_rows,
        "n_columns": n_header,
        "columns": header,
        "missing_values": {
            col: {
                "count": count,
                "pct": round(count / total_rows * 100, 3) if total_rows else 0.0,
            }
            for col, count in sorted(missing.items(), key=lambda kv: -kv[1])
        },
        "duplicate_rows": duplicate_rows,
        "primary_key": {
            "columns": list(spec.primary_key),
            "distinct": len(pk_values),
            "unique": len(pk_values) == total_rows,
            "duplicate_key_rows": total_rows - len(pk_values),
        },
        "numeric_quality": {
            col: {
                "invalid": numeric_invalid.get(col, 0),
                "out_of_range": numeric_out_of_range.get(col, 0),
            }
            for col in spec.numeric_columns
            if col in index
        },
        "date_quality": {
            col: {"invalid": date_invalid.get(col, 0)}
            for col in spec.date_columns
            if col in index
        },
    }

    if child_checks:
        stats["referential_checks"] = [
            {
                "check": chk.label,
                "child_column": chk.child_col,
                "parent": f"{chk.parent}.{chk.parent_col}",
                "orphan_rows": orphan_rows[chk.child_col],
                "orphan_distinct_keys": len(orphan_keys[chk.child_col]),
                "orphan_pct_of_child_rows": round(
                    orphan_rows[chk.child_col] / total_rows * 100, 4
                )
                if total_rows
                else 0.0,
            }
            for chk in child_checks
        ]

    if orders_profile is not None:
        stats["orders_profile"] = orders_profile.to_dict()

    return stats, keep_sets


def run_full_audit() -> dict:
    """Audit all nine datasets; parents are audited before their children."""
    results: dict[str, dict] = {}
    key_sets: dict[tuple[str, str], set[str]] = {}

    for filename in AUDIT_ORDER:
        spec = SPECS[filename]
        parents = {
            chk.child_col: key_sets[(chk.parent, chk.parent_col)]
            for chk in RI_CHECKS
            if chk.child == filename
        }
        stats, keep = audit_dataset(spec, parents)
        results[filename] = stats
        for col, values in keep.items():
            key_sets[(filename, col)] = values

    referential_summary = []
    for chk in RI_CHECKS:
        entry = next(
            item
            for item in results[chk.child]["referential_checks"]
            if item["check"] == chk.label
        )
        referential_summary.append(entry)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_directory": "data/raw",
        "late_delivery_definition": (
            "Late = delivered customer calendar date > estimated delivery "
            "calendar date; percentage computed only among delivered orders "
            "with both dates present and parseable; excluded records are "
            "reported separately."
        ),
        "n_datasets": len(AUDIT_ORDER),
        "datasets": [results[filename] for filename in AUDIT_ORDER],
        "orders_profile": results["olist_orders_dataset.csv"]["orders_profile"],
        "referential_integrity": referential_summary,
    }


def build_markdown_report(summary: dict) -> str:
    """Render the measured summary as a readable markdown report."""
    lines: list[str] = []
    ap = lines.append

    ap("# Data Quality Report — Olist Delivery Risk")
    ap("")
    ap(f"Generated: {summary['generated_at']}")
    ap("")
    ap(
        f"Source: `{summary['source_directory']}` — read-only audit; "
        "original CSV files were not modified."
    )
    ap("")
    ap("## 1. Dataset overview")
    ap("")
    ap("| Dataset | Size (MB) | Rows | Cols | Exact duplicate rows | Malformed rows |")
    ap("|---|---:|---:|---:|---:|---:|")
    for ds in summary["datasets"]:
        ap(
            f"| {ds['filename']} | {ds['size_mb']} | {ds['rows']:,} | "
            f"{ds['n_columns']} | {ds['duplicate_rows']:,} | {ds['malformed_rows']:,} |"
        )
    ap("")

    for ds in summary["datasets"]:
        ap(f"## {ds['filename']}")
        ap("")
        ap(f"- Grain: {ds['grain']}")
        pk = ds["primary_key"]
        key_cols = "+".join(pk["columns"])
        if pk["unique"]:
            key_note = f"unique — {pk['distinct']:,} distinct values equal the row count"
        else:
            key_note = (
                f"NOT unique — {pk['distinct']:,} distinct values across "
                f"{ds['rows']:,} rows ({pk['duplicate_key_rows']:,} duplicate-key rows)"
            )
        ap(f"- Candidate key `{key_cols}`: {key_note}")
        if ds["missing_values"]:
            ap(
                f"- Columns with missing values ({len(ds['missing_values'])} "
                f"of {ds['n_columns']}):"
            )
            ap("")
            ap("| Column | Missing | % of rows |")
            ap("|---|---:|---:|")
            for col, m in ds["missing_values"].items():
                ap(f"| {col} | {m['count']:,} | {m['pct']} |")
        else:
            ap("- Missing values: none")
        num_issues = {
            col: v
            for col, v in ds["numeric_quality"].items()
            if v["invalid"] or v["out_of_range"]
        }
        if num_issues:
            ap("- Numeric issues:")
            ap("")
            ap("| Column | Unparseable | Out of range |")
            ap("|---|---:|---:|")
            for col, v in num_issues.items():
                ap(f"| {col} | {v['invalid']:,} | {v['out_of_range']:,} |")
        else:
            ap("- Numeric columns: no unparseable or out-of-range values")
        date_issues = {
            col: v for col, v in ds["date_quality"].items() if v["invalid"]
        }
        if date_issues:
            ap("- Date issues:")
            ap("")
            ap("| Column | Unparseable |")
            ap("|---|---:|")
            for col, v in date_issues.items():
                ap(f"| {col} | {v['invalid']:,} |")
        else:
            ap("- Date columns: all non-empty values parse")
        if ds["malformed_rows"]:
            ap(f"- Malformed rows (field-count mismatch): {ds['malformed_rows']:,}")
        for chk in ds.get("referential_checks", []):
            ap(
                f"- Referential check `{chk['check']}`: orphan rows "
                f"{chk['orphan_rows']:,} ({chk['orphan_pct_of_child_rows']}%), "
                f"distinct orphan keys {chk['orphan_distinct_keys']:,}"
            )
        ap("")

    op = summary["orders_profile"]
    ap("## Orders deep dive")
    ap("")
    ap("| Order status | Rows |")
    ap("|---|---:|")
    for status, count in op["status_distribution"].items():
        ap(f"| {status} | {count:,} |")
    ap("")
    ap(f"- Purchase window: {op['earliest_purchase']} to {op['latest_purchase']}")
    ap(
        f"- Missing approval timestamps (order_approved_at): "
        f"{op['missing_order_approved_at']:,}"
    )
    ap(
        f"- Missing carrier timestamps (order_delivered_carrier_date): "
        f"{op['missing_order_delivered_carrier_date']:,}"
    )
    ap(
        f"- Missing delivery timestamps (order_delivered_customer_date): "
        f"{op['missing_order_delivered_customer_date']:,}"
    )
    ap(f"- Delivered orders: {op['delivered_orders']:,}")
    ap(
        f"- Cancelled orders (status=canceled): {op['cancelled_orders']:,} "
        f"(plus unavailable: {op['unavailable_orders']:,})"
    )
    ap(
        f"- Delivered orders with valid actual + estimated dates: "
        f"{op['delivered_with_valid_comparison_dates']:,}"
    )
    ap(f"- Excluded from timeliness calculation: {op['excluded_delivered_orders']:,}")
    ap(f"- Late deliveries (actual date > estimated date): {op['late_deliveries']:,}")
    ap(
        f"- On-time deliveries (actual date <= estimated date): "
        f"{op['on_time_deliveries']:,}"
    )
    ap(f"- **Late delivery percentage: {op['late_delivery_pct']}%**")
    ap("")

    ap("## Referential integrity")
    ap("")
    ap("| Check | Orphan rows | Distinct orphan keys | % of child rows |")
    ap("|---|---:|---:|---:|")
    for chk in summary["referential_integrity"]:
        ap(
            f"| {chk['check']} | {chk['orphan_rows']:,} | "
            f"{chk['orphan_distinct_keys']:,} | {chk['orphan_pct_of_child_rows']} |"
        )
    ap("")

    ap("## Notes")
    ap("")
    ap(f"- Late delivery definition: {summary['late_delivery_definition']}")
    ap(
        "- ZIP code prefixes are kept as strings to preserve leading zeros; "
        "they are identifiers, not numeric measures."
    )
    ap(
        "- This audit is read-only: no cleaning, imputation, deletion or "
        "merging was performed on the source data."
    )
    ap(
        "- Downstream feature design must use only information available at "
        "order approval time; actual delivery dates are never predictive features."
    )
    ap("")
    return "\n".join(lines)
