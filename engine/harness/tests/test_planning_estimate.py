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
    OffersPerMql,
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
    make_snapshot,
    observable,
    person_rows,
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
    conversion = out.get("mql_conversion", "segment=SMB;source=Paid").payload
    assert (
        isinstance(conversion, Unestimated)
        and "no linked lead-level pairs" in conversion.reason
    )
    outbound = out.get("offers_per_mql", "segment=SMB;source=Outbound").payload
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
        out.get("offers_per_mql", "segment=SMB;source=Paid").payload, OffersPerMql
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
    assert base.get("offers_per_mql", lane).provenance.completeness == "complete"
    got = out.get("offers_per_mql", lane)
    assert isinstance(got.payload, OffersPerMql)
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
    got = out.get("offers_per_mql", "segment=SMB;source=Paid").payload
    assert isinstance(got, Unestimated) and "mqls" in got.reason
    no_deals = out.get("win_probability", snap.lanes[0]).payload
    assert isinstance(no_deals, Unestimated) and "deal observations" in no_deals.reason


def test_offers_per_mql_is_a_labelled_flow_ratio_on_the_workload_fixture():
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
    got = out.get("offers_per_mql", "source=Paid")
    assert got.payload.per_mql == pytest.approx(1.0, abs=0.05)
    assert (
        got.provenance.exposure == 21 and got.provenance.count == 21
    )  # Feb to July: August and September are immature
    assert "stationarity" in got.provenance.note and "re-offers" in got.provenance.note
    outbound = out.get("offers_per_mql", "source=Outbound").payload
    assert isinstance(outbound, Unestimated)
    spend = out.get("spend", "source=Paid").payload
    assert dict(spend.schedule)["2025-02"] == 4_000_000
    assert out.get("carrying_ceiling", "AE-SMB").payload.ceiling == pytest.approx(4.0)


def test_an_unknown_source_label_is_an_error_naming_the_lane_not_a_silent_default():
    snap, _ = observable("capacity_constrained")
    odd = dataclasses.replace(
        EstimateOptions(),
        source_roles={
            k: v for k, v in EstimateOptions().source_roles.items() if k != "Partner"
        },
    )
    with pytest.raises(ValueError, match="segment=SMB;source=Partner"):
        run(snap, None, options=odd)
    mapped = dataclasses.replace(
        odd, lane_roles={lane: "run_rate" for lane in snap.lanes if "Partner" in lane}
    )
    assert run(snap, None, options=mapped).get("run_rate", "segment=SMB;source=Partner")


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
    assert got.expected_dollars == pytest.approx(
        arithmetic, rel=0.06
    )  # a lognormal, not exp(mean of logs)
    assert abs(got.expected_dollars - np.exp(mu)) / np.exp(mu) > 0.1
    assert got.large.count >= 0 and got.n_wins > 100


def test_a_scenario_overlays_the_estimate_without_changing_its_structure():
    snap, _ = observable("capacity_constrained")
    out = run(snap, None)
    base = out.get("offers_per_mql", "segment=SMB;source=Paid")
    tweak = dataclasses.replace(
        base,
        payload=OffersPerMql(base.payload.per_mql * 1.1),
        basis="scenario",
        author="stuart",
    )
    scenario = out.overlay((tweak,))
    assert scenario.resolve().get(
        "offers_per_mql", "segment=SMB;source=Paid"
    ).payload.per_mql == pytest.approx(base.payload.per_mql * 1.1)
    assert set(scenario.resolve().keys()) == set(out.keys())


# ---- review round --------------------------------------------------------------------------------


def single_lane_wins(n_ordinary, n_large, seed=3):
    """One lane, one segment, wins at known amounts: `n_large` whales among `n_ordinary` ordinary deals."""
    rng = np.random.default_rng(seed)
    n = n_ordinary + n_large
    cents = np.concatenate(
        [
            np.round(np.exp(rng.normal(np.log(10_000), 0.3, n_ordinary)) * 100),
            np.full(n_large, 600_000_00),
        ]
    ).astype(np.int64)
    created = np.datetime64("2024-06-01") + rng.integers(0, 300, n) * D
    deals = make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=np.full(n, 20.0), loss_t=np.full(n, 1e9),
        world_end=np.datetime64("2026-01-31"), lanes=("segment=SMB;source=Paid",), amount_cents=cents,
    )  # fmt: skip
    return deals, cents.sum() / 100.0


def test_expected_dollars_per_win_reproduces_the_dollars_won_at_the_level_it_is_fitted():
    deals, total = single_lane_wins(n_ordinary=80, n_large=4)
    snap = make_snapshot(
        tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(26)),
        [],
        lanes=("segment=SMB;source=Paid",),
    )
    h = Hierarchy({"segment=SMB;source=Paid": "*", "*": None})
    opt = dataclasses.replace(EstimateOptions(), size_months=36, kinds=("deal_size",))
    got = estimate(snap, deals, snap.roster, h, AS_OF, K, opt).get(
        "deal_size", "segment=SMB;source=Paid"
    )
    p = got.payload
    assert p.large.count == 4 and p.large_share == pytest.approx(
        4 / 84
    )  # the whales are counted, not dropped
    assert p.n_wins * p.expected_dollars == pytest.approx(total, rel=1e-9)
    ordinary = (1 - p.large_share) * p.ordinary_mean_dollars
    assert p.expected_dollars == pytest.approx(
        ordinary + p.large_share * p.large_mean_dollars
    )
    assert p.large_mean_dollars == pytest.approx(600_000.0)


def test_one_segment_split_into_two_lanes_is_not_counted_twice():
    """Two Outbound lanes of one segment (regions), 4 tenured BDRs sourcing 5 a month each: the lanes'
    rates sum to the segment's aggregate of 5 per BDR-month, split by their shares of opportunities."""
    months = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(24))
    lanes = (
        "region=EMEA;segment=SMB;source=Outbound",
        "region=NA;segment=SMB;source=Outbound",
    )
    rows = []
    for i in range(4):
        rows += person_rows(f"B{i}", "BDR", "BDR", "2020-01-01")
    opp = np.array([[10] * 24, [30] * 24], dtype=np.int64)
    snap = make_snapshot(
        months, rows, [f"B{i}" for i in range(4)], np.full((4, 24), 5), lanes=lanes, teams=("AE-X", "BDR"),
        opportunities_created=Measure(("lane", "month"), opp),
    )  # fmt: skip
    h = Hierarchy.by_dimensions(lanes, ("region", "source", "segment"))
    opt = dataclasses.replace(EstimateOptions(), kinds=("bdr_output",))
    out = estimate(
        snap, None, snap.roster, h, "2025-12-31", "2025-12-31T00:00:00Z", opt
    )
    emea, na = (out.get("bdr_output", lane).payload for lane in lanes)
    assert emea.rate + na.rate == pytest.approx(
        5.0, rel=0.01
    )  # not 10: the segment is not produced twice
    assert na.rate / (emea.rate + na.rate) == pytest.approx(0.75, abs=0.01)
    assert na.share == pytest.approx(
        0.75, abs=0.01
    ) and na.aggregate_rate == pytest.approx(5.0, rel=0.01)
    assert out.get("bdr_output", lanes[0]).provenance.exposure == pytest.approx(
        4 * 12, rel=0.01
    )  # 12 months of 4 BDRs


def test_missing_person_coverage_makes_a_sourcing_rate_incomplete():
    months = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(24))
    lane = "segment=SMB;source=Outbound"
    rows = []
    for i in range(3):
        rows += person_rows(f"B{i}", "BDR", "BDR", "2020-01-01")
    sourced = np.full((3, 24), 4)
    for bound, complete in (("exact", "complete"), ("lower_bound", "incomplete")):
        snap = make_snapshot(
            months, rows, [f"B{i}" for i in range(3)], sourced, lanes=(lane,), teams=("AE-X", "BDR"),
            sourced_by_person=Measure(("person", "month"), sourced, bound=bound),
        )  # fmt: skip
        h = Hierarchy({lane: "*", "*": None})
        opt = dataclasses.replace(EstimateOptions(), kinds=("bdr_output",))
        out = estimate(
            snap, None, snap.roster, h, "2025-12-31", "2025-12-31T00:00:00Z", opt
        )
        assert out.get("bdr_output", lane).provenance.completeness == complete


# ---- how much thin lanes borrow, one pooling family at a time ----------------------------------------


def test_the_default_estimate_options_text_has_no_strength_choices_and_bad_ones_are_refused():
    assert "strength_choices" not in repr(EstimateOptions())
    assert "strength_choices" in repr(
        EstimateOptions(strength_choices={"deal_size": "interval_low"})
    )
    with pytest.raises(ValueError, match="family"):
        EstimateOptions(strength_choices={"deal size": "interval_low"})
    with pytest.raises(ValueError, match="strength_choice"):
        EstimateOptions(strength_choices={"deal_size": "widest"})


def fitted_by_family(snap, deals, choices):
    log: dict = {}
    out = estimate(
        snap, deals, snap.roster, hierarchy_for(snap), AS_OF, K,
        EstimateOptions(strength_choices=choices), fit_log=log,
    )  # fmt: skip
    return out, log


def test_a_choice_moves_the_strengths_of_its_own_family_and_leaves_every_other_family_alone():
    snap, _ = observable("capacity_constrained")
    deals = deals_for(snap)
    best, best_log = fitted_by_family(snap, deals, {})
    assert {"win_probability", "deal_size"} <= set(best_log)
    assert all(f.choice == "best" for fits in best_log.values() for f in fits)
    low, low_log = fitted_by_family(snap, deals, {"deal_size": "interval_low"})
    fitted = [f for f in low_log["deal_size"] if f.source == "empirical_bayes"]
    assert fitted and all(f.choice == "interval_low" for f in fitted)
    others = [f for fam, fits in low_log.items() if fam != "deal_size" for f in fits]
    assert others and all(f.choice == "best" for f in others)
    for kind in ("win_probability", "timing", "reopen", "offers_per_mql", "bdr_output"):
        for lane in best.lanes(kind):
            assert repr(best.get(kind, lane).payload) == repr(
                low.get(kind, lane).payload
            ), (kind, lane)
    assert [f.strength for f in best_log["deal_size"]] != [
        f.strength for f in low_log["deal_size"]
    ]
