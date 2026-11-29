"""Planned BDR hires stated above the segment level reach the forward model on a generated company:
the hires are allocated to segments, so they source; AE teams are untouched."""

from datetime import date

import numpy as np

from engine.harness.contract.plan import PlanLine, PlanLines
from engine.harness.planning.forecast import (
    ForecastOptions,
    default_horizon_months,
    forecast,
)
from engine.harness.planning.plan_assumptions import model_shape, plan_assumptions
from engine.harness.tests.test_synth_plan import PLAN_DATE
from engine.harness.tests.tieout_support import world

MONTHS = [f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}-01" for m in range(2, 14)]


def test_two_planned_bdrs_raise_bdr_arrivals_and_leave_the_ae_teams_alone():
    w = world()
    as_of = date.fromisoformat(PLAN_DATE) if isinstance(PLAN_DATE, str) else PLAN_DATE
    known = f"{as_of}T23:59:59Z"
    shape = model_shape(w.snapshot, w.roster, as_of, known)
    employed = shape.employed[("BDR", None)]
    values = [employed, employed] + [employed + 2] * 10
    plan = PlanLines(
        "FY25-v1",
        known,
        tuple(
            PlanLine(
                "FY25-v1", "provisional_planned_heads", "role=BDR", m, v, "count",
                "input", "Plan author", f"{as_of}T14:00:00Z",
            )
            for m, v in zip(MONTHS, values, strict=True)
        ),
    )  # fmt: skip
    pa = plan_assumptions(plan, w.evidence, shape, as_of)
    assert not pa.unused
    hires = [
        r
        for r in pa.assumptions.get("heads", "*").payload.requisitions
        if r.req_id.startswith("PLAN-BDR")
    ]
    assert len(hires) == 2 and all(r.segment for r in hires)

    run = lambda a: forecast(
        w.snapshot,
        w.deals,
        w.roster,
        a,
        as_of,
        default_horizon_months(as_of),
        ForecastOptions(),
    )
    base, planned = run(w.evidence), run(pa.assumptions)
    bdr = [i for i, lane in enumerate(base.lanes) if "BDR" in lane]
    before, after = (
        np.nansum(base.arrivals[bdr], axis=0),
        np.nansum(planned.arrivals[bdr], axis=0),
    )
    assert after.sum() > before.sum() and (after >= before - 1e-9).all()
    assert (after[-3:] > before[-3:]).all()  # after they ramp
    ae = [i for i, t in enumerate(base.teams) if t.startswith("AE")]
    for name in ("capacity", "ramped_heads", "heads"):
        a, b = getattr(base, name), getattr(planned, name)
        assert np.array_equal(a[ae], b[ae], equal_nan=True), name
    # utilization is open stock over that unchanged capacity: more opportunities can only raise it
    ua, ub = base.utilization[ae], planned.utilization[ae]
    assert np.all((ub >= ua - 1e-9) | np.isnan(ua) | np.isnan(ub))
