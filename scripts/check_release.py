"""Verify the portfolio snapshot offline. Does not write files or change Git."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from run_stage11 import ROOT, verify_files

FROZEN = 'models/stage5f_frozen.json'
MODEL_HASH = '34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee'
MANIFEST = 'docs/verification/snapshot.sha256'
PROTECTED = ('data/raw/example.csv', 'data/processed/test.json', '.env', '.venv/test',
             '.olist-tracking/runs.db', 'models/unreviewed.json', 'local.pem')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def main():
    expected = {MANIFEST}
    for line in (ROOT / MANIFEST).read_text(encoding='utf-8').splitlines():
        sha, name = line.split('  ', 1)
        path = ROOT / name
        require(name not in expected and path.resolve().is_relative_to(ROOT)
                and not path.is_symlink() and path.is_file(), f'Unexpected or missing file {name}')
        require(digest(path) == sha, f'File differs from the release: {name}')
        expected.add(name)
    require({'README.md', '.gitignore', '.gitattributes', FROZEN, 'scripts/check_release.py'} <= expected,
            'Incomplete file manifest.')
    print(f'PASS | {len(expected)-1} release files match the manifest.')
    verify_files()
    print('PASS | Four historical reports and both image input lists verified.')
    require(digest(ROOT / FROZEN) == MODEL_HASH, 'Frozen model changed.')
    model = json.loads((ROOT / FROZEN).read_text(encoding='utf-8'))
    for name, sha in model['source_checksums'].items():
        require(digest(ROOT / 'scripts' / name) == sha, f'Frozen source differs: {name}')
    quality = json.loads((ROOT / 'reports/data_quality_summary.json').read_text(encoding='utf-8'))
    rows = {d['filename']: d['rows'] for d in quality['datasets']}
    require(len(rows) == 9 and sum(rows.values()) == 1550922
            and rows['olist_orders_dataset.csv'] == 99441, 'Source summary mismatch.')
    print('PASS | Frozen model, source fingerprints and archived dataset totals verified.')
    if (ROOT / '.git').exists():
        indexed = set(git('ls-files', '-z').decode().split('\0')) - {''}
        extra = indexed - expected
        require(not extra, f'Files outside the release are tracked: {sorted(extra)[:5]}')
        ignored = set(git('check-ignore', '--no-index', '--', *PROTECTED).decode().splitlines())
        require(ignored == set(PROTECTED), 'Git ignore rules failed for private paths.')
        untracked = set(git('ls-files', '--others', '--exclude-standard', '-z').decode().split('\0')) - {''}
        require(untracked <= expected,
                'Extra untracked files detected. Review git status before adding anything.')
        print(f'PASS | Git ignore probes passed. {len(indexed)} files in the index.')
    else:
        extras = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob('*')
                  if p.is_file() and '__pycache__' not in p.parts
                  and p.relative_to(ROOT).as_posix() not in expected]
        require(not extras, f'Extra files in snapshot: {extras[:4]}. Check a fresh extraction.')
        print('INFO | Standalone folder. Git index checks skipped.')
    print('STAGE 12 PASS | Local snapshot verified. No upload or Git changes.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f'STAGE 12 FAIL | {exc}')
