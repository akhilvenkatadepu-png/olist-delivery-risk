"""Install in a local virtual environment, test the API and serve on loopback."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / '.olist-api'
PY = ENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
REPORT = ROOT / 'reports' / 'stage9_api_checks.txt'
LOCK = ROOT / 'config' / 'requirements-stage9.txt'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--setup', action='store_true', help='Install or repair the separate API environment')
    parser.add_argument('--check', action='store_true', help='Run the checks without starting a server')
    parser.add_argument('--port', type=int, default=8059)
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error('Use py -3.12 to match the verified project.')
    if not 1024 <= args.port <= 65535:
        parser.error('Choose a port between 1024 and 65535.')
    if not REPORT.parent.is_dir():
        parser.error('Extract the archive into the Olist project root beside the reports folder.')
    if args.setup:
        print('Setting up the API environment in .olist-api ...', flush=True)
        if not PY.exists():
            venv.EnvBuilder(with_pip=True).create(ENV)
        ignore = ENV / '.gitignore'
        if not ignore.exists():
            ignore.write_text('*\n', encoding='utf-8')
        subprocess.run([str(PY), '-m', 'pip', 'install', '--disable-pip-version-check',
                        '-r', str(LOCK)], cwd=ROOT, check=True)
    if not PY.is_file():
        parser.error('Run this script with --setup once.')
    print('Running the API tests against the archived reports ...', flush=True)
    result = subprocess.run([str(PY), '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests',
                             '-p', 'test_stage9_api.py', '-v'], cwd=ROOT, encoding='utf-8',
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    success = result.returncode == 0 and 'Ran 10 tests' in result.stdout
    status = 'PASS' if success else 'FAIL'
    message = ('OLIST | Stage 9 | FastAPI checks\n' + result.stdout +
               f'\n{status} | API tests only. HTTP startup is a separate step.\n')
    temp = REPORT.with_suffix('.tmp')
    temp.write_text(message, encoding='utf-8')
    temp.replace(REPORT)
    print(message, 'Saved', REPORT, flush=True)
    if not success:
        return 1
    if args.check:
        return 0
    print(f'After startup open http://127.0.0.1:{args.port}/ in your browser. Ctrl+C stops it.', flush=True)
    try:
        return subprocess.call([str(PY), '-m', 'uvicorn', 'src.api.olist_app:create_app', '--factory',
                                '--host', '127.0.0.1', '--port', str(args.port)], cwd=ROOT)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Setup or launch failed. See the first error above. {exc}')
