"""Offline monitoring of the frozen Olist V1 model. Save beside run_stage5g.py.

The first pass uses approval records, with no status or delivery filter.
The second pass uses the already published Stage 5G retrospective evaluation.
The populations intentionally differ. No training or order-level exports.
"""
from collections import Counter, defaultdict
from datetime import datetime
import csv
import hashlib
import json
from pathlib import Path
import sys

import run_stage5g as g
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "stage8b_monitoring"
REFERENCE = "2018-04 to 2018-06"
MONTHS = ("2018-07", "2018-08")
# Illustrative review prompts chosen after inspecting the historical failure.
# These are neither statistically estimated limits nor deployment criteria.
LIMITS = {"short_promise_change_pp": 5.0, "score_total_variation": 0.10,
          "min_route_share_for_zero_review_alert": 0.10}
BINS = np.array([0, .025, .05, .075, .10, .125, .15, .175, .20, 1.0])
REPORT_SHA = "9de9c80f067629fcf1b0df41a237dc89ed1d12fc9ef8c047e52bfab5e0832e6a"


def states(table, key, field):
    mapping = {}
    for row in g.b.raw(table):
        k = row[key].strip()
        g.require(k and k not in mapping, f"Invalid dimension key in {table}")
        mapping[k] = row[field].strip()
    return mapping


def approval_inputs():
    """Keep only approval fields, including orders with no subsequent delivery."""
    records, skipped = {}, 0
    for row in g.b.raw("orders"):
        stamp = row["order_approved_at"].strip()
        if not stamp:
            skipped += 1
            continue
        approved = datetime.fromisoformat(stamp)
        if not datetime(2018, 4, 1) <= approved < datetime(2018, 9, 1):
            continue
        key = row["order_id"].strip()
        g.require(key and key not in records, "Duplicate or blank approval ID")
        period = REFERENCE if approved.month < 7 else approved.strftime("%Y-%m")
        records[key] = (period, approved, row["order_purchase_timestamp"].strip(),
                        row["order_estimated_delivery_date"].strip(), row["customer_id"].strip())
    customers = states("customers", "customer_id", "customer_state")
    sellers = states("sellers", "seller_id", "seller_state")
    items = defaultdict(set)
    for row in g.b.raw("order_items"):
        key = row["order_id"].strip()
        if key in records:
            items[key].add(row["seller_id"].strip())
    periods = {p: (Counter(), []) for p in (REFERENCE, *MONTHS)}
    for key, (period, approved, purchase, promise, customer) in records.items():
        counts, matrix = periods[period]
        counts["approvals"] += 1
        days = (datetime.fromisoformat(promise).date() - approved.date()).days if promise else -1
        if days < 0:
            counts["missing_or_past_promise"] += 1
        else:
            counts["valid_promise"] += 1
            counts["short"] += int(days <= 7)
        delay = (approved - datetime.fromisoformat(purchase)).total_seconds() / 3600 if purchase else -1
        dest = customers.get(customer)
        ids = items.get(key, set())
        origin = {sellers.get(s) for s in ids}
        issues = {"bad_purchase_time": delay < 0, "missing_destination": not dest,
                  "no_items": not ids, "missing_seller_state": bool(ids) and not all(origin)}
        counts.update({k: int(bad) for k, bad in issues.items()})
        if any(issues.values()):
            continue
        route = "same_state" if origin == {dest} else "mixed" if dest in origin else "all_interstate"
        state = next(iter(origin)) if len(ids) == 1 else "__MULTIPLE_SELLERS__"
        matrix.append(g.f.baseline(approved.hour, approved.isoweekday(), delay) + (dest, route, state))
    return periods, skipped


def summarize(period, counts, matrix, spec):
    g.require(len(matrix) >= 10 and counts["valid_promise"] > 0, f"Insufficient data for {period}")
    x = np.array(matrix, dtype=object)
    p = g.freeze.predict(spec, x)
    k = round(0.1 * len(p))
    w = g.allocation(p, k)
    hist = np.histogram(p, BINS)[0]
    g.require(hist.sum() == len(p), "Score histogram lost records")
    unknown = {field: sum(v not in spec["category_weights"][field] for v in x[:, j])
               for j, field in enumerate(spec["columns"][5:], start=5)}
    routes = {}
    for route in ("same_state", "all_interstate", "mixed"):
        mask = x[:, 6] == route
        routes[route] = {"orders": int(mask.sum()), "review_slots": float(w[mask].sum())}
    g.require(sum(r["orders"] for r in routes.values()) == len(p), "Route coverage mismatch")
    return {"period": period, "approvals": counts["approvals"], "scored": len(p),
            "unscored": counts["approvals"] - len(p),
            "issues": {k: counts[k] for k in ("bad_purchase_time", "missing_destination",
                       "no_items", "missing_seller_state", "missing_or_past_promise")},
            "unseen_categories": unknown, "short_count": counts["short"],
            "promise_count": counts["valid_promise"],
            "short_share": counts["short"] / counts["valid_promise"],
            "score_mean": float(p.mean()), "score_p90": float(np.quantile(p, .90)),
            "score_histogram": hist.tolist(), "review_slots": k, "routes": routes}


def compare(ref, cur):
    """No outcome data enter this function. Histogram mass moved ranges from 0 to 1."""
    shift = 100 * (cur["short_share"] - ref["short_share"])
    a = np.array(ref["score_histogram"]) / ref["scored"]
    b = np.array(cur["score_histogram"]) / cur["scored"]
    tv = float(np.abs(a - b).sum() / 2)
    warnings = []
    if cur["unscored"] or any(cur["issues"].values()):
        warnings.append("Check incomplete inputs and invalid dates")
    if any(cur["unseen_categories"].values()):
        warnings.append("Inspect geography values unseen in training")
    if abs(shift) >= LIMITS["short_promise_change_pp"]:
        warnings.append("Check changes to delivery promises and their timestamps")
    if tv >= LIMITS["score_total_variation"]:
        warnings.append("Inspect score distribution and route mix")
    for name, item in cur["routes"].items():
        if (item["orders"] >= LIMITS["min_route_share_for_zero_review_alert"] * cur["scored"]
                and item["review_slots"] == 0):
            warnings.append(f"Inspect zero review coverage for {name}")
    return {"short_change_pp": shift, "score_total_variation": tv, "review_prompts": warnings}


def delayed():
    """Read the archived benchmark only after all input-only summaries are finalized."""
    report = g.REPORT.read_text(encoding="utf-8-sig").strip()
    g.require(hashlib.sha256(report.encode()).hexdigest() == REPORT_SHA, "Changed 5G report")
    g.require("Stage 5F SHA256 " + g.MODEL_SHA in report, "Model/report mismatch")
    result = []
    for month in MONTHS:
        block = report.split(month + " | deliveries before ", 1)[1].split("\n\n", 1)[0].splitlines()
        counts = block[1].replace(",", "").split()
        n, observed, pending, late, k = [int(counts[i]) for i in (1, 4, 7, 11, 15)]
        geo = next(line.split() for line in block if line.startswith("Geo "))
        hits, waiting = map(float, geo[1:3])
        g.require(n == observed + pending and k == g.CAPACITY[month] and 0 <= waiting <= pending,
                  "Unreconciled 5G counts")
        lower, upper = hits/k, (hits+waiting)/k
        # Conservative comparison, allowing the queued pending cases to all be late.
        below = upper < late/n
        result.append(dict(month=month, cutoff_exclusive=block[0], eligible=n, known=observed,
                           pending=pending, late=late, slots=k, found=hits, missed=late-hits,
                           precision_low=lower, precision_high=upper, random_low=late/n,
                           random_high=(late+pending)/n, below_random_even_at_upper_bound=below))
    return result


def format_report(data):
    lines = ["OLIST | Stage 8B | Offline monitoring of frozen V1",
             "A. Input and score checks, all timestamped approvals, no delivery/status filter.",
             f"Rows without approval timestamp across the entire export: {data['no_approval_timestamp']}.",
             "Static geography and original promises at approval are unverified. Promise is diagnostic only.",
             "Short = 0-7 days / valid promises. Missing-field counts can overlap.",
             "Score shift = half the sum of absolute differences in score-bin shares (0 to 1).",
             "Illustrative prompts set after the failure: 5 pp promise change, 0.10 score shift,",
             "zero reviews for a route with at least 10% of scored orders, or input issues.",
             "The April-June reference is pooled and overlaps training. No independent evaluation."]
    for i, row in enumerate(data["inputs"]):
        lines += ["", row["period"],
                  f"Approvals {row['approvals']:,} | scored {row['scored']:,} | unscored {row['unscored']:,}",
                  f"Short {row['short_count']:,}/{row['promise_count']:,} ({row['short_share']:.2%}) | "
                  f"mean score {row['score_mean']:.2%} | P90 {row['score_p90']:.2%}",
                  "Input issues: " + ", ".join(f"{k}={v}" for k, v in row["issues"].items()),
                  "Unseen: " + ", ".join(f"{k}={v}" for k, v in row["unseen_categories"].items())]
        if i:
            lines.append(f"Short change {row['short_change_pp']:+.2f} pp | score shift {row['score_total_variation']:.4f}")
            for name, r in row["routes"].items():
                lines.append(f"  {name}: {r['orders']:,} orders, {r['review_slots']:.1f} simulated review slots")
            lines.extend("  CHECK | " + prompt for prompt in row["review_prompts"] or ["No rule triggered"])
    lines += ["", "B. Delayed outcome checks from Stage 5G. Separate, eventually delivered cohort.",
              "These are the original 5G queues, not outcomes for the all-approval queues above.",
              "Bounds vary unresolved outcomes only. They do not measure sampling uncertainty."]
    for row in data["outcomes"]:
        lines += [f"{row['month']} | deliveries before {row['cutoff_exclusive']} | {row['pending']} pending",
                  f"  Detected {row['found']:.0f}/{row['late']} known late | missed {row['missed']:.0f}",
                  f"  Geo {row['precision_low']:.2%}-{row['precision_high']:.2%} | "
                  f"random expectation {row['random_low']:.2%}-{row['random_high']:.2%}",
                  "  BELOW RANDOM even with the most favorable unresolved outcomes"
                  if row["below_random_even_at_upper_bound"] else "  Conservative below-random rule did not trigger"]
    lines += ["", "Monitoring completed. V1 remains rejected. No operational use or model changes.",
              "A change in inputs warrants investigation. It cannot establish performance loss."]
    return "\n".join(lines) + "\n"


def main():
    saved = g.load_frozen()
    periods, skipped = approval_inputs()
    rows = [summarize(key, counts, matrix, saved["models"]["Geo"])
            for key, (counts, matrix) in periods.items()]
    for row in rows[1:]:
        row.update(compare(rows[0], row))
    data = dict(scope="offline post-test diagnostics", model_sha256=g.MODEL_SHA,
                decision="V1 rejected", illustrative_limits=LIMITS, score_bin_edges=BINS.tolist(),
                no_approval_timestamp=skipped, inputs=rows, outcomes=delayed())
    text = format_report(data)
    blob = json.dumps(data, indent=2, allow_nan=False) + "\n"
    for ext, content in [(".json", blob), (".txt", text)]:
        path = OUT.with_suffix(ext)
        temp = path.with_suffix(ext + ".tmp")
        temp.write_text(content, encoding="utf-8")
        temp.replace(path)
    print(text)
    print("Saved", OUT.with_suffix(".txt"), "and JSON")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, IndexError, csv.Error) as exc:
        sys.exit(f"FAIL | {exc}. Ignore any previous monitoring outputs.")
