"""The clustered bootstrap: whole deals and persons resampled, months in blocks, everything refitted."""

import dataclasses
import itertools

import numpy as np
import pytest

from engine.harness.contract.snapshot import (
    Measure,
    RosterObservation,
    RosterObservations,
)
from engine.harness.planning.estimate import (
    EstimateOptions,
    estimate,
    estimate_draws,
    resample_deals,
    resample_persons,
)
from engine.harness.planning.incidence import IncidenceOptions
from engine.harness.planning.pooling import Hierarchy, PoolOptions
from engine.harness.planning.stretch import LoadOptions
from engine.harness.tests.planning_support import (
    D,
    make_deals,
    make_snapshot,
    person_rows,
)

AS_OF = "2025-12-31"
K = "2025-12-31T00:00:00Z"
MONTHS = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(24))
OPTIONS = EstimateOptions(
    incidence=IncidenceOptions(recency_months=6, lag_quantile=None),
    kinds=("win_probability",),
)


DAY_OF_INTEREST = 45


def truth_at(day, rate_win, rate_loss):
    total = rate_win + rate_loss
    return rate_win / total * (1 - np.exp(-total * day))


def world(sizes, seed, win_means=None, loss_mean=120.0):
    """Lanes under one parent; exponential win and loss times with lane-specific win means."""
    rng = np.random.default_rng(seed)
    lanes = tuple(f"segment=S{i};source=Paid" for i in range(len(sizes)))
    win_means = win_means or [80.0] * len(sizes)
    created, lane, win, loss = [], [], [], []
    for i, n in enumerate(sizes):
        created.append(np.datetime64("2025-04-01") + rng.integers(0, 200, n) * D)
        lane.append(np.full(n, i))
        win.append(rng.exponential(win_means[i], n))
        loss.append(rng.exponential(loss_mean, n))
    deals = make_deals(
        created=np.concatenate(created), lane=np.concatenate(lane), win_t=np.concatenate(win),
        loss_t=np.concatenate(loss), world_end=np.datetime64(AS_OF), lanes=lanes,
    )  # fmt: skip
    snap = make_snapshot(MONTHS, [], lanes=lanes)
    h = Hierarchy({lane: "*" for lane in lanes} | {"*": None})
    return snap, deals, h, lanes


def creation_p(a_set, lane):
    cell = a_set.get("win_probability", lane).payload.creation
    got = cell.incidence.win_by(DAY_OF_INTEREST)
    return (
        got if isinstance(got, float) else got.lower_bound
    )  # beyond the support: what is supported


def replicate_values(sizes, seed, n=40, win_means=None):
    snap, deals, h, lanes = world(sizes, seed, win_means)
    sets = estimate_draws(
        snap,
        deals,
        snap.roster,
        h,
        AS_OF,
        K,
        OPTIONS,
        np.random.default_rng(seed + 1),
        n,
    )
    return lanes, np.array([[creation_p(s, lane) for lane in lanes] for s in sets])


def test_thin_sibling_lanes_move_together_across_replicates():
    # a declared prior strength of 60 pseudo-deals: each thin lane leans on the parent it shares
    options = dataclasses.replace(OPTIONS, pool=PoolOptions(strength=60.0))
    snap, deals, h, lanes = world([25, 25, 25, 400], 4)
    sets = estimate_draws(
        snap, deals, snap.roster, h, AS_OF, K, options, np.random.default_rng(5), 60
    )
    vals = np.array([[creation_p(s, lane) for lane in lanes] for s in sets])
    corr = np.corrcoef(vals[:, 0], vals[:, 1])[0, 1]
    assert corr > 0.3  # the shared parent is refitted in every replicate


def test_replicate_spread_for_a_thin_lane_is_wider_than_for_a_thick_one():
    # lanes whose win times truly differ: a thin lane has little to pool with, a thick one has its own
    _, vals = replicate_values(
        [25, 25, 25, 400, 400, 400], seed=5, n=60, win_means=[40, 80, 160, 40, 80, 160]
    )
    thin, thick = vals[:, :3].std(axis=0).mean(), vals[:, 3:].std(axis=0).mean()
    assert thin > 1.3 * thick


def test_replicates_are_reproducible_from_the_generator():
    snap, deals, h, lanes = world([40, 40, 40], seed=6)
    a = estimate_draws(
        snap, deals, snap.roster, h, AS_OF, K, OPTIONS, np.random.default_rng(9), 3
    )
    b = estimate_draws(
        snap, deals, snap.roster, h, AS_OF, K, OPTIONS, np.random.default_rng(9), 3
    )
    assert [creation_p(s, lanes[0]) for s in a] == [creation_p(s, lanes[0]) for s in b]


def test_resampled_deals_stay_whole_and_inside_their_lane():
    _, deals, _, _ = world([30, 50], seed=7)
    rs = resample_deals(deals, np.random.default_rng(1))
    assert rs.n_deals == deals.n_deals
    first = np.searchsorted(rs.lane_deal, np.arange(rs.n_deals))
    assert (rs.lane_index[first] == 0).sum() == 30 and (
        rs.lane_index[first] == 1
    ).sum() == 50
    assert len(set(rs.deal_ids.tolist())) == rs.n_deals  # copies are separate deals
    # a deal's spells, transitions and amounts travel with it
    assert np.array_equal(
        np.bincount(rs.spell_deal, minlength=rs.n_deals), np.ones(rs.n_deals)
    )


def test_resampled_persons_are_whole_copies_with_their_sourcing():
    rows = []
    for i in range(5):
        rows += person_rows(f"P{i}", "AE", "AE-X", "2020-01-01")
    counts = np.arange(5)[:, None] * np.ones((1, 24), dtype=int)
    snap = make_snapshot(MONTHS, rows, [f"P{i}" for i in range(5)], counts)
    rs = resample_persons(snap, np.random.default_rng(2))
    assert len(rs.persons) == 5 and len(set(rs.persons)) == 5
    for k, pid in enumerate(rs.persons):
        origin = int(pid.split("#")[0][1:])
        assert (
            rs.sourced_by_person.values[k] == origin
        ).all()  # the sourcing is the same person's


def test_resampled_persons_ignore_roster_rows_not_effective_by_T_or_not_recorded_by_K():
    rows = []
    for i in range(6):
        rows += person_rows(f"P{i}", "AE", "AE-X", "2020-01-01")
    counts = np.arange(6)[:, None] * np.ones((1, 24), dtype=int)
    snap = make_snapshot(MONTHS, rows, [f"P{i}" for i in range(6)], counts)
    later = [
        # known after K, effective before T: a move to another team and segment
        RosterObservation(
            "P1", "AE", "AE-Y", "ENT", "2020-01-01", None, None,
            "2025-06-01T00:00:00Z", "2026-03-01T00:00:00Z",
        ),
        # recorded in time, but effective after T
        RosterObservation(
            "P2", "BDR", "BDR-X", "ENT", "2026-02-01", None, None,
            "2026-02-01T00:00:00Z", "2025-12-01T00:00:00Z",
        ),
    ]  # fmt: skip
    more = dataclasses.replace(
        snap, roster=RosterObservations(snap.roster.rows + tuple(later))
    )
    for seed in range(5):
        a = resample_persons(snap, np.random.default_rng(seed), None, AS_OF, K)
        b = resample_persons(more, np.random.default_rng(seed), None, AS_OF, K)
        assert a.roster.rows == b.roster.rows and a.persons == b.persons


def test_calibration_of_the_replicate_interval_for_a_lanes_win_incidence():
    """Across simulated datasets the 10th-90th replicate interval for one lane's incidence of a win
    by day 45 should hold the truth about 80% of the time (declared band: 70% to 90%).
    The number is printed; the band is not tuned."""
    rng = np.random.default_rng(100)
    hits, datasets, reps = 0, 50, 20
    for d in range(datasets):
        win_means = list(rng.uniform(50, 130, 3))
        snap, deals, h, lanes = world([60, 60, 60], seed=1000 + d, win_means=win_means)
        sets = estimate_draws(
            snap,
            deals,
            snap.roster,
            h,
            AS_OF,
            K,
            OPTIONS,
            np.random.default_rng(d),
            reps,
        )
        got = np.array([creation_p(s, lanes[0]) for s in sets])
        low, high = np.percentile(got, [10, 90])
        truth = truth_at(DAY_OF_INTEREST, 1 / win_means[0], 1 / 120.0)
        hits += low <= truth <= high
    coverage = hits / datasets
    print(
        f"CALIBRATION coverage of the 10-90 interval: {coverage:.3f} over {datasets} datasets"
    )
    assert (
        0.6 <= coverage <= 0.95
    )  # 50 datasets: a wide band; the 200-dataset number is in the report


# ---- a replicate averages back to its point estimate ------------------------------------------------

REPLICATES = 200
SIZE_LANES = ("segment=Enterprise;source=Paid", "segment=SMB;source=Paid")


def size_world(seed=3):
    """A thin Enterprise lane (18 wins of 44 deals, one of them a $3M whale among $100k wins), below
    the wins a segment needs to define a large deal, beside a thick SMB lane."""
    rng = np.random.default_rng(seed)
    n_e, won_e, n_s = 44, 18, 120
    n = n_e + n_s
    ent = np.arange(n_e) < won_e
    cents = np.r_[np.full(n_e, 100_000_00), np.full(n_s, 10_000_00)].astype(np.int64)
    cents[0] = 3_000_000_00
    deals = make_deals(
        created=np.datetime64("2024-08-01") + rng.integers(0, 300, n) * D,
        lane=np.r_[np.zeros(n_e, int), np.ones(n_s, int)],
        win_t=np.r_[np.where(ent, 20.0, 1e9), np.full(n_s, 20.0)],
        loss_t=np.r_[np.where(ent, 1e9, 20.0), np.full(n_s, 1e9)],
        world_end=np.datetime64("2026-01-31"), lanes=SIZE_LANES, amount_cents=cents,
    )  # fmt: skip
    months = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(26))
    return make_snapshot(months, [], lanes=SIZE_LANES), deals


def size_draws(seed=1, n=REPLICATES):
    snap, deals = size_world()
    h = Hierarchy.by_dimensions(SIZE_LANES, ("source", "segment"))
    opt = dataclasses.replace(EstimateOptions(), size_months=36, kinds=("deal_size",))
    args = (snap, deals, snap.roster, h, "2026-01-31", "2026-01-31T00:00:00Z", opt)
    point = estimate(*args).get("deal_size", SIZE_LANES[0]).payload
    sets = estimate_draws(*args, np.random.default_rng(seed), n)
    return point, [s.get("deal_size", SIZE_LANES[0]).payload for s in sets]


def test_a_segment_without_a_large_deal_cut_has_none_in_any_replicate():
    # at the point the Enterprise segment has too few wins to define a large deal, so its whale is
    # an ordinary win; a replicate that happens to hold 20 wins must not turn it into a large one
    point, got = size_draws()
    assert point.large_share == 0.0 and point.large_mean_dollars is None
    assert all(g.large_share == 0.0 and g.large_mean_dollars is None for g in got)


def test_a_thin_lanes_replicate_deal_size_averages_back_to_its_point_estimate():
    # the shrinkage toward the parent depends on the lane's own spread: a replicate that drops the
    # whale would trust its lane far more than the point does, unless the point's spread is kept
    point, got = size_draws()
    mean = np.mean([g.expected_dollars for g in got])
    assert mean == pytest.approx(point.expected_dollars, rel=0.25)


def test_a_segment_with_one_sourcer_keeps_its_own_rate_in_every_replicate():
    # one Enterprise BDR beside six SMB ones: resampling persons from the whole roster would drop
    # the Enterprise BDR from a third of the replicates, leaving the lane to the (much higher) rate
    # of its sibling lanes. Persons are drawn within their role and segment, like deals within lane.
    months = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(24))
    lanes = ("segment=Enterprise;source=Outbound", "segment=SMB;source=Outbound")
    rng = np.random.default_rng(8)
    ids = ["E0"] + [f"S{i}" for i in range(6)]
    rows = person_rows("E0", "BDR", "BDR", "2020-01-01", segment="Enterprise")
    rows += person_rows(
        "E-old", "BDR", "BDR", "2019-01-01", "2021-06-30", segment="Enterprise"
    )
    for pid in ids[1:]:
        rows += person_rows(pid, "BDR", "BDR", "2020-01-01", segment="SMB")
    sourced = np.vstack(
        [rng.poisson(1.0, (1, 24)), rng.poisson(8.0, (6, 24))]
    )  # E-old has no row
    snap = make_snapshot(
        months, rows, ids, sourced, lanes=lanes, teams=("AE-X", "BDR"),
        lane_team=("AE-X", "AE-X"),
        opportunities_created=Measure(("lane", "month"), np.full((2, 24), 5)),
    )  # fmt: skip
    h = Hierarchy.by_dimensions(lanes, ("source", "segment"))
    opt = EstimateOptions(kinds=("bdr_output",))
    args = (snap, None, snap.roster, h, "2025-12-31", "2025-12-31T00:00:00Z", opt)
    point = estimate(*args).get("bdr_output", lanes[0]).payload.rate
    sets = estimate_draws(*args, np.random.default_rng(2), 100)
    got = [s.get("bdr_output", lanes[0]).payload for s in sets]
    assert all(hasattr(g, "rate") for g in got)  # none left to a sibling lane's rate
    assert np.mean([g.rate for g in got]) == pytest.approx(point, rel=0.25)


# ---- replicates hold the point's count-pool strengths ------------------------------------------------


def size_args():
    snap, deals = size_world()
    h = Hierarchy.by_dimensions(SIZE_LANES, ("source", "segment"))
    opt = dataclasses.replace(EstimateOptions(), size_months=36, kinds=("deal_size",))
    return snap, deals, h, opt


def test_replicates_hold_the_share_strength_of_the_point_and_the_point_is_unchanged(
    monkeypatch,
):
    from engine.harness.planning import estimate as module

    snap, deals, h, opt = size_args()
    args = (snap, deals, snap.roster, h, "2026-01-31", "2026-01-31T00:00:00Z", opt)
    before = repr(estimate(*args))
    seen = []
    real = module.pool_beta_binomial

    def spy(*a, **kw):
        out = real(*a, **kw)
        seen.append({e.prior_source for e in out.estimates.values()})
        return out

    monkeypatch.setattr(module, "pool_beta_binomial", spy)
    assert repr(estimate(*args)) == before
    assert all("frozen" not in s for s in seen)
    seen.clear()
    estimate_draws(*args, np.random.default_rng(1), 3)
    point, replicates = seen[0], seen[1:]
    assert "frozen" not in point and len(replicates) == 3
    assert all("frozen" in s for s in replicates)


def test_a_point_frame_records_the_strength_the_point_used_whatever_the_options():
    from engine.harness.planning.estimate import _point_frame

    snap, deals, h, opt = size_args()
    when = ("2026-01-31", "2026-01-31T00:00:00Z")
    forced = dataclasses.replace(opt, pool=PoolOptions(strength=60.0))
    got = _point_frame(snap, deals, h, *when, forced).strengths["deal_size/share"]
    assert got and set(got.values()) == {60.0}
    fell_back = _point_frame(snap, deals, h, *when, opt).strengths["deal_size/share"]
    assert set(fell_back.values()) == {
        PoolOptions().fallback_strength
    }  # too few siblings to fit


def test_the_strengths_of_one_pool_cannot_be_applied_to_another():
    from engine.harness.planning.estimate import PointFrame, _context
    from engine.harness.planning.pooling import Counts, pool_gamma_poisson

    snap, _, h, opt = size_args()
    frame = PointFrame(strengths={"run_rate": {"segment=SMB": 3.0, "*": 9.0}})
    ctx = _context(snap, h, "2026-01-31", "2026-01-31T00:00:00Z", opt, None, frame)
    data = {
        "segment=Enterprise": Counts(2.0, 10.0),
        "segment=SMB": Counts(3.0, 10.0),
        "segment=Mid": Counts(4.0, 10.0),
    }
    hier = Hierarchy({k: "*" for k in data} | {"*": None})
    same = ctx.count_pool(pool_gamma_poisson, "run_rate", data, hier, PoolOptions())
    other = ctx.count_pool(
        pool_gamma_poisson, "offers_per_mql", data, hier, PoolOptions()
    )
    assert same.estimates["segment=SMB"].prior_source == "frozen"
    assert same.estimates["segment=Mid"].prior_source != "frozen"  # not at the point
    assert all(e.prior_source != "frozen" for e in other.estimates.values())


# ---- month blocks are circular -----------------------------------------------------------------------


def block_counts(n, length, draws=3000, seed=1):
    from engine.harness.planning.estimate import _blocks

    rng = np.random.default_rng(seed)
    idx = list(range(n))
    return np.sum(
        [np.bincount(_blocks(idx, rng, length), minlength=n) for _ in range(draws)],
        axis=0,
    )


@pytest.mark.parametrize("n, length", [(12, 3), (12, 5), (7, 2)])
def test_every_month_of_a_window_is_drawn_equally_often(n, length):
    # a start restricted to 0..n-length draws the window's first and last months less often (for 12
    # months in blocks of 3 the edge months at 0.4 of the middle ones), which biases anything that
    # differs at the edges; 3000 draws put each count within 3 percent (5 sd) of its expected 3000
    counts = block_counts(n, length)
    assert counts.sum() == 3000 * n
    assert counts == pytest.approx(3000, rel=0.06)


def test_blocks_are_runs_of_consecutive_entries_modulo_the_window():
    from engine.harness.planning.estimate import _blocks

    idx = [10, 20, 30, 40, 50, 60, 70]
    rng = np.random.default_rng(2)
    wrapped = False
    for _ in range(200):
        got = _blocks(idx, rng, 3)
        assert len(got) == len(idx) and set(got) <= set(idx)
        for s in range(0, len(got), 3):  # each run of 3 (the last may be cut short)
            run = [idx.index(g) for g in got[s : s + 3]]
            assert all((b - a) % len(idx) == 1 for a, b in itertools.pairwise(run))
            wrapped |= run != sorted(run)
    assert wrapped  # a run crosses the end of the window


def test_blocks_of_nothing_a_window_no_longer_than_the_block_or_a_single_month():
    from engine.harness.planning.estimate import _blocks

    rng = np.random.default_rng(3)
    assert _blocks([], rng, 3) == []
    assert _blocks([5], rng, 3) == [5]
    got = _blocks([1, 2, 3], rng, 9)  # the block is the whole window, started anywhere
    assert sorted(got) == [1, 2, 3] and got in ([1, 2, 3], [2, 3, 1], [3, 1, 2])
    singles = _blocks([1, 2, 3, 4], rng, 1)  # length 1: independent months
    assert len(singles) == 4 and set(singles) <= {1, 2, 3, 4}


# ---- capacity fits in a replicate use the point's roster ---------------------------------------------

CAPACITY_KINDS = ("carrying_ceiling", "load_stretch")


def by_month(values):
    return Measure(("lane", "month"), values)


def capacity_world(pressed, seed=3, slope=0.08):
    """The load-stretch fixture (a known slope, simulated stage durations) on a team whose heads come
    from a roster that changes over time (two departures, four hires), with the snapshot's own head
    counts masked so that heads are read from the roster, as for a real snapshot. Admissions flow every
    month and demand expires for want of capacity in the months `pressed`."""
    from engine.harness.planning.roster import people_at
    from engine.harness.planning.workload import CeilingOptions, ramped_heads_by_month
    from engine.harness.tests import test_planning_stretch as st

    people = (
        *((f"A{i}", "2020-01-01", None) for i in (0, 2, 4, 5)),
        ("A1", "2020-01-01", "2023-06-15"),
        ("A3", "2020-01-01", "2024-08-15"),
        ("A6", "2023-03-01", None),
        ("A7", "2023-09-01", None),
        ("A8", "2024-05-01", None),
        ("A9", "2024-11-01", None),
    )
    rows = [r for p in people for r in person_rows(p[0], "AE", "AE-X", p[1], p[2])]
    n = len(st.MONTHS)
    no_heads = Measure(
        ("team", "month"),
        np.zeros((1, n), dtype=np.int64),
        np.ones((1, n), dtype=bool),
    )
    bare = make_snapshot(
        st.MONTHS, rows, [p[0] for p in people],
        np.ones((len(people), n), dtype=np.int64),  # persons, so that resampling rebuilds them
        lanes=st.LANES, lane_team=("AE-X", "AE-X"),
        ramped_heads=no_heads, heads=no_heads,
    )  # fmt: skip
    roster = people_at(bare.roster, st.AS_OF, st.K)
    heads, _, _ = ramped_heads_by_month(bare, 0, "AE-X", roster, CeilingOptions())
    load = st.load_path(np.random.default_rng(seed))
    stock = np.zeros((len(st.LANES), n), dtype=np.int64)
    stock[0] = np.round(load * heads + 1)
    admitted = np.zeros_like(stock)
    admitted[0] = 3
    exits = np.zeros((len(st.LANES), n, 1), dtype=np.int64)
    exits[0, list(pressed), 0] = 2
    snap = dataclasses.replace(
        bare, open_end=by_month(stock), open_start=by_month(stock),
        exits=Measure(("lane", "month", "reason"), exits), admissions=by_month(admitted),
    )  # fmt: skip
    deals = st.simulate(load, slope, 10.0, seed + 1)
    h = Hierarchy({lane: "*" for lane in st.LANES} | {"*": None})
    opt = EstimateOptions(
        incidence=IncidenceOptions(lag_quantile=None),
        load=dataclasses.replace(LoadOptions(), knot=10.0, lag_quantile=None),
        kinds=CAPACITY_KINDS,
    )
    return snap, deals, h, opt


def capacity_args(pressed):
    from engine.harness.tests.test_planning_stretch import AS_OF as when
    from engine.harness.tests.test_planning_stretch import K as known

    snap, deals, h, opt = capacity_world(pressed)
    return snap, deals, snap.roster, h, when, known, opt


LATE = range(
    30, 42
)  # twelve months of waiting demand, after the last departure's overhang


def capacity_draws(pressed, n=30, seed=1):
    args = capacity_args(pressed)
    point = estimate(*args)
    sets = estimate_draws(*args, np.random.default_rng(seed), n)
    return point, sets


def test_replicates_fit_the_stretch_on_the_points_heads_so_its_slope_is_not_attenuated():
    # heads and load from resampled persons are noisy in the regressor, which flattens the slope
    point, sets = capacity_draws(LATE)
    slope = point.get("load_stretch", "*").payload.slope
    got = [s.get("load_stretch", "*").payload.slope for s in sets]
    assert np.mean(got) == pytest.approx(
        slope, rel=0.12
    )  # deals-only resampling: within sampling noise


def test_the_capacity_fits_of_a_replicate_receive_the_points_snapshot(
    monkeypatch,
):
    from engine.harness.planning import estimate as module

    args = capacity_args(LATE)
    snap = args[0]
    seen = []
    for name in ("estimate_load_stretch", "estimate_ceilings"):
        real = getattr(module, name)

        def spy(snapshot, *a, _real=real, **kw):
            seen.append(snapshot)
            return _real(snapshot, *a, **kw)

        monkeypatch.setattr(module, name, spy)
    estimate_draws(*args, np.random.default_rng(1), 2)
    assert len(seen) >= 4  # each replicate's two fits, and the frame's own
    assert all(r is snap for r in seen)


def test_a_replicate_never_identifies_a_ceiling_where_the_point_could_not():
    # a month drawn twice counts as two constrained months, so a point with too few can look identified
    point, sets = capacity_draws((20, 28), n=40)
    p = point.get("carrying_ceiling", "AE-X").payload
    assert p.status == "unidentified"
    got = [s.get("carrying_ceiling", "AE-X").payload for s in sets]
    assert all(g.status == "unidentified" and g.ceiling is None for g in got)
    assert all(g.reason == p.reason for g in got)


def test_where_the_point_identified_a_ceiling_the_replicates_still_vary_around_it():
    point, sets = capacity_draws(LATE)
    p = point.get("carrying_ceiling", "AE-X").payload
    got = [s.get("carrying_ceiling", "AE-X").payload for s in sets]
    assert p.status == "estimated"
    assert all(g.status == "estimated" for g in got)
    values = [g.ceiling for g in got]
    assert len(set(values)) > 1  # the resampled months move it: it is not frozen
    assert np.mean(values) == pytest.approx(p.ceiling, rel=0.1)


def test_a_team_the_point_capped_is_capped_in_every_replicate():
    # three constrained months is the least that identifies a ceiling: a resample often holds fewer,
    # and a team with no ceiling is treated as uncapped, so those replicates must keep the point's
    point, sets = capacity_draws((34, 36, 38), n=40)
    p = point.get("carrying_ceiling", "AE-X").payload
    assert p.status == "estimated" and p.constrained_months == 3
    got = [s.get("carrying_ceiling", "AE-X").payload for s in sets]
    assert all(g.status == "estimated" and g.ceiling is not None for g in got)
    values = [g.ceiling for g in got]
    assert any(
        v == p.ceiling for v in values
    )  # a replicate that could not refit holds the point's
    assert any(v != p.ceiling for v in values)  # one that could refits to its own
