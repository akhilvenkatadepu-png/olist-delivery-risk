"""Load one reviewed snapshot into typed, public, aggregate-only records."""
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[2]
FROZEN = '34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee'
FILES = {
    '5G': ('stage5g_holdout.txt', '9de9c80f067629fcf1b0df41a237dc89ed1d12fc9ef8c047e52bfab5e0832e6a'),
    '6C': ('stage6c_promise_study.txt', '505ae60ad243d5c4cf0f1a7b1593f9ec801c67cb03c31d997c717ad402931677'),
    '6D': ('stage6d_june_replay.txt', '29875598a87ca4c96d78ce5a9dae5d09d32940de69c676fa3cae602105bdab27'),
    '8B': ('stage8b_monitoring.json', '074a6e371b9f03d7250bd4972cb06aea7c7ca843eee1e688ab7191db2015f757'),
}
Month = Literal['2018-07', '2018-08']
Stage = Literal['5G', '6C', '6D']


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)


class Result(Record):
    configuration: str
    known_late_found: float
    pending_selected: float
    precision_lower: float = Field(ge=0, le=1)
    precision_upper: float = Field(ge=0, le=1)
    average_precision: float | None = None
    brier: float | None = None
    recall: float | None = None
    mean_prediction: float | None = None


class Study(Record):
    stage: Stage
    source: str
    period: str
    role: Literal['frozen_v1_holdout', 'development']
    eligible: int
    review_slots: int
    precision_aggregation: str
    results: list[Result]
    interpretation: str = ('Compare configurations within this study. Rates are fractions. '
                           'Counts share ties and Prior represents an expected count. '
                           'Precision bounds vary pending outcomes only.')


class Route(Record):
    orders: int
    review_slots: float


class Approval(Record):
    period: str
    approvals: int
    scored: int
    unscored: int
    issues: dict[str, int]
    unseen_categories: dict[str, int]
    short_count: int
    promise_count: int
    short_share: float
    score_mean: float
    score_p90: float
    score_histogram: list[int]
    review_slots: int
    routes: dict[str, Route]
    short_change_pp: float | None = None
    score_total_variation: float | None = None
    review_prompts: list[str] | None = Field(default=None, exclude=True)


class Outcome(Record):
    month: Month
    cutoff_exclusive: str
    eligible: int
    known: int
    pending: int
    late: int
    slots: int
    found: float
    missed: float
    precision_low: float
    precision_high: float
    random_low: float
    random_high: float
    below_random_even_at_upper_bound: bool


class Snapshot(Record):
    scope: str
    model_sha256: str
    decision: Literal['V1 rejected']
    illustrative_limits: dict[str, float]
    score_bin_edges: list[float]
    no_approval_timestamp: int
    inputs: list[Approval]
    outcomes: list[Outcome]


class Decision(Record):
    v1: Literal['rejected'] = 'rejected'
    v2: Literal['research_only'] = 'research_only'
    operational_use: Literal[False] = False
    independent_v2_test: Literal[False] = False
    model_sha256: str = FROZEN
    explanation: str = ('V1 underperformed both benchmarks in the final holdout. '
                        'The V2 hypothesis came from those errors. Verify original features at '
                        'approval and test on fresh orders before reconsidering operational use.')


class Signals(Record):
    month: Month
    population: str = 'Timestamped approvals. Score statistics use scorable orders only.'
    reference: str
    current: Approval
    score_bin_edges: list[float]
    short_limit_pp: float
    score_limit: float
    short_shift_alert: bool
    score_shift_alert: bool
    uncovered_routes: list[str]
    input_issues: bool
    note: str = ('Illustrative thresholds chosen retrospectively. Changes affect flags only. '
                 'Seller, destination and promise snapshots at approval are unverified.')


def verified_text(folder: Path, key: str) -> str:
    name, expected = FILES[key]
    try:
        text = (folder / name).read_text(encoding='utf-8-sig').strip()
    except OSError as err:
        raise ValueError(f'Cannot read reports/{name}. Check the project folder.') from err
    if hashlib.sha256(text.encode()).hexdigest() != expected:
        raise ValueError(f'reports/{name} differs from the reviewed snapshot. Check the source before importing.')
    return text


# Field order follows the first result table in each archived text report.
LOW = ('precision_lower', 'precision_upper')
COUNTS = ('known_late_found', 'pending_selected')
QUALITY = ('average_precision', 'brier')
STUDIES = {
    '5G': ('2018-07 to 2018-08', 12516, 1252, 3, LOW + COUNTS),
    '6C': ('2017-10 to 2018-03', 37873, 3787, 4, LOW + QUALITY + COUNTS),
    '6D': ('2018-06', 6094, 609, 3, COUNTS + LOW + ('recall',) + QUALITY + ('mean_prediction',)),
}


def read_study(folder: Path, key: Stage) -> Study:
    period, n, slots, count, fields = STUDIES[key]
    lines = verified_text(folder, key).splitlines()
    start = next(i + 1 for i, line in enumerate(lines) if line.startswith('Model '))
    rows = []
    for line in lines[start:start+count]:
        name, *numbers = line.split()
        values = {field: float(s[:-1]) / 100 if s.endswith('%') else float(s)
                  for field, s in zip(fields, numbers, strict=True)}
        rows.append(Result(configuration=name, **values))
    return Study(stage=key, period=period, eligible=n, review_slots=slots, source=FILES[key][0],
                 role='frozen_v1_holdout' if key == '5G' else 'development',
                 precision_aggregation='single month' if key == '6D' else 'equal-month mean',
                 results=rows)


def load_evidence(folder: Path) -> tuple[dict[str, Study], Snapshot]:
    studies = {key: read_study(folder, key) for key in STUDIES}
    snap = Snapshot.model_validate(json.loads(verified_text(folder, '8B')))
    if snap.model_sha256 != FROZEN:
        raise ValueError('Monitoring snapshot refers to a different model.')
    if [r.period for r in snap.inputs[1:]] != [r.month for r in snap.outcomes]:
        raise ValueError('Approval and evaluation month keys disagree.')
    for item in snap.inputs:
        if (item.scored + item.unscored != item.approvals
                or sum(item.score_histogram) != item.scored
                or sum(v.orders for v in item.routes.values()) != item.scored
                or sum(v.review_slots for v in item.routes.values()) != item.review_slots):
            raise ValueError('Approval or review totals disagree.')
    if (sum(x.eligible for x in snap.outcomes) != studies['5G'].eligible
            or sum(x.slots for x in snap.outcomes) != studies['5G'].review_slots
            or sum(x.found for x in snap.outcomes) != studies['5G'].results[0].known_late_found):
        raise ValueError('Archived test and monitoring totals disagree.')
    return studies, snap
