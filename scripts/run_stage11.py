"""Build, test and manage the local Docker Compose demo using Python 3.12."""
import argparse
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'reports' / 'stage11_docker_checks.txt'
PROJECT = "olist-stage11"
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", "compose.stage11.yaml"]
SNAPSHOT = {
    "stage5g_holdout.txt": "9de9c80f067629fcf1b0df41a237dc89ed1d12fc9ef8c047e52bfab5e0832e6a",
    "stage6c_promise_study.txt": "505ae60ad243d5c4cf0f1a7b1593f9ec801c67cb03c31d997c717ad402931677",
    "stage6d_june_replay.txt": "29875598a87ca4c96d78ce5a9dae5d09d32940de69c676fa3cae602105bdab27",
    "stage8b_monitoring.json": "074a6e371b9f03d7250bd4972cb06aea7c7ca843eee1e688ab7191db2015f757",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_files():
    require((ROOT / "compose.stage11.yaml").is_file(), "Extract Stage 11 in the original project root.")
    for service in ("api", "dashboard"):
        dockerfile = ROOT / "docker/stage11" / (service + ".Dockerfile")
        copied = set()
        for line in dockerfile.read_text(encoding="utf-8").splitlines():
            if line.startswith("COPY "):
                copied.update(line.split()[1:-1])
        patterns = Path(str(dockerfile) + ".dockerignore").read_text(encoding="utf-8").splitlines()
        require(patterns and patterns[0] == "**" and set(patterns[1:]) == {"!" + x for x in copied},
                f"Check the {service} build allowlist.")
        for item in sorted(copied):
            path = ROOT / item
            require(path.is_file() and path.resolve().is_relative_to(ROOT.resolve()), f"Missing or unexpected file {item}")
    for name, expected in SNAPSHOT.items():
        text = (ROOT / "reports" / name).read_text(encoding="utf-8-sig").strip()
        require(hashlib.sha256(text.encode()).hexdigest() == expected,
                f"Check reports/{name}. The original Stage 9 snapshot is required.")


def run(argv, *, capture=True, seconds=90, combine=False):
    result = subprocess.run(argv, cwd=ROOT, timeout=seconds,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.STDOUT if combine else (subprocess.PIPE if capture else None),
                            encoding="utf-8", errors="replace")
    if result.returncode:
        if capture:
            print((result.stderr or result.stdout or "").strip()[-1800:], file=sys.stderr)
        raise RuntimeError(f"{' '.join(argv[:8])} failed. See the terminal for details.")
    return result.stdout.strip() if capture else ""


def docker_ready():
    require(shutil.which("docker"),
            "Docker CLI missing. Install or open Docker Desktop for Windows, then restart VS Code.")
    version = run(["docker", "compose", "version", "--short"])
    host = os.getenv("DOCKER_HOST") or run(["docker", "context", "inspect", "--format",
                                          "{{.Endpoints.docker.Host}}"])
    require(host.startswith(("npipe://", "unix://")),
            "Select the local Docker Desktop Linux context before running the demo.")
    try:
        engine = run(["docker", "info", "--format", "{{.OSType}}"], seconds=40)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Start Docker Desktop and wait for the Linux engine to be ready.") from exc
    require(engine == "linux", "Select Linux containers in Docker Desktop.")
    run(COMPOSE + ["config", "--quiet"])
    return version


def request(port, path, status=200):
    conn = HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        conn.request("GET", path)
        reply = conn.getresponse()
        body = reply.read()
        require(reply.status == status, f"HTTP {reply.status} for {path}, expected {status}.")
        return body
    finally:
        conn.close()


def live_checks(api, ui):
    health = json.loads(request(api, "/health"))
    require(health.get("verified_reports") == 4 and health.get("status") == "ok", "Invalid API health.")
    decision = json.loads(request(api, "/api/v1/decision"))
    require(decision["v1"] == "rejected" and decision["v2"] == "research_only"
            and decision["operational_use"] is False, "Unexpected model decision.")
    request(api, "/predict", 404)
    require(b"Delivery risk research" in request(api, "/"), "API console unavailable.")
    require(request(ui, "/_stcore/health").strip() == b"ok" and b"<html" in request(ui, "/").lower(),
            "Dashboard HTTP health check failed.")
    signals = json.loads(request(api, "/api/v1/monitoring/2018-08"))
    aug = json.loads(request(api, "/api/v1/outcomes/2018-08"))["metrics"]
    require(signals["current"]["review_slots"] == 661 and aug["slots"] == 650 and aug["missed"] == 385,
            "The two August cohorts do not reconcile.")


def in_container_checks():
    # Both test suites use real archived evidence. The dashboard calls the api service by DNS.
    test = run(COMPOSE + ["exec", "-T", "api", "python", "-m", "unittest", "discover",
                          "-s", "tests", "-p", "test_stage9_api.py", "-v"], combine=True, seconds=180)
    require("Ran 10 tests" in test and "OK" in test.splitlines(), "API checks incomplete.")
    result = run(COMPOSE + ["exec", "-T", "dashboard", "python", "/app/tests/check_stage10.py"], seconds=180)
    require(len(re.findall(r"^PASS \|", result, flags=re.M)) == 10, "Dashboard checks incomplete.")
    return "PASS | All 10 API tests passed.\n" + result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=["up", "check", "preflight", "down", "status"], default="up")
    parser.add_argument("--api-port", type=int, default=18059)
    parser.add_argument("--ui-port", type=int, default=18510)
    args = parser.parse_args()
    if not (1024 <= args.api_port <= 65535 and 1024 <= args.ui_port <= 65535 and args.api_port != args.ui_port):
        parser.error("Choose two distinct ports from 1024 to 65535.")
    os.environ.update(OLIST_API_PUBLIC_PORT=str(args.api_port), OLIST_DASHBOARD_PUBLIC_PORT=str(args.ui_port),
                      COMPOSE_DISABLE_ENV_FILE="1")
    lines = ["OLIST | Stage 11 | Local Docker Compose | " + args.action]
    write = args.action in ("up", "check", "preflight") and REPORT.parent.is_dir()

    def log(line):
        print(line, flush=True)
        lines.append(line)
        if write:
            temp = REPORT.with_suffix(".tmp")
            temp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            temp.replace(REPORT)

    try:
        if args.action in ('down', 'status'):
            docker_ready()
            run(COMPOSE + ["down" if args.action == "down" else "ps"], capture=False)
            return 0
        log("Checking original reports and application files.")
        verify_files()
        log("PASS | Four report digests and both image input lists verified.")
        log("PASS | Local Linux Docker engine and Compose " + docker_ready() + " available. Compose file valid.")
        if args.action == 'preflight':
            log("PREFLIGHT ONLY | No images built or services tested.")
            return 0
        if args.action == "up":
            log("Building the two images and waiting for their health checks.")
            run(COMPOSE + ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
                capture=False, seconds=2400)
        for service in ("api", "dashboard"):
            cid = run(COMPOSE + ["ps", "-q", service])
            require(re.fullmatch("[0-9a-f]{12,64}", cid), f"Expected one running {service} container.")
            state = run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid])
            require(state == "healthy", f"{service} is {state}.")
            log(f"PASS | {service} container healthy.")
        live_checks(args.api_port, args.ui_port)
        log("PASS | Published HTTP endpoints, decisions, August totals and absence of /predict verified.")
        log(in_container_checks())
        log("PASS | Both container test suites completed. Stage 11 verified.")
        log(f"Dashboard http://127.0.0.1:{args.ui_port}/")
        log(f"API http://127.0.0.1:{args.api_port}/")
        return 0
    except (OSError, KeyError, ValueError, HTTPException, RuntimeError, subprocess.SubprocessError) as exc:
        log(f"FAIL | {exc}")
        log("Resolve the issue and rerun. No existing local Python processes were stopped.")
        return 1
    finally:
        if write:
            print("Report:", REPORT)


if __name__ == "__main__":
    sys.exit(main())
