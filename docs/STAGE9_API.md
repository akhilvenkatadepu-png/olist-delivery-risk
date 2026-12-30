# Olist delivery risk · Evaluation API

This local FastAPI application serves the original historical results. It reports which model decisions the evidence supports. It never fits a model, ranks new orders or changes the archived review queues.

## Run on Windows

Use a PowerShell terminal in the repository root.

```powershell
py -3.12 .\scripts\run_stage9.py --setup
```

The first run downloads dependencies into .olist-api and checks all endpoints. It writes reports/stage9_api_checks.txt. After application startup, open [the console](http://127.0.0.1:8059/) or [Swagger UI](http://127.0.0.1:8059/docs). Swagger UI uses external browser assets. The main console works locally after installation.

Keep the terminal open. Stop the server with Ctrl+C. These commands restart it, run only the tests, or choose an alternate port.

```powershell
py -3.12 .\scripts\run_stage9.py
py -3.12 .\scripts\run_stage9.py --check
py -3.12 .\scripts\run_stage9.py --port 8060
```

The application needs Python 3.12 and four existing report files in the project. It runs without the PostgreSQL or MLflow servers. It reads the snapshot once at startup. All four required reports are bundled.

| Required file in reports/ | Evidence |
|---|---|
| stage5g_holdout.txt | Frozen V1 test |
| stage6c_promise_study.txt | Six exploratory months |
| stage6d_june_replay.txt | Additional development month |
| stage8b_monitoring.json | Approval signals and separate delayed outcome summaries |

Each input is checked against its reviewed SHA-256 after normalizing line endings, the optional UTF-8 BOM and surrounding whitespace. Unexpected files cause a startup failure. Check the source report and project path if that happens. A new dataset or revised report requires a new review and version of the relevant parser, checksums and tests.

## A two-minute demo

1. In **Experiments**, select **5G**. V1 found 40 confirmed late orders in 1,252 review slots. The timing baseline found 52. Random review would have found about 58 on average. Precision is averaged across months with each month weighted equally.
2. In **Monitoring**, choose August. The share of orders with 0–7 days remaining increased by 19.42 percentage points compared with the pooled April–June reference. The score distribution shifted by only 0.0606 in total variation. Same-state orders received no slots.
3. Change the score threshold from 0.10 to 0.05 and click **Update alerts**. The alert changes. The scores and review decisions remain fixed. The illustrative thresholds were selected after seeing the failure.
4. In **Outcomes**, August shows 21 of 406 known delays found. The original evaluation required eventual delivery and used 650 slots. The broader approval simulation used 661. Never mix those denominators.
5. In **Decision**, explain why better exploratory results cannot establish deployment readiness. The deadline feature was proposed after examining the original test. A fresh evaluation with verified historical feature availability is still required.

## HTTP interface

Use GET on these paths. The linked JSON beneath each view is the request that populated it. Invalid supported parameters or unsupported month and stage values return HTTP 422.

| Path | Meaning |
|---|---|
| /health | Startup status and number of reports verified |
| /api/v1/decision | V1 rejection and V2 research decision |
| /api/v1/experiments/5G | Also accepts 6C and 6D |
| /api/v1/monitoring/2018-08?short_limit_pp=5&score_limit=0.10 | Also accepts 2018-07. Promise shifts use percentage points, score shifts use total variation |
| /api/v1/outcomes/2018-08 | Also accepts 2018-07. Includes delayed outcomes under the original policy |

Rates in JSON are fractions. Reference thresholds use absolute changes. No alert is evidence of causation. The approval simulation assumes originally available seller and destination snapshots. The archive cannot confirm whether dates were revised.

## Source map

- src/api/olist_evidence.py verifies the files, parses the reported tables and checks the totals.
- src/api/olist_app.py defines the GET endpoints and computes scenario flags from aggregate values.
- src/api/olist_console.html renders the local page using the same public API.
- tests/test_stage9_api.py exercises the application and tests failure cases on temporary files.
- config/requirements-stage9.txt pins the API and test dependencies.
- scripts/run_stage9.py controls installation, test reporting and Uvicorn startup.

For local use only. Keep the loopback binding. No authentication or external hosting is configured.
