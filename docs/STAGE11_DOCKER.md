# Olist · Run the delivery risk study with Docker Compose

The API and dashboard run in two Linux containers on your laptop. The API reads the four aggregate reports from the original project. The dashboard calls the API over the Compose network. Neither service needs raw CSVs, saved model coefficients, PostgreSQL, MLflow or the project's local virtual environments. V1 stays rejected and V2 stays research-only.

## Start

Use Docker Desktop with its Linux engine running and Python 3.12 on the Windows host. [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) includes installation instructions and system requirements. The initial build needs internet access for the Python base image and dependencies.

Use a PowerShell terminal in the repository root.

```powershell
py -3.12 .\scripts\run_stage11.py
```

The runner first checks the application file lists and original report digests. It verifies that Docker is local and using Linux containers, validates Compose configuration, builds images and waits for health checks. It checks the published endpoints and executes the Stage 9 and 10 test suites inside the running services. Inspect reports/stage11_docker_checks.txt for the result. A passing run leaves the containers running in the background.

- [Streamlit dashboard](http://127.0.0.1:18510/)
- [FastAPI evidence console](http://127.0.0.1:18059/)
- [API health](http://127.0.0.1:18059/health)

Open Monitoring replay, select August and reveal outcomes. The broader approval simulation has 661 review slots. The original evaluation had 650 and found 21 of 406 known delays.

## Manage only this project

```powershell
py -3.12 .\scripts\run_stage11.py status
py -3.12 .\scripts\run_stage11.py check
py -3.12 .\scripts\run_stage11.py down
```

The check command repeats the tests without rebuilding. The down command stops and removes only the olist-stage11 Compose services and their project network. Images remain cached. The native API and dashboard can stay on ports 8059 and 8510.

If you encounter a port conflict, run the following command. Reuse the same port options when running check.

```powershell
py -3.12 .\scripts\run_stage11.py up --api-port 18159 --ui-port 18511
```

To diagnose a startup failure, check the first error in the terminal and the service logs.

```powershell
docker compose -p olist-stage11 -f compose.stage11.yaml logs --tail 40
```

If Docker is missing or the engine is stopped, install or open Docker Desktop. Restart the VS Code terminal after installation. Once Docker is running, repeat the Python command. The optional preflight action validates the local inputs and Docker configuration without building images. It writes a preflight-only report.

## How the two services connect

| Caller | Address | Purpose |
|---|---|---|
| Browser | 127.0.0.1 port 18510 | Dashboard |
| Browser | 127.0.0.1 port 18059 | API console and visible links |
| Dashboard container | api port 8059 | Internal HTTP requests |
| API container | 127.0.0.1 port 8059 | Internal readiness probe |
| Dashboard container | 127.0.0.1 port 8510 | Internal readiness probe |

Each container has its own loopback interface. The dashboard uses the API service name for its internal calls. The image build adjusts only the copied Stage 10 client. The originals in dashboard/stage10 remain unchanged. See [Compose networking](https://docs.docker.com/compose/how-tos/networking/) and [startup order](https://docs.docker.com/compose/how-tos/startup-order/).

Each Dockerfile has a separate build allowlist. The API image contains the four aggregate reports and the dashboard image contains no reports. Both services run under a numeric non-root user. The Streamlit dependency versions reflect the tested Linux environment. The Python 3.12 slim base tag can change. Use this locally for portfolio review. External hosting, authentication, live predictions and registries are outside this stage.
