# Olist · Stage 10 · Streamlit delivery risk review

This dashboard calls the Stage 9 FastAPI service over local HTTP. The service verifies the four historical reports on startup. Streamlit displays the returned aggregates and offers a JSON download for the current view. It has no access to new customer orders or a production scoring endpoint.

## Windows setup

Use a PowerShell terminal in the repository root.

```powershell
py -3.12 .\scripts\run_stage10.py --setup
```

The initial download requires internet access. The new .olist-dashboard environment is separate from the model, MLflow and FastAPI environments. The launcher uses the existing API on port 8059 or starts the installed Stage 9 app if the port is free. It verifies the service identity and runs ten checks before starting the dashboard.

Open [the dashboard](http://127.0.0.1:8510/) after the startup check passes. Leave the terminal open. Press Ctrl+C to close the dashboard. An independently started API stays open.

## Repeat runs

Start the dashboard again without reinstalling packages.

```powershell
py -3.12 .\scripts\run_stage10.py
```

To test and exit, use the following command. This also starts and stops a temporary dashboard.

```powershell
py -3.12 .\scripts\run_stage10.py --check
```

If a port is occupied by another application, use alternate ports. Open the new address printed by the launcher.

```powershell
py -3.12 .\scripts\run_stage10.py --api-port 8060 --port 8511
```

Check reports/stage10_dashboard_checks.txt for the latest result. If package installation or startup fails before a new report is written, use the error from the terminal. Stage 9 must be installed with its original reports. No PostgreSQL server or MLflow UI is needed at runtime.

## Portfolio walkthrough

1. **Final evaluation** shows the original V1 test. Compare its upper bound with the lower bound for random review. The difference survives uncertainty about pending outcomes. Sampling uncertainty is a separate question.
2. **Monitoring replay** opens with August. Lower the score shift threshold from 0.10 to 0.05. The alert changes while scores stay fixed. The thresholds are retrospective examples.
3. Reveal the outcomes. Explain why the 661 simulated review slots among scorable approvals differ from the 650 slots in the original eventually delivered cohort. Avoid comparing late counts between those queues.
4. **V2 research** compares matched configurations using the two earlier development periods. The additional detections are historical. An independent evaluation with reliable promise timestamps and sufficient short-deadline orders remains necessary.

## Source guide

- scripts/run_stage10.py manages the port checks, isolated installation and service lifecycle.
- dashboard/stage10/evidence_client.py retrieves aggregate JSON from a loopback address.
- dashboard/stage10/review.py defines the three Streamlit views.
- dashboard/stage10/.streamlit/config.toml supplies the local theme and server settings.
- tests/check_stage10.py tests responses and interface interactions with AppTest.

The Streamlit version is pinned. Its indirect dependencies are resolved during installation. Keep the dashboard local. Authentication and external deployment are outside this project stage.
