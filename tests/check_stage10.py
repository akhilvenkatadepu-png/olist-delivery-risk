"""Integration checks against the Stage 9 server selected by run_stage10.py."""
import sys
from pathlib import Path
from streamlit.testing.v1 import AppTest

HERE = Path(__file__).resolve().parents[1] / "dashboard" / "stage10"
sys.path.insert(0, str(HERE))
from evidence_client import get, verify_service


def check(condition, message):
    if not condition:
        raise ValueError(message)
    print("PASS | " + message, flush=True)


def clean(at):
    if at.exception or at.error:
        raise ValueError(str([x.value for x in [*at.exception, *at.error]]))


def main():
    verify_service()
    check(True, "Live API returned the expected model, source count and decisions")
    holdout = get('/api/v1/experiments/5G')
    check(holdout['review_slots'] == 1252 and holdout['results'][0]['known_late_found'] == 40,
          "V1 final holdout matches the archived result")
    before = get('/api/v1/monitoring/2018-08')
    after = get('/api/v1/monitoring/2018-08', score_limit=0.05, short_limit_pp=20)
    check(before['short_shift_alert'] and not before['score_shift_alert']
          and after['score_shift_alert'] and not after['short_shift_alert']
          and before['current'] == after['current'], "Scenario changes flags and leaves the scores fixed")
    aug = get('/api/v1/outcomes/2018-08')['metrics']
    july = get('/api/v1/outcomes/2018-07')['metrics']
    check(before['current']['review_slots'] == 661 and aug['slots'] == 650
          and aug['missed'] == 385 and july['pending'] == 18, "Simulated approvals and delayed outcomes stay separate")
    june = get('/api/v1/experiments/6D')['results'][-1]
    check(june['known_late_found'] == 22 and get('/api/v1/experiments/6C')['role'] == 'development',
          "Both exploratory studies are available")
    app = AppTest.from_file(str(HERE / "review.py"), default_timeout=35).run()
    clean(app)
    check(len(app.table) == 1, "Final evaluation rendered")
    app.radio[0].set_value("Monitoring replay").run()
    clean(app)
    check(len(app.slider) == 2 and not app.toggle[0].value, "Replay starts before the outcome reveal")
    app.slider[1].set_value(.05).run()
    clean(app)
    app.toggle[0].set_value(True).run()
    clean(app)
    check(len(app.subheader) == 1, "August can reveal the original evaluation")
    app.radio[1].set_value("July 2018").run()
    clean(app)
    check(not app.toggle[0].value, "Changing month hides the previous outcome")
    app.radio[0].set_value("V2 research").run()
    clean(app)
    app.radio[1].set_value("October 2017 – March 2018").run()
    clean(app)
    check(len(app.table) == 1, "Both research periods rendered")


if __name__ == "__main__":
    main()
