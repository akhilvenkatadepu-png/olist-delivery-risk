"""Run the Stage 1 data quality audit and write reports.

Usage (from the project root):
    .venv/Scripts/python.exe scripts/audit_data.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.data.loader import DataLoadError
from src.data.validation import build_markdown_report, run_full_audit


def main() -> int:
    try:
        summary = run_full_audit()
    except DataLoadError as exc:
        print(f"AUDIT FAILED: {exc}")
        return 1

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    json_path = reports_dir / "data_quality_summary.json"
    md_path = reports_dir / "data_quality_report.md"
    json_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    md_path.write_text(build_markdown_report(summary), encoding="utf-8")

    print(f"Audited {summary['n_datasets']} datasets (read-only) from data/raw/")
    for ds in summary["datasets"]:
        print(
            f"  {ds['filename']}: rows={ds['rows']:,} cols={ds['n_columns']} "
            f"dup_rows={ds['duplicate_rows']:,}"
        )
    op = summary["orders_profile"]
    print(
        "Orders: delivered=%s cancelled=%s late=%s on_time=%s "
        "excluded=%s late_pct=%s%%"
        % (
            f"{op['delivered_orders']:,}",
            f"{op['cancelled_orders']:,}",
            f"{op['late_deliveries']:,}",
            f"{op['on_time_deliveries']:,}",
            f"{op['excluded_delivered_orders']:,}",
            op["late_delivery_pct"],
        )
    )
    for chk in summary["referential_integrity"]:
        print(
            f"  RI {chk['check']}: orphan_rows={chk['orphan_rows']:,} "
            f"distinct_orphans={chk['orphan_distinct_keys']:,}"
        )
    print(f"Reports written: reports/{md_path.name}, reports/{json_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
