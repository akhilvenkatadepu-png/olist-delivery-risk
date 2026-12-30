"""Stage 5A: fixed timing baseline for Olist, with May-only validation.

Save beside build_stage4b.py and check_stage4a.py. Run with Python 3.12.
No database, network access, tuning, row exports, test metrics or pickle files.
The checked Stage 4B CSVs supply training data. Local raw orders independently
verify the timing features, cohort and labels, then supply May validation.
"""
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import warnings

try:
    import numpy as np
    import sklearn
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    import build_stage4b as features
except ImportError as exc:
    sys.exit(f'Import failed: {exc}. Check scikit-learn and both Stage 4 scripts in scripts/.')

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data' / 'processed' / 'stage4b'
ORDERS = ROOT / 'data' / 'raw' / 'olist_orders_dataset.csv'
REPORT = ROOT / 'reports' / 'stage5a_baseline.txt'
MODEL = ROOT / 'models' / 'stage5a_timing.json'
START, APR, MAY, JUN, JUL = (datetime.fromisoformat(d) for d in
    ('2016-09-15', '2018-04-01', '2018-05-01', '2018-06-01', '2018-07-01'))
INPUTS = ('hour_sin', 'hour_cos', 'weekday_sin', 'weekday_cos', 'log1p_delay_hours')
require = features.require


def read_train():
    manifest = json.loads((DATA / 'manifest.json').read_text(encoding='utf-8'))
    require(tuple(manifest['baseline_features']) == INPUTS == features.BASE_COLUMNS
            and manifest['target'] == 'late_delivery' and manifest['join_key'] == 'order_id'
            and manifest['schema_version'] == 1, 'Unexpected Stage 4B definition.')
    for key, bound in [('approval_start', START), ('approval_end_exclusive', APR),
                       ('delivery_end_exclusive', MAY)]:
        require(datetime.fromisoformat(manifest[key]) == bound, 'Stage 4B dates changed.')
    for name in ('baseline.csv', 'outcomes.csv'):
        require(features.digest(DATA/name) == manifest['sha256'][name],
                f'{name} differs from the Stage 4B manifest.')
    train = {}
    with (DATA/'baseline.csv').open(encoding='utf-8-sig', newline='') as a, \
         (DATA/'outcomes.csv').open(encoding='utf-8-sig', newline='') as b:
        x, y = csv.reader(a, strict=True), csv.reader(b, strict=True)
        require(next(x, []) == ['order_id', *INPUTS] and
                next(y, []) == ['order_id', 'order_approved_at', 'late_delivery'],
                'Unexpected columns in Stage 4B files.')
        for i, (f, o) in enumerate(zip(x, y, strict=True), 2):
            require(len(f) == 6 and len(o) == 3 and f[0] == o[0] and f[0]
                    and f[0] not in train and o[2] in ('0', '1'), f'Bad training row {i}.')
            vals = tuple(map(float, f[1:]))
            stamp = datetime.fromisoformat(o[1])
            require(START <= stamp < APR and all(map(math.isfinite, vals)), 'Bad training inputs.')
            train[f[0]] = (stamp, vals, int(o[2]))
    require(len(train) == 63998 and sum(v[2] for v in train.values()) == 4891,
            'Unexpected training cohort.')
    return train, manifest


def reconcile_and_validate(train):
    # Reproduce 05_staging_checked.sql eligibility. Historical selection is
    # conditional on eventual delivery and cannot be a live order filter.
    checked, seen, validation = set(), set(), []
    train_pending = may_eligible = 0
    with ORDERS.open(encoding='utf-8-sig', newline='') as stream:
        for r in csv.DictReader(stream, strict=True):
            raw = r['order_approved_at'].strip()
            if not raw:
                continue
            approved = datetime.fromisoformat(raw)
            # Discard all out-of-scope approvals before using any outcome fields.
            if not (START <= approved < APR or MAY <= approved < JUN):
                continue
            key = r['order_id'].strip()
            require(key and key not in seen, 'Empty or duplicate order ID in selected periods.')
            seen.add(key)
            actual = r['order_delivered_customer_date'].strip()
            due = r['order_estimated_delivery_date'].strip()
            if r['order_status'].strip() != 'delivered' or not actual or not due:
                continue
            delivered = datetime.fromisoformat(actual)
            promised = datetime.fromisoformat(due).date()
            if delivered <= approved or promised < approved.date():
                continue
            is_train = approved < APR
            if is_train and delivered >= MAY:
                train_pending += 1
                continue
            if not is_train:
                may_eligible += 1
                require(key not in train, 'Training and validation overlap.')
                if delivered >= JUL:
                    continue  # No late/on-time label calculated for pending orders.
            bought = datetime.fromisoformat(r['order_purchase_timestamp'].strip())
            delay = (approved - bought).total_seconds() / 3600
            inputs = features.baseline(approved.hour, approved.isoweekday(), delay)
            label = int(delivered.date() > promised)
            if is_train:
                require(key in train, 'Missing Stage 4B training order.')
                stamp, x, y = train[key]
                require(stamp == approved and label == y and all(
                    math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-11)
                    for a, b in zip(x, inputs, strict=True)), 'Training row failed raw reconciliation.')
                checked.add(key)
            else:
                validation.append((inputs, label))
    require(checked == train.keys() and train_pending == 222, 'Training membership differs.')
    require(may_eligible == 6940, f'Expected 6,940 eligible May approvals. Found {may_eligible}.')
    require({v[1] for v in validation} == {0,1}, 'May labels need both classes.')
    return validation, may_eligible


def metrics(y, p):
    return (average_precision_score(y,p), roc_auc_score(y,p),
            brier_score_loss(y,p), log_loss(y,p))


def fit(train, manifest, val, eligible):
    x = np.asarray([v[1] for v in train.values()])
    y = np.asarray([v[2] for v in train.values()])
    xv, yv = np.asarray([v[0] for v in val]), np.asarray([v[1] for v in val])
    pipeline = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, solver='lbfgs',
                             class_weight=None, max_iter=1000, tol=1e-7))
    with warnings.catch_warnings():
        warnings.simplefilter('error', ConvergenceWarning)
        pipeline.fit(x, y)
    scaler, lr = pipeline.steps[0][1], pipeline.steps[1][1]
    prior = float(y.mean())
    p = pipeline.predict_proba(xv)[:,1]
    require(np.isfinite(p).all() and np.all((p>=0)&(p<=1)), 'Invalid predictions.')
    ref, model = metrics(yv, np.full(len(val), prior)), metrics(yv, p)
    version = {'python':sys.version.split()[0], 'numpy':np.__version__, 'sklearn':sklearn.__version__}
    saved = dict(versions=version, inputs=INPUTS, positive_label=1,
        transform='build_stage4b.baseline(hour, ISO weekday, approval delay in hours)',
        training_csv_sha256={k:manifest['sha256'][k] for k in ('baseline.csv','outcomes.csv')},
        transform_module_sha256=features.digest(Path(features.__file__)),
        target='late_delivery', training_approval_end_exclusive=APR.isoformat(),
        training_delivery_end_exclusive=MAY.isoformat(), mean=scaler.mean_.tolist(),
        scale=scaler.scale_.tolist(), coefficients=lr.coef_[0].tolist(),
        intercept=float(lr.intercept_[0]), prior=prior, C=1.0, solver='lbfgs')
    payload = json.dumps(saved, indent=2, allow_nan=False)+'\n'
    check = json.loads(payload)
    z = ((xv - check['mean']) / check['scale']) @ check['coefficients'] + check['intercept']
    require(np.allclose(p, np.exp(-np.logaddexp(0, -z)), rtol=1e-12, atol=1e-12),
            'Serialized parameters failed prediction parity.')
    n, late = len(yv), int(yv.sum())
    pending = eligible - n
    lines = ['OLIST | Stage 5A | Fixed timing baseline | May validation',
        f'Runtime: {version}', 'Inputs: '+', '.join(INPUTS),
        'Training rechecked against raw orders, including labels, membership and five features.',
        f'Training: {len(y):,} orders | {y.sum():,} late | rate {prior:.3%}',
        'Approvals 2016-09-15 through 2018-03-31. Deliveries before May 1. April follow-up.',
        'Validation: May 2018 approvals with delivery recorded before July 1. June follow-up.',
        f'Eligible: {eligible:,} | observed: {n:,} | pending: {pending:,} ({pending/eligible:.2%})',
        f'Observed late: {late:,} ({late/n:.3%}) | on time: {n-late:,}',
        f'Eligible late-rate bounds if all pending were on time or late: {late/eligible:.3%} to {(late+pending)/eligible:.3%}',
        '', 'Metric                   Constant prior   Logistic regression']
    for name, a, b in zip(('Average precision (+)', 'ROC AUC (+)', 'Brier score (-)', 'Log loss (-)'), ref, model):
        lines.append(f'{name:<24} {a:>14.6f} {b:>20.6f}')
    lines += [f'Average prediction          {prior:>11.3%} {p.mean():>20.3%}',
        '(+) higher is better. (-) lower is better. Metrics use observed May outcomes only.',
        'The comparator assigns every order the training late rate. Its average precision equals May prevalence.',
        'No threshold, reweighting, oversampling, tuning or candidate features.',
        'StandardScaler and logistic regression fitted on training rows only.',
        'This retrospective cohort excludes cancellations. Pending deliveries can bias metrics.',
        'Assumes purchase and approval times were available at approval. No July/August approvals evaluated.',
        'PASS | Data, fit and prediction parity checks. Predictive usefulness requires metric review.', '']
    return payload, '\n'.join(lines)


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(text)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    try:
        train, manifest = read_train()
        validation, eligible = reconcile_and_validate(train)
        model, report = fit(train, manifest, validation, eligible)
        save(MODEL, model)
        save(REPORT, report)
        print(report)
        print('Report saved to', REPORT)
        return 0
    except (ValueError, OSError, csv.Error, KeyError, TypeError, ConvergenceWarning) as exc:
        print(f'FAIL | {exc}. Ignore earlier reports and share this error.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
