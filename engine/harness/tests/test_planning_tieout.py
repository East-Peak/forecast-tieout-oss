"""The plan tie-out on a generated development company: the plan's own inputs run through the forward
model at the freeze date, against the plan's target and checks."""

import dataclasses
from datetime import datetime
from functools import cache

import numpy as np
import pytest

from engine.harness.contract.plan import PlanLine, PlanLines
from engine.harness.evidence.plan_reader import read_plan_lines
from engine.harness.planning.forecast import (
    check_flow,
    default_horizon_months,
    fiscal_year_bookings,
)
from engine.harness.planning.plan_assumptions import model_shape, plan_assumptions
from engine.harness.planning.tieout import tie_out
from engine.harness.tests.test_synth_plan import PLAN_DATE
from engine.harness.tests.tieout_support import world

END_OF_DAY = datetime(2025, 1, 24, 23, 59, 59)


@cache
def plan_of(variant="demand_limited", seed=1, through_end=False) -> PlanLines:
    return read_plan_lines(
        world(variant, seed, through_end).store, "FY25-v1", END_OF_DAY
    )


def run(
    plan: PlanLines | None = None,
    variant="demand_limited",
    seed=1,
    through_end=False,
    **kw,
):
    w = world(variant, seed, through_end)
    return tie_out(
        w.snapshot,
        w.deals,
        w.roster,
        plan or plan_of(variant, seed, through_end),
        w.evidence,
        PLAN_DATE,
        **kw,
    )


@cache
def base():
    return run()


def scaled(x, factor: float) -> float:
    """The line's value times `factor`, a whole number of cents when the line is money."""
    return round(x.value * factor) if x.unit == "cents" else x.value * factor


def restated(
    plan: PlanLines, role: str, factor: float, metric: str | None = None
) -> PlanLines:
    return dataclasses.replace(
        plan,
        lines=tuple(
            dataclasses.replace(x, value=scaled(x, factor))
            if x.role == role and metric in (None, x.metric)
            else x
            for x in plan.lines
        ),
    )


def stated(metric, lane, period, value, role, unit="cents"):
    return PlanLine(
        "FY25-v1",
        metric,
        lane,
        period,
        value,
        unit,
        role,
        "test",
        "2025-01-24T12:00:00Z",
    )


def with_lines(plan: PlanLines, drop, *added: PlanLine) -> PlanLines:
    """The plan without the lines `drop(line)` selects, plus `added`."""
    kept = tuple(x for x in plan.lines if not drop(x))
    return dataclasses.replace(plan, lines=(*kept, *added))


def with_targets(*targets) -> PlanLines:
    """The seed's plan with its bookings targets replaced by (lane, period, cents) lines."""
    return with_lines(
        plan_of(),
        lambda x: x.role == "target",
        *(stated("bookings", lane, period, cents, "target") for lane, period, cents in targets),
    )  # fmt: skip


def test_a_target_month_beyond_the_default_horizon_extends_the_run_not_zero():
    t = run(with_targets(("segment=SMB", "2028-06-01", 5_000_00)))
    assert "2028-06" in t.forecast.months
    cell = t.months[0]
    i = t.forecast.months.index("2028-06")
    smb = [j for j, lane in enumerate(t.forecast.lanes) if "segment=SMB" in lane]
    assert cell.implied_cents == round(float(t.forecast.bookings[smb, i].sum()) * 100)
    assert cell.implied_cents > 0


def test_a_passed_horizon_that_does_not_cover_a_target_month_is_an_error():
    with pytest.raises(ValueError, match="horizon.*2025-12|2025-12.*horizon"):
        run(with_targets(("segment=SMB", "2025-12-01", 5_000_00)), horizon=3)


def test_a_check_month_beyond_a_passed_horizon_is_not_compared_never_zero():
    plan = with_lines(
        plan_of(),
        lambda x: False,
        stated("won_deals", "segment=SMB", "2028-06-01", 4.0, "check", "count"),
    )
    horizon = default_horizon_months(PLAN_DATE)
    beyond = next(
        c for c in run(plan, horizon=horizon).checks if c.period == "2028-06-01"
    )
    assert beyond.implied is None and beyond.difference is None
    assert "not a forecast month" in beyond.note
    derived = next(c for c in run(plan).checks if c.period == "2028-06-01")
    assert derived.implied is not None  # no horizon passed: the run reaches the check


MARCH = "2025-03-01"
PROGRAMS = {"A": 10.0, "B": 20.0, "C": 12.5}


def mql_run(*lines):
    """The seed's plan with its MQL check lines replaced by (lane, value) lines of March 2025."""
    plan = with_lines(
        plan_of(),
        lambda x: x.metric == "mqls",
        *(stated("mqls", lane, MARCH, v, "check", "count") for lane, v in lines),
    )
    return run(plan)


def mql_checks(t):
    return {c.lane: c for c in t.checks if c.metric == "mqls"}


def forecast_mqls(t, segment=None):
    i = t.forecast.months.index("2025-03")
    rows = [
        j
        for j, lane in enumerate(t.forecast.lanes)
        if segment is None or f"segment={segment};" in lane
    ]
    return float(np.nansum(t.forecast.mqls[rows, i]))


def programs(prefix="program="):
    return [(f"{prefix}{name}", v) for name, v in PROGRAMS.items()]


SUMMED = "* (summed over programs)"


def test_a_program_check_has_no_implied_value_and_says_why():
    got = mql_checks(mql_run(*programs()))
    for name in PROGRAMS:
        c = got[f"program={name}"]
        assert c.implied is None and "program" in c.note


def test_programs_with_no_stated_total_are_not_compared_with_all_mql_lanes():
    got = mql_checks(mql_run(*programs()))[SUMMED]
    assert got.stated == sum(PROGRAMS.values())
    assert got.implied is None and "complete" in got.note and "total" in got.note


def test_a_stated_total_equal_to_the_program_sum_makes_the_total_comparable_once():
    t = mql_run(*programs(), ("*", sum(PROGRAMS.values())))
    got = mql_checks(t)
    assert got["*"].stated == sum(PROGRAMS.values())  # the total line itself
    assert got["*"].implied == pytest.approx(forecast_mqls(t))
    assert got[SUMMED].stated == sum(
        PROGRAMS.values()
    )  # programs only: never plus the total
    assert got[SUMMED].implied == pytest.approx(forecast_mqls(t))


def test_a_stated_total_that_is_not_the_program_sum_leaves_the_programs_unavailable():
    got = mql_checks(mql_run(*programs(), ("*", 99.0)))
    assert got[SUMMED].implied is None and "99" in got[SUMMED].note
    assert got["*"].implied is not None  # the total line stands on its own


def test_program_lines_naming_every_mql_fed_source_group_are_a_partition():
    t = mql_run(*programs("source.group=Marketing;program="))
    got = mql_checks(t)[SUMMED]
    assert got.implied == pytest.approx(forecast_mqls(t))


def test_program_lines_missing_an_mql_fed_source_are_named_unavailable():
    got = mql_checks(mql_run(*programs("source=Paid;program=")))[SUMMED]
    assert got.implied is None
    assert all(s in got.note for s in ("Events", "Inbound", "ABM"))


def test_a_segment_check_is_compared_with_that_segments_lanes_only():
    t = mql_run(("segment=SMB", 50.0))
    c = mql_checks(t)["segment=SMB"]
    assert c.implied == pytest.approx(forecast_mqls(t, "SMB"))
    assert c.implied < forecast_mqls(t)
    assert SUMMED not in mql_checks(t)


def test_a_check_at_a_grain_the_model_lacks_is_not_compared():
    c = mql_checks(mql_run(("region=EMEA", 5.0)))["region=EMEA"]
    assert c.implied is None and "region=EMEA" in c.note


def test_targets_on_incomparable_lanes_that_share_cells_are_an_error_naming_both():
    for a, b in [
        ("segment=SMB", "source=Paid"),
        ("source.group=Marketing", "segment=SMB"),
    ]:
        with pytest.raises(ValueError, match="overlap") as e:
            run(with_targets((a, MARCH, 100), (b, MARCH, 100)))
        assert a in str(e.value) and b in str(e.value)


def test_targets_that_share_months_but_neither_contains_the_other_are_an_error():
    with pytest.raises(ValueError, match="overlap"):
        run(
            with_targets(
                ("*", MARCH, 100),
                ("*", "2025-04-01", 100),
                ("segment=SMB", "2025-04-01", 40),
                ("segment=SMB", "2025-05-01", 40),
            )
        )


def test_a_company_total_with_segment_parts_counts_once_and_reports_its_difference():
    t = run(
        with_targets(
            ("*", MARCH, 10_000_00),
            ("segment=SMB", MARCH, 3_000_00),
            ("segment=Mid-Market", MARCH, 4_000_00),
            ("segment=Enterprise", MARCH, 2_000_00),
        )
    )
    assert t.target_cents == 10_000_00
    parts = {b.lane: b for b in t.by_lane if b.lane != "*"}
    assert t.implied_cents == sum(
        b.implied_cents for b in parts.values()
    )  # all lanes, once
    (beneath,) = t.beneath
    assert beneath.lane == "*" and {b.lane for b in beneath.parts} == set(parts)
    assert beneath.difference_cents == 10_000_00 - 9_000_00  # the total less its parts
    assert beneath.implied_difference_cents == 0
    assert t.gap_cents == 10_000_00 - t.implied_cents


def test_a_source_group_and_one_of_its_sources_count_once():
    t = run(
        with_targets(
            ("source.group=Marketing", MARCH, 5_000_00),
            ("source=Paid", MARCH, 1_000_00),
            ("source=Partner", MARCH, 700_00),
        )
    )
    assert (
        t.target_cents == 5_700_00
    )  # the group and the unrelated source, not Paid again
    (beneath,) = t.beneath
    assert beneath.lane == "source.group=Marketing"
    assert [b.lane for b in beneath.parts] == ["source=Paid"]
    assert beneath.difference_cents == 4_000_00


def test_the_tie_out_runs_and_reports_the_gap_by_segment():
    t = base()
    assert (
        t.plan_version == "FY25-v1"
        and t.as_of == "2025-01-24"
        and t.fiscal_year == 2025
    )
    targets = [
        x for x in plan_of().lines if x.role == "target" and x.metric == "bookings"
    ]
    assert t.target_cents == sum(round(x.value) for x in targets)
    assert {b.lane for b in t.by_lane} == {
        "segment=SMB",
        "segment=Mid-Market",
        "segment=Enterprise",
    }
    assert t.target_cents == sum(b.target_cents for b in t.by_lane)
    assert t.gap_cents == t.target_cents - t.implied_cents != 0
    assert all(
        isinstance(b.implied_cents, int) and isinstance(b.target_cents, int)
        for b in t.by_lane
    )
    assert t.manifest.as_of == "2025-01-24" and t.manifest.kind == "forecast"


def test_implied_totals_by_lane_and_month_sum_to_the_implied_total():
    t = base()
    assert sum(b.implied_cents for b in t.by_lane) == t.implied_cents
    for b in t.by_lane:
        assert (
            sum(m.implied_cents for m in t.months if m.lane == b.lane)
            == b.implied_cents
        )
        assert (
            sum(m.target_cents for m in t.months if m.lane == b.lane) == b.target_cents
        )
    fy = fiscal_year_bookings(t.forecast, 2025)
    assert (
        abs(t.implied_cents / 100 - fy.total) <= len(t.months) / 100
    )  # cents rounding only


def test_the_forecast_on_the_plans_inputs_keeps_its_own_identities():
    flow = check_flow(base().forecast)
    assert (
        flow["open"] < 1e-6
        and flow["queue"] < 1e-6
        and flow["continuity"] < 1e-6
        and flow["capacity"] < 1e-6
    )


def test_every_input_line_is_used_or_listed_and_everything_else_is_evidence():
    t = base()
    plan = plan_of()
    series = {(x.metric, x.lane) for x in plan.lines if x.role == "input"}
    assert set(t.used) | {(u.metric, u.lane) for u in t.unused} == series
    assert not set(t.used) & {(u.metric, u.lane) for u in t.unused}
    assert all(u.reason for u in t.unused)
    w = world()
    shape = model_shape(w.snapshot, w.roster, PLAN_DATE, f"{PLAN_DATE}T23:59:59Z")
    pa = plan_assumptions(plan, w.evidence, shape, PLAN_DATE)
    stated = {(d.kind, d.lane) for d in pa.derivations}
    # a derived assumption may still list the components of it the plan did not state; only the
    # wholly carried ones (no component) are disjoint from the derived
    carried = {
        (n.kind, lane) for n in t.not_stated if not n.component for lane in n.lanes
    }
    assert stated | carried == set(w.evidence.keys()) and not stated & carried
    assert t.snapshot_inputs


def test_target_lines_are_never_read_by_the_forward_run():
    t = base()
    other = run(restated(plan_of(), "target", 1.5))
    assert np.array_equal(other.forecast.bookings, t.forecast.bookings)
    assert other.implied_cents == t.implied_cents
    assert other.target_cents == pytest.approx(1.5 * t.target_cents, abs=len(t.months))
    assert other.manifest.assumption_fingerprint == t.manifest.assumption_fingerprint


def test_check_lines_are_never_read_by_the_forward_run():
    t = base()
    other = run(restated(plan_of(), "check", 2.0))
    assert other.manifest.assumption_fingerprint == t.manifest.assumption_fingerprint
    assert np.array_equal(
        other.forecast.bookings, t.forecast.bookings
    ) and np.array_equal(
        other.forecast.admissions, t.forecast.admissions, equal_nan=True
    )
    assert (
        other.implied_cents == t.implied_cents and other.target_cents == t.target_cents
    )
    mine = {(c.metric, c.lane, c.period): c for c in t.checks}
    for c in other.checks:
        same = mine[c.metric, c.lane, c.period]
        assert c.implied == same.implied
        if same.stated:
            assert c.stated == pytest.approx(2.0 * same.stated)


def test_every_check_line_is_compared_or_says_why_not():
    t = base()
    stated = [x for x in plan_of().lines if x.role == "check"]
    assert len(t.checks) >= len(stated)
    lines = {(c.metric, c.lane, c.period) for c in t.checks}
    assert {(x.metric, x.lane, x.period) for x in stated} <= lines
    compared = [c for c in t.checks if c.implied is not None]
    assert (
        {c.metric for c in compared}
        >= {
            "won_deals",
            "opportunities_created",
            "provisional_required_heads",
            "provisional_planned_ramped_heads",
        }
    )  # the seed's MQL checks are by program: none is comparable, see the mqls tests below
    assert all(c.difference == pytest.approx(c.stated - c.implied) for c in compared)
    assert all(c.note for c in t.checks if c.implied is None)


def test_the_tie_out_at_the_freeze_date_reads_nothing_recorded_after_it():
    t = base()
    later_lines = tuple(
        dataclasses.replace(x, recorded_at="2025-01-25T01:00:00Z", value=scaled(x, 0.5))
        for x in plan_of().lines
        if x.role in ("input", "target")
    )
    same = run(
        dataclasses.replace(
            plan_of(),
            lines=(
                *plan_of().lines,
                *later_lines[:0],
                *[dataclasses.replace(x, period="2025-03-01") for x in later_lines[:5]],
            ),
        )
    )
    assert (
        same.implied_cents == t.implied_cents
        and same.manifest.assumption_fingerprint == t.manifest.assumption_fingerprint
    )
    # later evidence (every later extract of the company) leaves the run unchanged
    later = run(through_end=True)
    assert later.manifest.assumption_fingerprint == t.manifest.assumption_fingerprint
    assert (
        later.implied_cents == t.implied_cents and later.target_cents == t.target_cents
    )


def test_seed_1_demand_limited_plan_asks_for_more_than_its_inputs_imply():
    w = world()
    t = run(evidence_run=True)
    ent = next(b for b in t.by_lane if b.lane == "segment=Enterprise")
    assert t.evidence_implied_cents is not None
    evidence_ent = t.evidence_implied_cents["segment=Enterprise"]
    print(
        "\nseed 1 demand_limited: target",
        t.target_cents / 100,
        "plan-implied",
        t.implied_cents / 100,
        "gap",
        t.gap_cents / 100,
        "evidence-implied",
        sum(t.evidence_implied_cents.values()) / 100,
    )
    for b in t.by_lane:
        print(
            b.lane,
            b.target_cents / 100,
            b.implied_cents / 100,
            t.evidence_implied_cents[b.lane] / 100,
        )
    assert t.gap_cents > 0  # top-down above bottom-up
    assert (
        ent.target_cents > evidence_ent
    )  # the plan inherits last year's one very large deal
    assert w.evidence is not None


def test_a_containing_lanes_implied_cents_are_the_sum_of_its_parts_even_at_half_cents():
    """Each model lane-month is rounded to cents once; a total is the sum of those, never a new rounding."""
    from types import SimpleNamespace

    from engine.harness.planning.tieout import _cell_cents

    fc = SimpleNamespace(
        actual_months=(),
        months=("2025-03",),
        bookings=np.array([[0.004], [0.004]]),  # 0.4 cent each: 0.8 cent together
    )
    parts = _cell_cents(fc, [0], "2025-03") + _cell_cents(fc, [1], "2025-03")
    assert _cell_cents(fc, [0, 1], "2025-03") == parts
