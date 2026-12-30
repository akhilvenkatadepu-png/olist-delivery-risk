"""Run from the Olist project root with scripts/run_stage9.py."""
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
from pydantic import Field

from .olist_evidence import (
    ROOT, Decision, Month, Outcome, Record, Signals, Stage, Study, load_evidence,
)


class Health(Record):
    status: str
    verified_reports: int
    version: str


class Evaluation(Record):
    population: str = 'Stage 5G retrospective cohort of eligible eventually delivered orders.'
    metrics: Outcome
    recall: float = Field(ge=0, le=1)
    expected_random_confirmed: float
    note: str = ('Different queue from the approval simulation. Pending outcomes contribute '
                 'to upper bounds only. These ranges do not measure sampling uncertainty.')


def create_app(folder: Path = ROOT / 'reports') -> FastAPI:
    # Fail at startup, before publishing an inconsistent result.
    studies, snapshot = load_evidence(folder)
    current = {row.period: row for row in snapshot.inputs[1:]}
    delayed = {row.month: row for row in snapshot.outcomes}
    page = Path(__file__).with_name('olist_console.html').read_text(encoding='utf-8')
    app = FastAPI(title='Olist delivery risk | Evidence API', version='1.0.0',
                  description='Historical evaluation and monitoring. All proportions are fractions '
                              'unless labelled pp (percentage points). V1 rejected. V2 research only.',
                  redoc_url=None)

    @app.get('/', include_in_schema=False, response_class=HTMLResponse)
    def home():
        return page

    @app.get('/health', tags=['Service'])
    def health() -> Health:
        """Report whether the four local reports loaded successfully at startup."""
        return Health(status='ok', verified_reports=len(studies) + 1, version=app.version)

    @app.get('/api/v1/decision', tags=['Evidence'])
    def decision() -> Decision:
        """Read the model decisions and remaining evidence gaps."""
        return Decision()

    @app.get('/api/v1/experiments/{stage}', tags=['Evidence'], response_model_exclude_none=True)
    def experiment(stage: Stage) -> Study:
        """Compare runs within 5G (final V1), 6C (six development months) or 6D (June)."""
        return studies[stage]

    @app.get('/api/v1/monitoring/{month}', tags=['Monitoring'], response_model_exclude_none=True)
    def monitoring(
        month: Month,
        short_limit_pp: Annotated[float, Query(gt=0, le=100, allow_inf_nan=False,
                                             description='Absolute change in percentage points')] = 5,
        score_limit: Annotated[float, Query(gt=0, le=1, allow_inf_nan=False,
                                          description='Total variation in binned score shares')] = 0.10,
    ) -> Signals:
        """Inspect inputs without delivery labels. Thresholds do not change historical scores."""
        row = current[month]
        min_share = snapshot.illustrative_limits['min_route_share_for_zero_review_alert']
        uncovered = [name for name, route in row.routes.items()
                     if route.orders >= min_share * row.scored and route.review_slots == 0]
        return Signals(month=month, reference=snapshot.inputs[0].period, current=row,
                       score_bin_edges=snapshot.score_bin_edges, short_limit_pp=short_limit_pp,
                       score_limit=score_limit, short_shift_alert=abs(row.short_change_pp) >= short_limit_pp,
                       score_shift_alert=row.score_total_variation >= score_limit,
                       uncovered_routes=uncovered,
                       input_issues=any(row.issues.values()) or any(row.unseen_categories.values()))

    @app.get('/api/v1/outcomes/{month}', tags=['Monitoring'])
    def outcomes(month: Month) -> Evaluation:
        """Read the locked, delayed outcomes for the separate 5G evaluation population."""
        row = delayed[month]
        return Evaluation(metrics=row, recall=row.found / row.late,
                          expected_random_confirmed=row.random_low * row.slots)

    return app
