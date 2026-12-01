"""The bridge run three times: with each fitted strength at its best, and at either end of its own interval."""

import dataclasses

from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.sensitivity import (
    BORROW_LEAST,
    BORROW_MOST,
    CHOICES,
    bridge_sensitivity,
)
from engine.harness.tests import bridge_support as bs
from engine.harness.tests.forecast_support import deal_size

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)


def plan():
    return bs.plan(
        inputs=[
            *bs.win_rate(bs.SMB, 0.9),
            *bs.average_deal(bs.SMB, 2_000_000),
        ]
    )


def states():
    return bs.state(bs.FREEZE), bs.state(bs.TODAY)


def run(reestimate):
    freeze, today = states()
    return (
        freeze,
        today,
        bridge_sensitivity(freeze, today, plan(), bs.TODAY, OPTIONS, reestimate),
    )


def unmoved(state, choice):
    return state.evidence


def moved(state, choice):
    """A stand-in for re-estimating: the deal size is lower when the lane borrows least, higher when most."""
    size = {"interval_low": 8_000.0, "interval_high": 15_000.0}[choice]
    return bs.stamped(
        bs.evidence_at(**{f"deal_size|{bs.SMB}": deal_size(size)}), state.as_of
    )


def test_the_best_run_is_the_ordinary_bridge_itself():
    freeze, today, s = run(unmoved)
    plain = gap_bridge(freeze, today, plan(), bs.TODAY, OPTIONS)
    assert s.bridges["best"].total == plain.total
    assert s.bridges["best"].items == plain.items
    assert s.bridges["best"].by_lane == plain.by_lane


def test_the_alternates_are_the_two_ends_of_the_choice_and_reestimate_both_states():
    seen = []

    def spy(state, choice):
        seen.append((state.as_of, choice))
        return state.evidence

    run(spy)
    assert CHOICES == {
        "best": "best",
        BORROW_LEAST: "interval_low",
        BORROW_MOST: "interval_high",
    }
    assert sorted(seen) == sorted(
        (d, c) for d in (bs.FREEZE, bs.TODAY) for c in ("interval_low", "interval_high")
    )


def test_when_nothing_moves_the_three_values_agree_everywhere():
    _, _, s = run(unmoved)
    total = s.forecast_total()
    assert total.best == total.borrow_least == total.borrow_most
    for t in s.forecast_by_lane().values():
        assert t.best == t.borrow_least == t.borrow_most
    for removal, add_back in s.items().values():
        assert removal.best == removal.borrow_least == removal.borrow_most
        assert add_back.best == add_back.borrow_least == add_back.borrow_most


def test_a_moved_strength_shows_in_the_forecast_and_in_the_items_as_three_values():
    _, _, s = run(moved)
    total = s.forecast_total()
    assert len({total.best, total.borrow_least, total.borrow_most}) > 1
    assert set(s.forecast_by_lane()) == {"segment=SMB", "segment=Mid-Market"}
    removals = [r for r, _ in s.items().values()]
    assert any(len({r.best, r.borrow_least, r.borrow_most}) > 1 for r in removals)
    assert s.forecast_total().best == s.bridges["best"].total.forecast_cents


def test_an_item_without_dollars_in_one_run_is_none_there_not_zero():
    _, _, s = run(unmoved)
    (removal, _) = next(iter(s.items().values()))
    gone = dataclasses.replace(
        s.bridges["best"].items[0],
        removal_dollars=dataclasses.replace(
            s.bridges["best"].items[0].removal_dollars, cents=None, reason="x"
        ),
    )
    s2 = dataclasses.replace(
        s,
        bridges={
            **s.bridges,
            "best": dataclasses.replace(
                s.bridges["best"], items=(gone, *s.bridges["best"].items[1:])
            ),
        },
    )
    got = s2.items()[(gone.metric, gone.plan_lane)][0]
    assert got.best is None and got.borrow_least == removal.borrow_least


def test_the_module_does_not_import_duckdb():
    from pathlib import Path

    import engine.harness.planning.sensitivity as m

    assert "duckdb" not in Path(m.__file__).read_text()


def test_a_bridge_already_run_is_taken_as_the_best_run_not_run_again():
    freeze, today = states()
    ordinary = gap_bridge(freeze, today, plan(), bs.TODAY, OPTIONS)
    s = bridge_sensitivity(
        freeze, today, plan(), bs.TODAY, OPTIONS, unmoved, best=ordinary
    )
    assert s.bridges["best"] is ordinary
