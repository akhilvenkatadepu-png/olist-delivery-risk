"""Regression tests for the frozen Olist V1 evaluation.

Save in tests/. Run with the project's original Python environment.
Direct execution writes reports/stage8a_reproducibility.txt. Add --replay to
recompute the existing evaluation in memory using the original local CSVs.
No fitting, selection, MLflow writes, downloads or order-level exports.
"""
import argparse
import hashlib
import io
import math
from pathlib import Path
import platform
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_stage5g as g
import numpy as np
import sklearn

REPORTS = ROOT / "reports"
OUTPUT = REPORTS / "stage8a_reproducibility.txt"
MODEL_SHA = "34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee"
REPORT_SHA = "9de9c80f067629fcf1b0df41a237dc89ed1d12fc9ef8c047e52bfab5e0832e6a"


def reference():
    report = g.REPORT.read_text(encoding="utf-8-sig").strip()
    if hashlib.sha256(report.encode()).hexdigest() != REPORT_SHA:
        raise ValueError("The archived Stage 5G report differs from the reviewed report.")
    return report


class FrozenEvaluation(unittest.TestCase):
    def test_01_frozen_sources_and_plan(self):
        saved = g.load_frozen()
        self.assertEqual(g.MODEL_SHA, MODEL_SHA)
        self.assertIn("Stage 5F SHA256 " + MODEL_SHA, reference().splitlines())
        self.assertEqual(saved["plan"]["decision_time"], "order_approved_at")
        self.assertEqual(saved["plan"]["test_approval_start"], "2018-07-01")
        self.assertEqual(saved["plan"]["review_fraction"], 0.10)

    def test_02_mlflow_artifact_copies(self):
        log = (REPORTS / "stage7a_tracking.txt").read_text(encoding="utf-8-sig")
        rows = [s.split() for s in log.splitlines() if s.split()[:2] == ["5G", "Geo"]]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row[2:5], ["3.193%", "40.00", "rejected"])
        self.assertIn(row[5], ("created", "verified"))
        self.assertRegex(row[-1], r"^[0-9a-f]{32}$")
        folder = ROOT / ".olist-tracking" / "artifacts" / "5G" / row[-1] / "artifacts"
        for source in (g.freeze.MODEL, g.REPORT):
            with self.subTest(file=source.name):
                copy = folder / source.name
                self.assertTrue(copy.is_file(), f"Missing MLflow copy of {source.name}")
                self.assertTrue(copy.read_bytes() == source.read_bytes(),
                                f"MLflow and project copies differ for {source.name}")

    def test_03_approval_inputs_only(self):
        spec = g.load_frozen()["models"]
        clock = ["hour_sin", "hour_cos", "weekday_sin", "weekday_cos", "log1p_delay_hours"]
        geo = ["customer_state", "seller_geography_bucket", "single_seller_state"]
        self.assertEqual(spec["Timing"]["columns"], clock)
        self.assertEqual(spec["Geo"]["columns"], clock + geo)
        np.testing.assert_allclose(g.f.baseline(0, 1, 0), [0, 1, 0, 1, 0], atol=1e-12)
        with self.assertRaises(ValueError):
            g.f.baseline(0, 1, -1)

    def test_04_independent_logistic_calculation(self):
        # Numeric boundary checks only. These are never used as evaluation data.
        for spec in g.load_frozen()["models"].values():
            values = [0, 1, 0, 1, math.log(3)]
            for geo in (["SP", "same_state", "SP"], ["unseen"] * 3):
                terms = [(value - mean) * weight / scale for value, mean, weight, scale
                         in zip(values, spec["means"], spec["time_weights"], spec["scales"], strict=True)]
                for field, category in zip(spec["columns"][5:], geo):
                    terms.append(spec["category_weights"][field].get(category, 0.0))
                expected = 1 / (1 + math.exp(-spec["intercept"] - math.fsum(terms)))
                actual = g.freeze.predict(spec, np.array([values + geo], dtype=object))
                self.assertAlmostEqual(float(actual[0]), expected, places=12)

    def test_05_ties_preserve_capacity(self):
        weights = g.allocation(np.array([0.9, 0.6, 0.6, 0.1]), 2)
        np.testing.assert_allclose(weights, [1, 0.5, 0.5, 0])
        np.testing.assert_allclose(g.allocation(np.full(10, 0.5), 1), np.full(10, 0.1))

    def test_06_invalid_scores_rejected(self):
        for invalid in (np.nan, np.inf, -0.1, 1.1):
            with self.subTest(score=invalid), self.assertRaises(ValueError):
                g.allocation(np.array([0.3, invalid]), 1)

    def test_07_pending_outcomes_and_bounds(self):
        y = np.array([1, -1, 0, 1])
        first = g.measure(y, np.array([0.9, 0.8, 0.2, 0.1]), 2)
        second = g.measure(y, np.array([0.2, 0.8, 0.9, 0.1]), 2)
        self.assertEqual((first["lower"], first["upper"], first["recall"]), (0.5, 1.0, 0.5))
        self.assertAlmostEqual(first["brier"], (0.1**2 + 0.2**2 + 0.9**2) / 3)
        # The same pending order appears in both queues and cancels in the difference.
        np.testing.assert_allclose(g.paired(y, first, second, 2), [0.5, 0.5])

    def test_08_report_arithmetic_and_rejection(self):
        text = reference()
        months = re.split(r"(?m)^2018-0[78] \| deliveries before ", text)
        self.assertEqual(len(months), 3)
        results = {}
        for name in ("Geo", "Timing", "Prior"):
            low, high, hits = [], [], []
            for block, n, k in zip(months[1:], (6021, 6495), (602, 650), strict=True):
                header = next(s for s in block.splitlines() if s.startswith("Eligible "))
                self.assertTrue(header.startswith(f"Eligible {n:,} |") and header.endswith(f"review {k}"))
                fields = next(s.split() for s in block.splitlines() if s.startswith(name + " "))
                found, pending = map(float, fields[1:3])
                if name == "Prior":
                    # Reconstruct the unrounded expected random counts.
                    late = int(re.search(r"observed late (\d+)", header)[1])
                    unresolved = int(re.search(r"pending (\d+)", header)[1])
                    found, pending = k * late / n, k * unresolved / n
                low.append(found / k)
                high.append((found + pending) / k)
                hits.append(found)
            fields = next(s.split() for s in months[0].splitlines() if s.startswith(name + " ")
                          and "%" in s)
            results[name] = (sum(low) / 2, sum(high) / 2)
            self.assertEqual(fields[1:4], [f"{sum(low)/2:.3%}", f"{sum(high)/2:.3%}", f"{sum(hits):.2f}"])
        for benchmark in ("Timing", "Prior"):
            self.assertLess(results["Geo"][1], results[benchmark][0])


def replay():
    saved = g.load_frozen()
    archived = reference()
    result = g.evaluate(saved).strip()
    if result != archived:
        a, b = result.splitlines(), archived.splitlines()
        line = next((i for i, pair in enumerate(zip(a, b), 1) if pair[0] != pair[1]),
                    min(len(a), len(b)) + 1)
        raise ValueError(f"Replay differs at report line {line}. Check CSVs and runtime versions.")
    if g.f.digest(g.freeze.MODEL) != MODEL_SHA or reference() != archived:
        raise ValueError("Input artifacts changed during replay.")
    return "PASS | Replay matched the archived report for 12,516 orders and 1,252 review slots."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="Also repeat the frozen evaluation on local CSVs.")
    args = parser.parse_args()
    versions = f"Python {platform.python_version()} | numpy {np.__version__} | scikit-learn {sklearn.__version__}"
    print("Checking V1 and its MLflow files...", flush=True)
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FrozenEvaluation)
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    lines = ["OLIST | Stage 8A | Frozen V1 reproducibility", versions, stream.getvalue().strip()]
    ok = result.wasSuccessful()
    if not ok:
        lines.append("FAIL | Fix the checks above before replay. No archived results replaced.")
    elif args.replay:
        print("Replaying the existing V1 test using local CSVs...", flush=True)
        try:
            lines.append(replay())
        except Exception as exc:
            ok = False
            lines.append(f"FAIL | {type(exc).__name__} | {exc}")
    else:
        lines.append("Checks only. CSV replay was not requested. Use --replay for full verification.")
    lines.append("V1 remains rejected. No fitting, policy changes, or independent V2 test.")
    text = "\n".join(lines) + "\n"
    print(text)
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(OUTPUT)
    print("Saved", OUTPUT)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
