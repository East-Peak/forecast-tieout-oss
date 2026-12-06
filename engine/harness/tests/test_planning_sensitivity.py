"""The bridge run three ways, one pooling family at a time."""

import dataclasses
import json
import os
from pathlib import Path

import pytest

from engine.harness.planning import sensitivity
from engine.harness.planning.bridge import RunStatus, gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.sensitivity import (
    BORROW_LEAST,
    BORROW_MOST,
    CHOICES,
    _coverage_differs,
    bridge_sensitivity,
)
from engine.harness.scripts.screen_data import sensitivity_block
from engine.harness.tests import bridge_support as bs
from engine.harness.tests.sensitivity_support import MOVES, Workers, fit, reestimate

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)


def plan():
    return bs.plan(
        inputs=[*bs.win_rate(bs.SMB, 0.9), *bs.average_deal(bs.SMB, 2_000_000)]
    )


def states():
    return bs.state(bs.FREEZE), bs.state(bs.TODAY)


def run(**kw):
    freeze, today = states()
    s = bridge_sensitivity(freeze, today, plan(), bs.TODAY, OPTIONS, reestimate(**kw))
    return freeze, today, s


def test_the_best_run_is_the_ordinary_bridge_itself():
    freeze, today, s = run()
    plain = gap_bridge(freeze, today, plan(), bs.TODAY, OPTIONS)
    assert s.best.total == plain.total and s.best.items == plain.items
    ordinary = bridge_sensitivity(
        freeze, today, plan(), bs.TODAY, OPTIONS, reestimate(), best=plain
    )
    assert ordinary.best is plain


def test_each_family_is_re_estimated_alone_at_each_end_in_both_states():
    seen = []
    run(log=seen)
    families = {c[0][0] for _, c in [(a, b) for a, b in seen] if c}
    assert "win_probability" in families and "deal_size" in families
    for family in ("win_probability", "deal_size"):
        for end in ("interval_low", "interval_high"):
            assert sorted(a for a, c in seen if c == ((family, end),)) == sorted(
                [bs.FREEZE, bs.TODAY]
            )
    assert all(len(c) == 1 for _, c in seen)
    assert CHOICES[BORROW_LEAST] == "interval_low" and CHOICES[BORROW_MOST] == "interval_high"  # fmt: skip


def test_a_family_with_no_fitted_strength_gets_no_run_and_says_why():
    _, _, s = run(size=MOVES)
    skipped = s.families["offers_per_mql"]
    assert "no fitted strength" in skipped.skipped and skipped.bridges == {}
    assert "offers_per_mql" not in s.forecast_total()
    assert set(s.varied()) == {"win_probability", "deal_size"} - {
        k for k, f in s.families.items() if f.skipped
    }


def test_a_family_whose_strengths_do_not_move_is_skipped_with_that_reason():
    _, _, s = run(size=MOVES)
    assert s.families["deal_size"].skipped.startswith("no fitted strength moves")
    assert "deal_size" not in s.forecast_total()


def test_an_end_where_nothing_moves_reuses_the_best_bridge_instead_of_running_it_again():
    freeze, today = states()

    def one_end(state, requested):
        ((family, choice),) = requested.items() if requested else ((None, None),)
        moved = choice == "interval_high"
        return state.evidence, {
            family: [fit(choice, moved=moved)]
        } if family == "win_probability" else {}

    s = bridge_sensitivity(freeze, today, plan(), bs.TODAY, OPTIONS, one_end)
    runs = s.families["win_probability"]
    assert runs.unchanged == (BORROW_LEAST,) and runs.bridges[BORROW_LEAST] is s.best
    assert runs.bridges[BORROW_MOST] is not s.best


def test_the_forecast_triples_are_per_family_and_per_lane():
    _, _, s = run(size=MOVES)
    total = s.forecast_total()["win_probability"]
    assert len({total.best, total.borrow_least, total.borrow_most}) > 1
    assert total.best == s.best.total.forecast_cents
    lanes = s.forecast_by_lane()["win_probability"]
    assert set(lanes) == {"segment=SMB", "segment=Mid-Market"}
    assert lanes["segment=SMB"].best == next(
        x.forecast_cents for x in s.best.by_lane if x.lane == "segment=SMB"
    )


def test_an_item_takes_its_values_from_its_own_family_and_an_unpooled_one_is_not_varied():
    _, _, s = run(size=MOVES)
    items = s.items()
    win = items[("win_rate", "segment=SMB;source=Paid")]
    assert win.family == "win_probability" and win.not_varied == ""
    assert win.removal.best == next(
        i.removal_dollars.cents for i in s.best.items if i.metric == "win_rate"
    )
    deal = items[("average_deal", "segment=SMB;source=Paid")]
    assert deal.family == "deal_size" and deal.removal is None
    assert "no fitted strength moves" in deal.not_varied
    for metric in ("provisional_ramp_days", "provisional_planned_heads"):
        unpooled = s._item(metric, "role=AE")
        assert unpooled.family is None and unpooled.removal is None
        assert "not pooled" in unpooled.not_varied


def test_the_witnesses_say_what_each_estimate_reports_it_did():
    _, _, s = run(size=MOVES)
    low = s.families["win_probability"].witnesses[BORROW_LEAST]
    assert [w.state for w in low] == ["freeze", "today"]
    for w in low:
        assert dict(w.requested) == {"win_probability": "interval_low"}
        observed = dict(w.observed)
        assert observed["win_probability"] == ("interval_low",)
        assert observed["deal_size"] == ("best",)
    assert s.best_witnesses is None


def test_runs_that_differ_in_which_lanes_they_could_forecast_are_flagged_with_what_differs():
    _, _, s = run(size=MOVES)
    b = s.best
    status = [
        dataclasses.replace(x, unavailable=(("segment=SMB;source=Paid", "no future"),))
        if x.run == "D" and x.lane == "segment=SMB"
        else x
        for x in b.run_status
    ]
    other = dataclasses.replace(b, run_status=tuple(status))
    assert _coverage_differs([b, b, b], None) == ""
    said = _coverage_differs([b, other, b], "segment=SMB")
    assert "D/segment=SMB" in said and "no future" in said
    assert _coverage_differs([b, other], "segment=Mid-Market") == ""


def test_the_module_does_not_import_duckdb():
    import engine.harness.planning.sensitivity as m

    assert "duckdb" not in Path(m.__file__).read_text()


def test_no_run_status_is_lost_on_the_alternates():
    _, _, s = run(size=MOVES)
    runs = s.families["win_probability"].bridges
    assert all(isinstance(x, RunStatus) for b in runs.values() for x in b.run_status)
    assert all(b.run_status for b in runs.values())


# ---- cost: families that feed no item are not run; a state with nothing to move is not re-estimated ----


def best_fits(**by_family):
    """The fits the two best estimates would report: a fitted strength at its best (10) with a given interval."""
    out = {family: [fit("best", interval=iv)] for family, iv in by_family.items()}
    return {"freeze": out, "today": out}


def counted(log):
    def run(state, requested):
        log.append((state.as_of, tuple(requested.items())))
        evidence, _ = reestimate(size=MOVES)(state, requested)
        ((family, choice),) = requested.items()
        return evidence, {family: [fit(choice)]}

    return run


def test_families_that_feed_no_plan_assumption_are_listed_not_run_and_never_estimated():
    seen = []
    freeze, today = states()
    s = bridge_sensitivity(freeze, today, plan(), bs.TODAY, OPTIONS, counted(seen))
    for family in ("reopen", "run_rate"):
        assert s.families[family].not_run == "feeds no plan assumption"
        assert s.families[family].bridges == {} and family not in s.forecast_total()
    assert not any(c and c[0][0] in ("reopen", "run_rate") for _, c in seen)


def test_an_end_that_nothing_can_move_is_not_estimated_and_reuses_the_best_bridge_and_states():
    seen = []
    freeze, today = states()
    known = best_fits(
        win_probability=(2.0, 400.0), deal_size=(2.0, 10.0)
    )  # deal_size: high end is the best
    s = bridge_sensitivity(
        freeze, today, plan(), bs.TODAY, OPTIONS, counted(seen), best_fits=known
    )
    deal = s.families["deal_size"]
    assert deal.unchanged == (BORROW_MOST,) and deal.bridges[BORROW_MOST] is s.best
    assert not any(c == (("deal_size", "interval_high"),) for _, c in seen)
    reused = deal.witnesses[BORROW_MOST]
    assert [w.reused for w in reused] == [True, True]
    assert all(c == ("best",) for w in reused for _, c in w.observed)
    assert not any(
        c and c[0][0] == "offers_per_mql" for _, c in seen
    )  # nothing fitted: no estimate at all
    assert s.families["offers_per_mql"].skipped.startswith("no fitted strength")
    assert sorted(
        a for a, c in seen if c == (("win_probability", "interval_high"),)
    ) == sorted([bs.FREEZE, bs.TODAY])


def test_a_triple_names_its_unchanged_ends_and_an_item_counts_moved_strengths_at_the_bound():
    freeze, today = states()
    known = best_fits(win_probability=(2.0, 400.0), deal_size=(2.0, 10.0))

    def open_high(state, requested):
        evidence, _ = reestimate(size=MOVES)(state, requested)
        ((family, choice),) = requested.items()
        return evidence, {family: [fit(choice, bound=True), fit(choice, bound=False)]}

    s = bridge_sensitivity(
        freeze, today, plan(), bs.TODAY, OPTIONS, open_high, best_fits=known
    )
    total = s.forecast_total()["deal_size"]
    assert (
        total.unchanged == (BORROW_MOST,)
        and s.forecast_total()["win_probability"].unchanged == ()
    )
    win = s._item("win_rate", "segment=SMB;source=Paid")
    assert win.removal.unchanged == ()
    assert win.bound_counts == {
        "borrow_least": (0, 4),
        "borrow_most": (2, 4),
    }  # (at the bound, moved), both states
    deal = s._item("average_deal", "segment=SMB;source=Paid")
    assert deal.removal.unchanged == (BORROW_MOST,)


# ---- parallel reruns: the same result as the serial path, whatever the worker count or finishing order ----


def structure(s):
    return dataclasses.asdict(s)


def canonical(s):
    return json.dumps(sensitivity_block(s), indent=1)


def sens(reest, **kw):
    freeze, today = states()
    return bridge_sensitivity(freeze, today, plan(), bs.TODAY, OPTIONS, reest, **kw)


def test_two_workers_return_the_serial_result_structure_and_bytes():
    serial, parallel = sens(Workers()), sens(Workers(), jobs=2)
    assert structure(parallel) == structure(serial)
    assert canonical(parallel) == canonical(serial)


def test_the_result_does_not_depend_on_which_run_finishes_first():
    reverse = Workers(delays={"win_probability": 1.0})  # the first runs finish last
    serial, parallel = sens(Workers()), sens(reverse, jobs=2)
    assert canonical(parallel) == canonical(serial)
    assert structure(parallel) == structure(serial)


def test_one_job_runs_in_process_and_never_creates_a_pool(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a pool was created for jobs=1")

    monkeypatch.setattr(sensitivity, "ProcessPoolExecutor", refuse)
    sens(reestimate(size=MOVES))  # the default is the serial path
    sens(reestimate(size=MOVES), jobs=1)


def test_a_failing_rerun_raises_what_the_serial_path_raises():
    with pytest.raises(ValueError, match="deal_size estimate failed") as serial:
        sens(Workers(fail="deal_size"))
    with pytest.raises(ValueError, match="deal_size estimate failed") as parallel:
        sens(Workers(fail="deal_size"), jobs=2)
    assert type(parallel.value) is type(serial.value)
    assert str(parallel.value) == str(serial.value)


def test_workers_are_limited_to_one_blas_thread_and_the_environment_is_restored(
    monkeypatch,
):
    seen = {}

    class Spy:
        def __init__(self, *a, **k):
            seen.update({k_: os.environ.get(k_) for k_ in sensitivity.BLAS_THREADS})
            raise RuntimeError("stop")

    monkeypatch.setattr(sensitivity, "ProcessPoolExecutor", Spy)
    monkeypatch.setenv("OMP_NUM_THREADS", "7")
    with pytest.raises(RuntimeError, match="stop"):
        sens(reestimate(size=MOVES), jobs=2)
    assert set(seen.values()) == {"1"}
    assert os.environ["OMP_NUM_THREADS"] == "7"
