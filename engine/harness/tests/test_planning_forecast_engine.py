"""The expected forecast: open pipeline, future demand through capacity, stretch, unavailability, scenarios."""

import dataclasses
from datetime import date, timedelta

import numpy as np
import pytest

from engine.harness.planning.assumptions import (
    CarryingCeiling,
    Heads,
    LoadStretch,
    Unestimated,
)
from engine.harness.planning.engine import hazards
from engine.harness.planning.forecast import (
    ForecastOptions,
    check_flow,
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
    stretch_factor,
)
from engine.harness.planning.manifest import MODEL_VERSION
from engine.harness.tests.forecast_support import (
    AS_OF,
    K,
    evidence,
    requisition,
    scenario,
    win_probability,
    with_assumptions,
    world,
)


def run(
    snap_deals_roster_assumptions=None, horizon=12, options=None, assumptions=None, **kw
):
    snap, deals, roster, ev = snap_deals_roster_assumptions or world(**kw)
    return forecast(
        snap,
        deals,
        roster,
        assumptions or ev,
        AS_OF,
        horizon,
        options or ForecastOptions(),
    )


def zero_demand(horizon):
    return ForecastOptions(
        arrivals={"Paid": [0.0] * horizon, "Partner": [0.0] * horizon}
    )


def wcurve(rw, rl, day):
    return rw / (rw + rl) * (1 - np.exp(-(rw + rl) * day))


def test_with_no_new_demand_the_open_pipeline_follows_its_cells_curve_month_by_month():
    fc = run(horizon=3, options=zero_demand(3))
    assert fc.months == ("2026-01", "2026-02", "2026-03")
    days = np.cumsum([0, 31, 28, 31])
    paid = [
        6 * (wcurve(0.01, 0.02, days[i + 1]) - wcurve(0.01, 0.02, days[i]))
        for i in range(3)
    ]
    partner = [
        6 * (wcurve(0.008, 0.012, days[i + 1]) - wcurve(0.008, 0.012, days[i]))
        for i in range(3)
    ]
    assert fc.wins_open[0].tolist() == pytest.approx(paid)
    assert fc.wins_open[1].tolist() == pytest.approx(partner)
    assert fc.bookings_open[0].tolist() == pytest.approx(
        [10_000 * w for w in paid]
    )  # the amount as known
    assert np.allclose(fc.wins_new, 0) and np.allclose(fc.bookings_new, 0)
    assert fc.open_start[:, 0].tolist() == [6, 6]  # the deals open at T, by lane


def test_mass_unresolved_at_the_support_limit_is_carried_on_its_own_line_never_a_loss():
    thin = win_probability(0.002, 0.002, support=100)
    ev = with_assumptions(
        evidence(), **{"win_probability|Paid": thin, "win_probability|Partner": thin}
    )
    fc = run(horizon=6, options=zero_demand(6), assumptions=ev)
    survive = np.exp(-0.004 * 100)
    assert fc.unidentified[:, :3].sum() == 0  # inside the support the mass is just open
    assert fc.unidentified[:, 3:].sum(axis=0).tolist() == pytest.approx(
        [12 * survive] * 3
    )
    resolved = fc.wins.sum() + fc.losses.sum()
    assert resolved == pytest.approx(
        12 * (1 - survive)
    )  # what the evidence resolves, no more
    assert fc.losses.sum() == pytest.approx(
        fc.wins.sum()
    )  # equal win and loss rates: nothing assigned to a side
    assert fc.open_end[:, -1].sum() == pytest.approx(12 * survive)
    assert fc.unidentified_dollars.sum(axis=0)[-1] == pytest.approx(
        12 * survive * 10_000
    )


def test_both_identities_and_the_capacity_inequality_hold_every_month():
    fc = run(horizon=18)
    report = check_flow(fc)
    assert (
        report["open"] < 1e-9 and report["queue"] < 1e-9 and report["capacity"] < 1e-9
    )
    assert report["cells"] > 0


def test_a_team_at_capacity_admits_only_what_exits_release():
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 12})
    fc = run(horizon=12, options=opts)
    cap = fc.capacity[0]
    assert cap.tolist() == pytest.approx([12.0] * 12)  # two tenured AEs x ceiling 6
    assert (fc.open_end.sum(axis=0) <= cap + 1e-9).all()
    room = np.maximum(
        0, cap - fc.open_start.sum(axis=0) + fc.wins.sum(axis=0) + fc.losses.sum(axis=0)
    )
    assert (fc.admissions.sum(axis=0) <= room + 1e-9).all()
    assert fc.exits[:, :, 1].sum() > 0  # demand expired for want of capacity
    assert fc.utilization[0].min() > 0.95
    assert check_flow(fc)["capacity"] < 1e-9


def test_a_ceiling_that_is_unidentified_means_no_constraint_and_says_so_with_the_floor():
    free = CarryingCeiling(
        None, "unidentified", "demand never waited", observed_upper_tail=7.5
    )
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": free})
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 12})
    fc = run(horizon=6, options=opts, assumptions=ev)
    assert np.isinf(fc.capacity).all()
    assert fc.open_end.sum(axis=0)[-1] > 12 * 1.5  # nothing holds the stock back
    flag = next(f for f in fc.flags if f.code == "ceiling_unidentified")
    assert flag.scope == "AE-X" and "7.5" in flag.message
    assert fc.exits[:, :, 1].sum() == 0  # nothing expires for want of room


def test_a_ceiling_that_is_unavailable_makes_the_teams_lanes_unavailable_not_unconstrained():
    gone = CarryingCeiling(None, "unavailable", "the workload stock is masked")
    fc = run(
        assumptions=with_assumptions(evidence(), **{"carrying_ceiling|AE-X": gone}),
        horizon=3,
    )
    assert set(fc.unavailable) == {"Paid", "Partner"}
    assert (
        "carrying_ceiling" in fc.unavailable["Paid"]
        and "masked" in fc.unavailable["Paid"]
    )
    assert np.isnan(fc.admissions).all() and np.isnan(fc.bookings_new).all()
    assert np.isfinite(fc.wins_open).all()  # the open pipeline is still forecast


def test_an_unestimated_input_makes_only_its_lane_unavailable_and_never_a_zero():
    ev = with_assumptions(
        evidence(),
        **{"deal_size|Paid": Unestimated("unavailable", "no wins in the window")},
    )
    fc = run(assumptions=ev, horizon=6)
    assert list(fc.unavailable) == ["Paid"]
    assert (
        "deal_size" in fc.unavailable["Paid"]
        and "no wins in the window" in fc.unavailable["Paid"]
    )
    assert np.isnan(fc.arrivals[0]).all() and np.isnan(fc.bookings_new[0]).all()
    assert (
        np.isfinite(fc.arrivals[1]).all() and fc.bookings_new[1].sum() > 0
    )  # the other lane goes on
    assert np.isfinite(
        fc.bookings_open[0]
    ).all()  # Paid's open deals have their own amounts
    assert (
        check_flow(fc)["open"] < 1e-9
    )  # the identity holds on the lanes that are forecast


def test_the_mql_schedule_defaults_to_the_trailing_level_and_is_flagged_and_an_override_wins():
    fc = run(horizon=3)
    assert fc.arrivals[0].tolist() == pytest.approx(
        [100 * 0.6] * 3
    )  # level 100 MQLs x 0.6 offers per MQL
    assert any(f.code == "mql_schedule_default" and f.scope == "Paid" for f in fc.flags)
    fc2 = run(
        horizon=3, options=ForecastOptions(mql_schedule={"Paid": [200.0, 100.0, 50.0]})
    )
    assert fc2.arrivals[0].tolist() == pytest.approx([120.0, 60.0, 30.0])
    assert not any(f.code == "mql_schedule_default" for f in fc2.flags)
    assert fc2.arrivals[1].tolist() == pytest.approx(
        [3.0] * 3
    )  # a run rate has no driver to override


def test_screening_rejects_leave_before_admission_at_the_historical_share():
    fc = run(horizon=2)
    # history: 12 of 60 arrivals left as rejected_fit each month
    assert fc.exits[0, :, 0].tolist() == pytest.approx([12.0, 12.0])
    assert fc.exits[1, :, 0].tolist() == [0.0, 0.0]


def test_stretch_factor_is_one_at_the_historical_excess_and_slower_above_it():
    assert stretch_factor(6.0, 4.0, 0.1, 2.0) == pytest.approx(
        1.0
    )  # load - knot equals the baseline's excess
    assert stretch_factor(8.0, 4.0, 0.1, 2.0) == pytest.approx(np.exp(-0.2))
    assert stretch_factor(3.0, 4.0, 0.1, 2.0) == pytest.approx(
        np.exp(0.2)
    )  # below the knot: faster than fitted
    assert stretch_factor(9.0, 4.0, 0.0, 2.0) == 1.0


def stretch(slope=0.1):
    return LoadStretch((("AE-X", 4.0, "test"),), slope, slope, slope, 100, 50)


def test_at_the_historical_load_the_stretch_changes_nothing_and_above_it_cycles_lengthen():
    base = run(horizon=3, options=zero_demand(3))
    # history: 12 open per 2 ramped heads = load 6, knot 4: baseline excess 2; the forecast starts at the same load
    same = run(
        horizon=3,
        options=zero_demand(3),
        assumptions=with_assumptions(evidence(), **{"load_stretch|*": stretch()}),
    )
    assert same.wins_open[:, 0].tolist() == pytest.approx(base.wins_open[:, 0].tolist())
    # history lighter than today: stock 6 per 2 heads = load 3 (below the knot), so today's load 6 is above it
    lighter = world(
        open_end=dataclasses.replace(world()[0].open_end, values=np.full((2, 12), 3))
    )
    slow = run(
        lighter,
        horizon=3,
        options=zero_demand(3),
        assumptions=with_assumptions(lighter[3], **{"load_stretch|*": stretch()}),
    )
    factor = np.exp(-0.1 * 2.0)
    expected = 6 * wcurve(0.01, 0.02, 31 * factor)
    assert slow.wins_open[0, 0] == pytest.approx(
        expected, rel=1e-3
    )  # the curve is linear between days
    assert slow.wins_open[0, 0] < base.wins_open[0, 0]
    assert check_flow(slow)["open"] < 1e-9


def with_hire(planned):
    snap, deals, roster, ev = world()
    ev = with_assumptions(ev, **{"heads|*": Heads((requisition(planned),))})
    return snap, deals, roster, ev


def slip(world_tuple, days=120):
    _snap, _deals, _roster, ev = world_tuple
    planned = date.fromisoformat(
        ev.get("heads", "*").payload.requisitions[0].planned_start
    )
    moved = dataclasses.replace(
        ev.get("heads", "*").payload.requisitions[0],
        planned_start=str(planned + timedelta(days=days)),
    )
    return scenario(ev, **{"heads|*": Heads((moved,))})


def fy_total(fc):
    return float(np.nansum(fc.bookings))


def test_slipping_a_hire_lowers_bookings_where_capacity_binds():
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 12})
    w = with_hire("2026-02-01")
    base = run(w, options=opts)
    late = run(w, options=opts, assumptions=slip(w))
    assert base.ramped_heads[0, 4] == pytest.approx(3.0) and late.ramped_heads[
        0, 4
    ] == pytest.approx(2.0)
    assert fy_total(late) < fy_total(base)
    assert base.admissions.sum() > late.admissions.sum()


def test_slipping_a_hire_changes_nothing_where_neither_capacity_nor_load_binds():
    free = with_assumptions(
        evidence(),
        **{
            "carrying_ceiling|AE-X": CarryingCeiling(50.0),
            "heads|*": Heads((requisition("2026-02-01"),)),
        },
    )
    w = (*world()[:3], free)
    opts = ForecastOptions(mql_schedule={"Paid": [10.0] * 12})
    base = run(w, options=opts)
    late = run(w, options=opts, assumptions=slip(w))
    assert (
        base.ramped_heads[0, 6] != late.ramped_heads[0, 6]
        or base.ramped_heads[0, 4] != late.ramped_heads[0, 4]
    )
    assert np.array_equal(
        base.bookings, late.bookings
    )  # nobody self-sources and no one waited: the rep adds nothing
    assert np.array_equal(base.wins, late.wins)


def test_the_run_names_itself_and_repeats_bit_for_bit():
    a, b = run(horizon=6), run(horizon=6)
    m = a.manifest
    assert (m.kind, m.as_of, m.known_at, m.model_version, m.horizon_months) == (
        "forecast", "2025-12-31", K, MODEL_VERSION, 6,
    )  # fmt: skip
    assert (
        len(m.assumption_fingerprint) == 16
        and m.seed is None
        and "queue_max_wait" in m.options
    )
    assert m == b.manifest and m.run_id == b.manifest.run_id
    for name in (
        "arrivals",
        "admissions",
        "queue_end",
        "open_end",
        "wins",
        "bookings",
        "exits",
        "capacity",
    ):
        assert getattr(a, name).tobytes() == getattr(b, name).tobytes(), name
    w = world()
    other = run(
        w,
        horizon=6,
        assumptions=scenario(w[3], **{"carrying_ceiling|AE-X": CarryingCeiling(5.0)}),
    )
    assert other.manifest.assumption_fingerprint != m.assumption_fingerprint
    assert run(horizon=7).manifest.run_id != m.run_id


def test_fiscal_year_bookings_pass_closed_months_through_as_cents_and_add_the_forecast():
    fc = run(horizon=12)
    fy = fiscal_year_bookings(fc, 2025)  # Feb 2025 to Jan 2026
    snap = world()[0]
    actual = int(snap.bookings_cents.values[:, 1:].sum()) / 100  # 2025-02 .. 2025-12
    assert fy.actual == actual
    assert fy.forecast == pytest.approx(float(fc.bookings[:, 0].sum()))  # January 2026
    assert fy.total == pytest.approx(fy.actual + fy.forecast)
    assert fy.open_pipeline + fy.new_production == pytest.approx(fy.forecast)
    assert (
        fc.actual_bookings_cents.dtype.kind == "i"
        and fc.actual_bookings_cents.shape == (2, 12)
    )


def test_the_default_horizon_runs_to_the_fiscal_year_end_plus_four_quarters():
    assert (
        default_horizon_months(date(2025, 1, 24)) == 12 + 12
    )  # Feb 2025 .. Jan 2027 (the stub month of January is extra)
    assert (
        default_horizon_months(date(2025, 7, 31)) == 6 + 12
    )  # Aug 2025 .. Jan 2026, then 12 more
    assert default_horizon_months(date(2025, 12, 31)) == 1 + 12


def test_conditional_hazards_stay_probabilities_when_a_fitted_curve_is_not_monotone():
    # a bootstrap or pooled curve can dip: a negative increment is read as no event, never a negative chance
    w0, l0 = np.array([0.2, 0.2, 0.0, 0.5]), np.array([0.1, 0.1, 0.0, 0.5])
    w1, l1 = np.array([0.19, 0.5, 0.9, 0.5]), np.array([0.4, 0.45, 0.6, 0.5])
    hw, hl = hazards(w0, l0, w1, l1)
    assert hw.tolist() == pytest.approx([0.0, 0.3 / 0.7, 0.6, 0.0])
    assert hl.tolist() == pytest.approx(
        [0.3 / 0.7, 0.35 / 0.7, 0.4, 0.0]
    )  # the third: 0.9 and 0.6 scaled to sum to 1
    assert (hw + hl <= 1 + 1e-12).all()


def test_the_default_mql_level_ends_at_the_month_before_the_newest_not_two_back():
    rising = np.array([[m * 10 for m in range(1, 13)], [0] * 12])
    from engine.harness.contract.snapshot import Measure

    w = world(mqls=Measure(("lane", "month"), rising))
    fc = run(w, horizon=1)
    # months 1..11 of 12 (the newest month's MQL dates are still arriving): mean 60 MQLs x 0.6 offers
    assert fc.arrivals[0, 0] == pytest.approx(60 * 0.6)
