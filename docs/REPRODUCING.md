# Reproducing the Olist study

Choose how much to reproduce. The dashboard runs from aggregate results. Recomputing the research requires the original dataset. The examples use PowerShell in the repository root on Windows.

## 1. Inspect the snapshot with Python alone

~~~powershell
py -3.12 .\scripts\check_release.py
~~~

This verifies the shipped files against a manifest, checks the frozen model and source fingerprints, and checks the inputs for the two Docker images. In a Git repository it also checks the index and ignore rules. The manifest is a consistency check for this release. An intentional source edit changes the result. It is not an independent signature or a complete scan for secrets.

For the interactive demo use the [Docker guide](STAGE11_DOCKER.md). To run natively instead, install the [API](STAGE9_API.md) first, then start the [dashboard](STAGE10_DASHBOARD.md). Ports 8059 and 8510 belong to the native apps. The Docker demo publishes 18059 and 18510. Run a single Docker copy at a time because both copies would share the same Compose project name.

The optional workflow in [.github/workflows](../.github/workflows/verify.yml) is manually triggered. It checks the snapshot and runs the API suite. It does not rebuild the research data.

## 2. Inspect archived experiment runs

~~~powershell
py -3.12 .\scripts\run_stage7a.py --setup
py -3.12 .\scripts\run_stage7a.py --ui
~~~

The first command sets up a separate MLflow environment and imports the historical metrics and artifacts into a local store. The run times reflect import time. The second serves the [experiment UI](http://127.0.0.1:5055/). Stop the UI with Ctrl+C. The import and the service use no raw orders.

## 3. Replay the frozen evaluation

Download the [Olist source dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under its source terms. Extract all nine CSV files directly under data/raw/ without editing or re-saving them. The filenames and counts are in the [quality report](../reports/data_quality_report.md). Keep all order-level files local. Complete the MLflow import above before running the reproducibility tests.

~~~powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r .\config\requirements-research.txt
& $python .\tests\test_stage8a.py --replay
~~~

The [original test run](verification/stage8a_reproducibility.txt) records Python 3.12.10, NumPy 2.6.0 and scikit-learn 1.8.0. The replay scores the 12,516 eligible orders in memory and checks the archived report. Omit --replay to run just the eight regression tests without raw data. To regenerate the separate monitoring simulation from CSVs, run the following in a working copy.

~~~powershell
& $python .\scripts\run_stage8b.py
~~~

## 4. Rebuild the research pipeline in a separate working copy

Research scripts write local files and some replace aggregate reports. Keep the downloaded release intact as a reference. Use a fresh Git clone, or initialize the extracted research copy with **git init -b main** to enable the data ignore checks. Use the raw CSVs and Python environment from section 3.

The SQL workflow assumes PostgreSQL 18 on localhost port 5432. In a fresh database named **olist_delivery_risk**, the login **olist_dev** owns the database and the **raw**, **staging** and **analytics** schemas. The raw import creates new tables and is intended for an empty schema. Enter credentials at the local psql prompt. Do not put passwords in this repository. Skip the import if the tables already exist.

Run each step separately. Stop at the first error. The import runner loads SQL files 01–03 in one transaction.

~~~powershell
& $python .\scripts\audit_data.py
& $python .\scripts\check_stage1.py
& $python .\scripts\run_stage23.py
$psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"
$db = @("-X","-h","localhost","-p","5432","-U","olist_dev","-d","olist_delivery_risk","-v","ON_ERROR_STOP=1","-P","pager=off")
& $psql @db -f sql/04_timestamp_checks.sql
& $psql @db -1 -f sql/05_staging_checked.sql -f sql/06_validate_checked.sql
& $psql @db -f sql/07_temporal_checked.sql
& $psql @db -f sql/08_training_checked.sql
& $python .\scripts\export_training_checked.py
~~~

The last script uses SQL file 09. Compare the output with the [staging checks](../reports/stage24b.txt) and [training export](../reports/stage3c_export_validation.txt). The 70,844 training approvals include 2,567 with unknown outcomes at the cutoff. The first fit uses the 63,998 mature orders approved through March.

~~~powershell
foreach ($step in "analyze_stage3c","build_stage3d","check_stage4a","build_stage4b","run_stage5a","run_stage5b","run_stage5c","run_stage5d","run_stage5e") {
    & $python ".\scripts\$step.py"
    if ($LASTEXITCODE -ne 0) { throw "Stopped at $step" }
}
~~~

The original fit in **run_stage5f.py** records the runtime, preprocessing, source fingerprints and coefficients. A refit can differ across environments. It refuses to replace a different frozen result. Preserve the bundled model and its line endings for the historical evaluation. Use the following only with that artifact.

~~~powershell
foreach ($step in "run_stage5g","run_stage6a","run_stage6b","run_stage6c","run_stage6d") {
    & $python ".\scripts\$step.py"
    if ($LASTEXITCODE -ne 0) { throw "Stopped at $step" }
}
~~~

Stage 5G reproduces the original July–August result. Stages 6A–6B examine the failure. Stages 6C–6D explore the promised-date hypothesis on earlier months. Replaying these analyses cannot create a fresh holdout.
