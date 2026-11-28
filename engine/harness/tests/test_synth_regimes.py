"""Mechanism switches for the split hiring benchmark: stretch off, ceilings lifted, and the three regimes."""

import dataclasses
from datetime import date

import numpy as np
import pytest

from engine.harness.synth.cases import named_cases
from engine.harness.synth.counterfactual import (
    REGIMES,
    expected_effects,
    expected_regime_effects,
    slip_hire,
)
from engine.harness.synth.params import CompanyParams, Intervention, Regime
from engine.harness.synth.people import day_of
from engine.harness.synth.run import run_company
from engine.harness.synth.sim import Simulation
from engine.harness.tests.test_synth_company import small_params

FORK = date(2025, 1, 24)


def fork_run(variant, regime, seed=2, replicate=1):
    params = dataclasses.replace(
        small_params(variant), regime=dataclasses.replace(regime, from_date=FORK)
    )
    return run_company(params, seed, None, replicate, day_of(FORK))


def before_fork(sim) -> tuple:
    """Every recorded event dated before the fork day, in a comparable form."""
    cut = FORK.isoformat()
    leads = sorted((x.key, [r for r in x.rows if r[1][:10] < cut]) for x in sim.leads)
    opps = sorted(
        (
            o.n,
            [i for i in o.images if i[1][:10] < cut],
            [r for r in o.owner_rows if r[1][:10] < cut],
        )
        for o in sim.opps
        if o.created[:10] < cut
    )
    return repr(leads), repr(opps)


@pytest.mark.parametrize(
    "regime",
    [Regime(stretch_off=True), Regime(lift_ceilings=True), Regime(True, True)],
)
def test_each_switch_is_causally_inert_before_the_fork_date(regime):
    base = fork_run("capacity_constrained", Regime())
    alt = fork_run("capacity_constrained", regime)
    assert before_fork(base.sim) == before_fork(alt.sim)
    assert (
        base.sim.fingerprint() != alt.sim.fingerprint()
    )  # and it does something after


def test_lifted_ceilings_reject_and_expire_nothing_for_capacity_after_the_fork():
    base = fork_run("capacity_constrained", Regime())
    lifted = fork_run("capacity_constrained", Regime(lift_ceilings=True))
    first = base.truth.months.index("2025-02")
    reason = base.truth.exit_reasons.index("expired_no_capacity")
    assert base.truth.exits.values[:, first:, reason].sum() > 0
    assert lifted.truth.exits.values[:, first:, reason].sum() == 0
    # the queue empties every day: demand waits nowhere
    assert lifted.truth.queue_end.values[:, first:].sum() == 0


def test_stretch_is_measured_against_the_original_ceiling_even_when_ceilings_are_lifted():
    params = dataclasses.replace(
        small_params("capacity_constrained"),
        regime=Regime(lift_ceilings=True),
    )
    sim = Simulation(params, 2, Intervention())
    team = "AE-SMB"
    day = day_of(date(2024, 9, 2))
    sim._day_state(day)
    ae = sim.ramped(team)[0]
    assert sim.limit[ae.pid] > 1000  # carrying is effectively unlimited
    spec = next(s for s in params.segments if s.team == team)

    def duration(open_deals: int) -> int:
        sim.ae_open[ae.pid] = [object()] * open_deals
        opp = type("O", (), {})()
        opp.seg, opp.owner, opp.orphaned = spec.name, ae, False
        opp.stage_i, opp.last_stage, opp.will_win = 0, 3, True
        opp.base_days, opp.created_day, opp.seller, opp.version = (
            (100.0,) * 4,
            day,
            1.0,
            0,
        )
        sim.ev.clear()
        sim.enter(opp, day, 0, image=False)
        (when,) = [d for d, evs in sim.ev.items() if evs]
        return when - day

    light, full = duration(1), duration(spec.ceiling)
    assert (
        full == pytest.approx(100 * (1 + params.overload_stretch), abs=1)
        and light == 100
    )
    off = dataclasses.replace(params, regime=Regime(True, True))
    sim.p = off
    assert duration(spec.ceiling) == 100


def test_the_regimes_are_named_and_the_total_is_the_unswitched_company():
    assert REGIMES["total"] == Regime()
    assert REGIMES["ceiling_only"] == Regime(stretch_off=True)
    assert REGIMES["stretch_only"] == Regime(lift_ceilings=True)


def one_hire(params, seed, team="AE-SMB"):
    return named_cases(run_company(params, seed))["benchmark_hires"][team]["req_id"]


def test_regime_effects_report_mean_and_error_for_each_regime_and_their_interaction():
    params = CompanyParams.for_variant("capacity_constrained")
    hire = one_hire(params, 1)
    out = expected_regime_effects(
        params, 1, {"smb": slip_hire(hire, 120)}, replicates=4, workers=4
    )["smb"]
    for e in (out.total, out.ceiling_only, out.stretch_only):
        assert e.replicates == 4 and e.se > 0 and len(e.diffs) == 4
    parts = (
        np.array(out.total.diffs)
        - np.array(out.ceiling_only.diffs)
        - np.array(out.stretch_only.diffs)
    )
    assert out.interaction_diffs == tuple(parts)
    assert out.interaction == pytest.approx(parts.mean())
    assert out.interaction_se == pytest.approx(parts.std(ddof=1) / 2)
    # the total regime is exactly the existing benchmark
    plain = expected_effects(
        params, 1, {"smb": slip_hire(hire, 120)}, replicates=4, workers=4
    )["smb"]
    assert out.total.diffs == plain.diffs


def test_with_both_mechanisms_off_a_slipped_hire_costs_only_what_that_reps_own_sourcing_would_have_brought():
    """Checked per replicate: the paired bookings difference minus the bookings of the slipped
    rep's own self-sourced deals (read from the simulation) is zero on average, within three
    standard errors of the replicate-to-replicate noise (who gets which deal moves skill, not volume)."""
    params = dataclasses.replace(
        CompanyParams.for_variant("capacity_constrained"),
        regime=dataclasses.replace(REGIMES["neither"], from_date=date(2025, 1, 24)),
    )
    hire = one_hire(params, 1)
    fork = day_of(date(2025, 1, 24))
    first, last = day_of(date(2025, 2, 1)), day_of(date(2026, 2, 1))
    residuals = []
    for r in range(8):
        base = run_company(params, 1, None, r, fork)
        alt = run_company(params, 1, slip_hire(hire, 120), r, fork)

        def fy_bookings(company, own=None):
            return sum(
                o.cents
                for o in company.sim.opps
                if o.status == "won"
                and first <= o.close_day < last
                and (own is None or (o.key[0] == "self" and o.key[1].startswith(own)))
            )

        pid = next(x.pid for x in base.sim.people if x.req_id == hire)
        total = fy_bookings(alt) - fy_bookings(base)
        own = fy_bookings(alt, pid) - fy_bookings(base, pid)
        residuals.append(total - own)
    residuals = np.array(residuals, dtype=float)
    se = residuals.std(ddof=1) / np.sqrt(len(residuals))
    assert abs(residuals.mean()) < 3 * se, (residuals.mean(), se)
