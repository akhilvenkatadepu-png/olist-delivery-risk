"""Run the Streamlit evidence dashboard alongside the existing Stage 9 API."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import venv
from http.client import HTTPConnection, HTTPException

ROOT = Path(__file__).resolve().parents[1]
VIEW = ROOT / 'dashboard' / 'stage10'
ENV = ROOT / '.olist-dashboard'
EXE = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
PY = ENV / EXE
API_PY = ROOT / '.olist-api' / EXE
REPORT = ROOT / 'reports' / 'stage10_dashboard_checks.txt'
HOST = '127.0.0.1'


def occupied(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex((HOST, port)) == 0


def wait_ready(child, port, path, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError(f"Service on port {port} stopped. Check the preceding error.")
        connection = HTTPConnection(HOST, port, timeout=2)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            body = response.read()
            if response.status == 200 and body:
                return
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(.3)
    raise RuntimeError(f"Service on port {port} did not become ready.")


def stop(child):
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=6)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def setup():
    if not PY.exists():
        venv.EnvBuilder(with_pip=True).create(ENV)
    ignore = ENV / '.gitignore'
    if not ignore.exists():
        ignore.write_text('*\n', encoding='utf-8')
    subprocess.run([str(PY), '-m', 'pip', 'install', '--disable-pip-version-check',
                    '-r', str(ROOT / 'config' / 'requirements-stage10.txt')], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--setup', action='store_true', help='Install the separate dashboard environment')
    parser.add_argument('--check', action='store_true', help='Check both services then exit')
    parser.add_argument('--api-port', type=int, default=8059)
    parser.add_argument('--port', type=int, default=8510)
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error('Use py -3.12 for this project.')
    if not 1024 <= args.port <= 65535 or not 1024 <= args.api_port <= 65535 or args.port == args.api_port:
        parser.error('Choose two different ports between 1024 and 65535.')
    if not (ROOT / 'src/api/olist_app.py').is_file() or not REPORT.parent.is_dir():
        parser.error('Extract the files into the project containing Stage 9.')
    if occupied(args.port):
        parser.error(f'Port {args.port} is busy. Check for an existing dashboard or use --port 8511.')
    if args.setup:
        setup()
    if not PY.is_file():
        parser.error('First run with --setup.')
    os.environ.update(OLIST_API_PORT=str(args.api_port), STREAMLIT_BROWSER_GATHER_USAGE_STATS='false',
                      PYTHONUTF8='1')
    lines = ['OLIST | Stage 10 | Streamlit and FastAPI integration',
             f'Local ports | API {args.api_port} | Streamlit {args.port}']
    api = ui = None

    def log(message):
        print(message, flush=True)
        lines.append(message)
        temp = REPORT.with_suffix('.tmp')
        temp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        temp.replace(REPORT)

    try:
        if occupied(args.api_port):
            log('Checking the existing API service.')
        else:
            if not API_PY.is_file():
                raise RuntimeError('Run scripts/run_stage9.py --setup first.')
            log('Starting a temporary Stage 9 API.')
            api = subprocess.Popen([str(API_PY), '-m', 'uvicorn', 'src.api.olist_app:create_app', '--factory',
                                    '--host', HOST, '--port', str(args.api_port), '--log-level', 'warning'], cwd=ROOT)
            wait_ready(api, args.api_port, '/health')
        test = subprocess.run([str(PY), str(ROOT / 'tests/check_stage10.py')], cwd=VIEW,
                              encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=150)
        log(test.stdout.strip())
        if test.returncode or test.stdout.count('PASS |') != 10:
            print(test.stderr, file=sys.stderr)
            raise RuntimeError('Integration checks failed. Inspect the error above and verify the Stage 9 port.')
        ui = subprocess.Popen([str(PY), '-m', 'streamlit', 'run', 'review.py',
                               '--server.address', HOST, '--server.port', str(args.port),
                               '--server.headless', 'true', '--browser.gatherUsageStats', 'false'], cwd=VIEW)
        wait_ready(ui, args.port, '/_stcore/health')
        wait_ready(ui, args.port, '/')
        log('PASS | 10 integration checks and Streamlit HTTP startup verified.')
        print('Saved', REPORT, flush=True)
        if not args.check:
            print(f'Open http://{HOST}:{args.port}/ in your browser. Ctrl+C stops this launcher.', flush=True)
            while ui.poll() is None:
                if api is not None and api.poll() is not None:
                    raise RuntimeError('The temporary API stopped.')
                time.sleep(1)
            if ui.returncode:
                raise RuntimeError('Streamlit stopped unexpectedly.')
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        log(f'FAIL | {exc}')
        return 1
    except KeyboardInterrupt:
        print('Stopping services launched here.')
    finally:
        stop(ui)
        stop(api)
    return 0


if __name__ == '__main__':
    sys.exit(main())
