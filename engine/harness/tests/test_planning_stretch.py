"""Load-dependent duration: cycle stretch under load, from stage sojourn times."""

from dataclasses import replace

import numpy as np
import pytest

from engine.harness.contract.snapshot import (
    LOST,
    OPEN,
    WON,
    DealObservations,
    Measure,
)
from engine.harness.planning.stretch import LoadOptions, estimate_load_stretch
from engine.harness.tests.planning_support import D, make_snapshot, person_rows

AS_OF = "2026-06-30"
K = "2026-06-30T00:00:00Z"
HEADS = 10
MONTHS = tuple(
    f"{2023 + k // 12}-{k % 12 + 1:02d}" for k in range(42)
)  # 2023-01 .. 2026-06
STAGES = ("S1", "S2", "Closed Won", "Closed Lost")
LANES = ("segment=SMB;source=Paid", "segment=SMB;source=Events")


def load_path(rng, lo=6.0, hi=16.0):
    """An exogenous team load, open deals per ramped head, month by month."""
    return np.round(rng.uniform(lo, hi, len(MONTHS)), 1)


def snapshot_with_load(load):
    rows = []
    for i in range(HEADS):
        rows += person_rows(f"A{i}", "AE", "AE-X", "2020-01-01")
    stock = np.round(load * HEADS + 1).astype(np.int64)[
        None, :
    ]  # the focal deal is 1 of the stock
    heads = np.full((1, len(MONTHS)), HEADS)
    return make_snapshot(
        MONTHS, rows, lanes=LANES, lane_team=("AE-X", "AE-X"),
        open_end=Measure(("lane", "month"), np.vstack([stock, np.zeros_like(stock)])),
        ramped_heads=Measure(("team", "month"), heads), heads=Measure(("team", "month"), heads),
    )  # fmt: skip


def month_of(day):
    y, m = int(str(day)[:4]), int(str(day)[5:7])
    return (y - 2023) * 12 + m - 1


def simulate(load, slope, knot, seed, n=6000, base=(30.0, 45.0)):
    """Two stages with exponential durations whose mean is base x exp(slope x max(0, load - knot)),
    the load being that of the month the stage is entered. Unfinished sojourns are censored at T."""
    rng = np.random.default_rng(seed)
    end = np.datetime64("2026-06-30")
    created = np.datetime64("2023-03-01") + rng.integers(0, 1000, n) * D
    lane = rng.integers(0, 2, n)
    tr_deal, tr_stage, tr_eff = [], [], []
    ends, outcome = [], []
    for i in range(n):
        t = created[i]
        tr_deal.append(i), tr_stage.append(0), tr_eff.append(t)
        done = True
        for s, mean in enumerate(base):
            if s == 1:
                tr_deal.append(i), tr_stage.append(1), tr_eff.append(t)
            load_here = load[month_of(t)]
            dur = max(
                1,
                int(
                    np.ceil(
                        rng.exponential(
                            mean * np.exp(slope * max(0.0, load_here - knot))
                        )
                    )
                ),
            )
            t = t + dur * D
            if t > end:
                done = False
                break
        if done:
            won = rng.random() < 0.5
            tr_deal.append(i), tr_stage.append(2 if won else 3), tr_eff.append(t)
            ends.append(t), outcome.append(WON if won else LOST)
        else:
            ends.append(np.datetime64("NaT", "D")), outcome.append(OPEN)
    ends = np.array(ends, dtype="datetime64[D]")
    nat = np.datetime64("NaT", "s")
    eff = np.array(tr_eff, dtype="datetime64[D]").astype("datetime64[s]")
    closed = ~np.isnat(ends)
    return DealObservations(
        lanes=LANES, stages=STAGES, deal_ids=np.array([f"d{i}" for i in range(n)]), created=created,
        observed_from=created, observed_to=np.full(n, end), stage_history_complete=np.ones(n, dtype=bool),
        lane_deal=np.arange(n), lane_index=lane, lane_valid_from=created,
        lane_recorded_at=created.astype("datetime64[s]"),
        transition_deal=np.array(tr_deal), transition_stage=np.array(tr_stage), transition_effective=eff,
        transition_recorded=eff, amount_deal=np.arange(n), amount_cents=np.full(n, 100_000, dtype=np.int64),
        amount_effective=created.astype("datetime64[s]"), amount_recorded=created.astype("datetime64[s]"),
        spell_deal=np.arange(n), spell_seq=np.ones(n, dtype=np.int64), spell_start=created, spell_end=ends,
        spell_outcome=np.array(outcome, dtype=np.int8),
        spell_close_date=np.where(np.array(outcome) == OPEN, np.datetime64("NaT", "D"), ends),
        spell_end_recorded_at=np.where(closed, ends.astype("datetime64[s]"), nat),
    )  # fmt: skip


def fit(slope, seed, knot=10.0, load=None, **opts):
    rng = np.random.default_rng(seed)
    load = load_path(rng) if load is None else load
    snap = snapshot_with_load(load)
    deals = simulate(load, slope, knot, seed + 1)
    return estimate_load_stretch(snap, deals, AS_OF, K, LoadOptions(knot=knot, **opts))


def test_a_known_slope_is_recovered():
    got = fit(slope=0.08, seed=3)
    assert got.status == "identified" and got.slope == pytest.approx(
        0.08, abs=0.02
    )  # stated tolerance 0.02
    assert got.slope_low95 < 0.08 < got.slope_high95
    assert got.n_above_knot > 500 and got.n_sojourns > 8000
    print(
        "STRETCH true 0.08 estimated",
        round(got.slope, 4),
        (round(got.slope_low95, 4), round(got.slope_high95, 4)),
    )


def test_a_slope_near_zero_covers_zero_when_durations_do_not_depend_on_load():
    got = fit(slope=0.0, seed=4)
    assert got.status == "identified"
    assert got.slope_low95 < 0.0 < got.slope_high95 and abs(got.slope) < 0.02
    print(
        "STRETCH true 0.0 estimated",
        round(got.slope, 4),
        (round(got.slope_low95, 4), round(got.slope_high95, 4)),
    )


def test_the_slope_is_unidentified_when_load_never_exceeds_the_knot():
    rng = np.random.default_rng(5)
    got = fit(slope=0.08, seed=5, knot=20.0, load=load_path(rng, 4.0, 12.0))
    assert got.status == "unidentified" and got.slope is None
    assert "knot" in got.reason


def test_the_default_knot_is_seventy_percent_of_an_identified_ceiling_else_the_sixtieth_percentile_of_load():
    rng = np.random.default_rng(6)
    load = load_path(rng)
    snap = snapshot_with_load(load)
    deals = simulate(load, 0.05, 10.0, 7)
    got = estimate_load_stretch(snap, deals, AS_OF, K, LoadOptions())
    team, knot, how = got.knots[0]
    assert (
        team == "AE-X" and "60th percentile" in how
    )  # no queue in this snapshot: no ceiling is identified
    assert knot == pytest.approx(np.percentile(load, 60), abs=0.2)


def test_unavailable_without_a_stock_or_deals():
    snap = snapshot_with_load(load_path(np.random.default_rng(1)))
    got = estimate_load_stretch(snap, None, AS_OF, K, LoadOptions())
    assert (
        got.status == "unavailable"
        and got.slope is None
        and "deal observations" in got.reason
    )


@pytest.mark.parametrize("name", ["open_end", "open_start", "admissions", "reopened"])
def test_a_lower_bound_workload_stock_shows_no_stretch_whichever_part_is_bounded(name):
    """The ceiling refuses a stock that is only a lower bound; the stretch reads the same stock."""
    load = load_path(np.random.default_rng(3))
    snap = snapshot_with_load(load)
    kept = getattr(snap, name)
    snap = replace(snap, **{name: Measure(kept.axes, kept.values, None, "lower_bound")})
    got = estimate_load_stretch(
        snap, simulate(load, 0.05, 10.0, 7), AS_OF, K, LoadOptions()
    )
    assert got.status == "unavailable" and got.slope is None
    assert "lower_bound" in got.reason and "stretch" in got.reason
