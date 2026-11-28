"""estimate(): the evidence AssumptionSet assembled from the kernels."""

import dataclasses

import numpy as np
import pytest

from engine.harness.contract.snapshot import Measure
from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.assumptions import (
    KINDS,
    Attrition,
    CarryingCeiling,
    DealSize,
    Heads,
    MqlConversion,
    Ramp,
    RunRate,
    Unestimated,
    WinProbability,
)
from engine.harness.planning.estimate import EstimateOptions, estimate
from engine.harness.planning.pooling import Hierarchy
from engine.harness.tests.planning_support import (
    D,
    gamma_exp_latents,
    make_deals,
    observable,
)

AS_OF = "2026-01-31"
K = "2026-01-31T00:00:00Z"


def deals_for(snapshot, n=7000, seed=5, sigma=0.6, shares=None, spread=0.3):
    """A programmatic book of deals over the snapshot's lanes, with known latents and lognormal sizes."""
    rng = np.random.default_rng(seed)
    win, loss = gamma_exp_latents(rng, n)
    created = np.datetime64("2023-02-01") + rng.integers(0, 1000, n) * D
    share = (
        np.linspace(1, 3, len(snapshot.lanes))
        if shares is None
        else np.asarray(shares, float)
    )
    lane = rng.choice(len(snapshot.lanes), n, p=share / share.sum())
    median = 30_000 * np.exp(
        spread * np.cos(np.arange(len(snapshot.lanes)))
    )  # lanes differ in size
    cents = np.round(np.exp(rng.normal(np.log(median[lane]), sigma, n)) * 100).astype(
        np.int64
    )
    return make_deals(
        created=created, lane=lane, win_t=win, loss_t=loss, late_t=rng.uniform(5, 60, n),
        world_end=np.datetime64(AS_OF), lanes=snapshot.lanes, amount_cents=cents, rec_lag=1, close_lag=1,
    )  # fmt: skip


def hierarchy_for(snapshot):
    return Hierarchy.by_dimensions(snapshot.lanes, drop_order=("source", "segment"))


def run(snapshot, deals, **kw):
    options = kw.pop("options", EstimateOptions())
    return estimate(
        snapshot, deals, snapshot.roster, hierarchy_for(snapshot), AS_OF, K, options
    )


def test_the_whole_thing_runs_on_a_generated_snapshot_and_covers_every_kind_with_provenance():
    snap, _ = observable("capacity_constrained")
    out = run(snap, deals_for(snap))
    assert out.basis == "evidence"
    assert set(out.kinds()) == set(KINDS)
    for a in out.assumptions:
        pv = a.provenance
        assert (pv.as_of, pv.known_at) == (AS_OF, K), a.key
        assert pv.completeness in ("complete", "incomplete") and a.valid_from == AS_OF
        assert a.basis == "evidence" and a.recorded_at == K and a.valid_to is None
        if not isinstance(a.payload, Unestimated):
            assert pv.count is not None and pv.exposure is not None, a.key
    assert (
        len(out.lanes("win_probability")) == len(snap.lanes) == len(out.lanes("timing"))
    )
    # where pooling happened the parent and weight are named
    pooled = [a for a in out.assumptions if a.provenance.parent is not None]
    assert pooled and all(0.0 <= a.provenance.weight <= 1.0 for a in pooled)
    # a thin lane leans on its parent more than a thick one (the first lane has the smallest share of deals)
    thin = out.get("deal_size", snap.lanes[0]).provenance
    thick = out.get("deal_size", snap.lanes[-1]).provenance
    assert thin.weight > thick.weight
    assert isinstance(out.get("win_probability", snap.lanes[0]).payload, WinProbability)
    assert out.get("win_probability", snap.lanes[0]).payload.creation is not None
    for team in snap.teams:
        assert isinstance(out.get("carrying_ceiling", team).payload, CarryingCeiling)
    assert isinstance(out.get("heads", "*").payload, Heads)
    assert isinstance(out.get("attrition", "role=AE").payload, Attrition)


def test_masked_and_unmeasured_kinds_come_back_with_a_status_and_a_reason_never_a_guess():
    snap, _ = observable("capacity_constrained")
    out = run(snap, deals_for(snap))
    spend = out.get("spend", snap.lanes[0]).payload
    assert (
        isinstance(spend, Unestimated)
        and spend.status == "unavailable"
        and "spend_cents" in spend.reason
    )
    assert out.get("spend_response", snap.lanes[0]).payload.status == "not_estimated"
    lag = out.get("mql_lag", snap.lanes[0]).payload
    assert isinstance(lag, Unestimated) and "linked" in lag.reason
    outbound = out.get("mql_conversion", "segment=SMB;source=Outbound").payload
    assert (
        isinstance(outbound, Unestimated) and "MQL" in outbound.reason
    )  # no MQLs behind an outbound lane


def test_estimates_land_in_the_right_kinds_for_each_lane_role():
    snap, _ = observable("capacity_constrained")
    out = run(snap, deals_for(snap))
    assert out.get("bdr_output", "segment=SMB;source=Outbound").payload.rate > 0
    assert (
        out.get("ae_self_sourcing", "segment=SMB;source=SelfSourced").payload.rate > 0
    )
    assert isinstance(
        out.get("run_rate", "segment=SMB;source=Partner").payload, RunRate
    )
    assert isinstance(out.get("deal_size", snap.lanes[0]).payload, DealSize)
    assert isinstance(
        out.get("mql_conversion", "segment=SMB;source=Paid").payload, MqlConversion
    )
    for role in ("AE", "BDR"):
        got = out.get("ramp", f"role={role}").payload
        assert isinstance(got, (Ramp, Unestimated))


def test_lower_bound_demand_makes_demand_based_estimates_incomplete_not_absent():
    snap, _ = observable("capacity_constrained")
    base = run(snap, None)
    bound = dataclasses.replace(
        snap,
        arrivals=Measure(snap.arrivals.axes, snap.arrivals.values, bound="lower_bound"),
    )
    out = run(bound, None)
    lane = "segment=SMB;source=Paid"
    assert base.get("mql_conversion", lane).provenance.completeness == "complete"
    got = out.get("mql_conversion", lane)
    assert isinstance(got.payload, MqlConversion)
    assert (
        got.provenance.completeness == "incomplete"
        and "lower_bound" in got.provenance.note
    )
    assert (
        out.get("run_rate", "segment=SMB;source=Partner").provenance.completeness
        == "complete"
    )


def test_masked_inputs_name_the_masked_measure():
    snap, _ = observable("capacity_constrained")
    nothing = dataclasses.replace(
        snap,
        mqls=Measure(
            snap.mqls.axes,
            np.zeros_like(snap.mqls.values),
            np.ones(snap.mqls.shape, bool),
        ),
    )
    out = run(nothing, None)
    got = out.get("mql_conversion", "segment=SMB;source=Paid").payload
    assert isinstance(got, Unestimated) and "mqls" in got.reason
    no_deals = out.get("win_probability", snap.lanes[0]).payload
    assert isinstance(no_deals, Unestimated) and "deal observations" in no_deals.reason


def test_a_conversion_probability_is_beta_binomial_when_arrivals_never_exceed_mqls():
    snap, _, _ = load_workload_b()
    h = Hierarchy({"source=Paid": "*", "source=Outbound": "*", "*": None})
    out = estimate(
        snap,
        None,
        snap.roster,
        h,
        "2025-09-30",
        "2025-09-30T00:00:00Z",
        EstimateOptions(),
    )
    got = out.get("mql_conversion", "source=Paid")
    assert got.payload.basis == "probability" and 0.5 < got.payload.p <= 1.0
    assert (
        got.provenance.exposure == 21 and got.provenance.count == 21
    )  # Feb to July, as August and September are immature
    outbound = out.get("mql_conversion", "source=Outbound").payload
    assert isinstance(outbound, Unestimated)
    spend = out.get("spend", "source=Paid").payload
    assert dict(spend.schedule)["2025-02"] == 4_000_000
    assert out.get("carrying_ceiling", "AE-SMB").payload.ceiling == pytest.approx(4.0)


def test_deal_size_is_the_arithmetic_mean_in_dollars_with_large_deals_counted():
    snap, _ = observable("demand_limited")
    shares = np.ones(len(snap.lanes))
    shares[0] = 25.0  # most deals in the first lane, so its mean is well measured
    out = run(snap, deals_for(snap, n=9000, seed=2, shares=shares))
    mu, sigma = (
        np.log(30_000 * np.exp(0.3)),
        0.6,
    )  # lane 0 sits at cos(0) = 1 times the spread
    arithmetic = float(np.exp(mu + sigma**2 / 2))
    got = out.get("deal_size", "segment=SMB;source=Paid").payload
    assert got.mean_dollars == pytest.approx(
        arithmetic, rel=0.06
    )  # a lognormal, not exp(mean of logs)
    assert abs(got.mean_dollars - np.exp(mu)) / np.exp(mu) > 0.1
    assert got.large.treatment == "cap" and got.large.count >= 0
    assert got.mean_uncapped_dollars >= got.mean_dollars


def test_a_scenario_overlays_the_estimate_without_changing_its_structure():
    snap, _ = observable("capacity_constrained")
    out = run(snap, None)
    base = out.get("mql_conversion", "segment=SMB;source=Paid")
    tweak = dataclasses.replace(
        base,
        payload=MqlConversion(p=base.payload.p * 1.1, basis=base.payload.basis),
        basis="scenario",
        author="stuart",
    )
    scenario = out.overlay((tweak,))
    assert scenario.resolve().get(
        "mql_conversion", "segment=SMB;source=Paid"
    ).payload.p == pytest.approx(base.payload.p * 1.1)
    assert set(scenario.resolve().keys()) == set(out.keys())
