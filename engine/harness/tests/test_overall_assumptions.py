"""The overall plan assumptions: each metric's plan and evidence for a name (a segment or the Total), on definitions each stated apart.

Win rate is wins over wins plus losses of the runs; average deal is the funnel row's own figures; MQL to opportunity is the MQL-weighted
input conversion at model-lane grain; sales cycle is the median of the lanes' win-time curves mixed at the evidence's expected wins.
Everything but the last two tests runs on hand-made runs and rows, with unequal resolution mass and different mixes inside a member so
that a wrong denominator fails.
"""

import copy
import dataclasses
from collections import namedtuple
from dataclasses import replace
from functools import cache
from types import SimpleNamespace

import pytest

from engine.harness.planning.assumptions import OffersPerMql, Unestimated
from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.plan_assumptions import model_shape
from engine.harness.planning.tieout import tie_out
from engine.harness.scripts import funnel_data
from engine.harness.scripts import overall_assumptions as oa
from engine.harness.scripts import report_common as rc
from engine.harness.scripts import screen_data as sd
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

E_PAID, E_EVT, E_BDR = (f"segment=Enterprise;source={s}" for s in ("Paid", "Events", "BDR Outbound"))  # fmt: skip
S_PAID, S_EVT = (f"segment=SMB;source={s}" for s in ("Paid", "Events"))
YEAR = [f"2025-{m:02d}" for m in range(2, 13)] + ["2026-01"]
CLOSED = YEAR[:6]
Line = namedtuple("Line", "metric lane period value")

# lane -> (wins closed months, losses closed months, wins months ahead, losses months ahead) of the plan-inputs run
# lane -> (wins, losses) of the evidence run over the months ahead
WON = {
    E_PAID: 16.0,
    E_EVT: 20.0,
    E_BDR: 5.0,
    S_PAID: 40.0,
    S_EVT: 20.0,
}  # the funnel's implied won deals: the plan run's wins
OPPS = {
    E_PAID: 100.0,
    E_EVT: 100.0,
    E_BDR: 50.0,
    S_PAID: 100.0,
    S_EVT: 100.0,
}  # opportunities the plan-inputs run creates
# lane -> (win, loss) incidence of the evidence's creation cohort at its supported follow-up: the rate is win / (win + loss), the resolved fraction their sum
INCIDENCE = {
    E_PAID: (0.16, 0.04),
    E_EVT: (0.20, 0.80),
    E_BDR: (0.05, 0.05),
    S_PAID: (0.30, 0.10),
    S_EVT: (0.10, 0.30),
}
MQLS = {E_PAID: 100.0, E_EVT: 300.0, E_BDR: None, S_PAID: 200.0, S_EVT: 200.0}
BOOKINGS = {
    E_PAID: 600_000,
    E_EVT: 800_000,
    E_BDR: 100_000,
    S_PAID: 700_000,
    S_EVT: 500_000,
}


def raw(not_applicable=(E_BDR,), plan_lines=None, out_of_scope=None):
    """The funnel's sources: the plan-inputs run's lane figures, which lanes MQLs do not apply to, and the plan's own lines."""
    seg_src = lambda lane: (lane.split(";")[0].split("=")[1], lane.split("=")[2])
    return {
        "ahead": {lane: {} for lane in WON},
        "implied": {"year": {lane: {"mqls": MQLS[lane], "won_deals": WON[lane], "bookings": BOOKINGS[lane], "opportunities_created": OPPS[lane]} for lane in WON}},
        "out_of_scope": {"plan": out_of_scope or {}},
        "actual": {("mqls", "source", seg_src(lane)): (None, None, True) for lane in not_applicable},
        "plan_lines": plan_lines if plan_lines is not None else [*conversion_lines(), *win_lines()],
        "year": YEAR,
        "to_date": CLOSED,
    }  # fmt: skip


def stated(lane, value, metric="mql_to_opportunity"):
    return [Line(metric, lane, f"{m}-01", value) for m in YEAR]


def conversion_lines():
    """Paid converts at 20% in every segment; Events at 10% in Enterprise and 8% in SMB."""
    return [*stated("source=Paid", 0.20), *stated("segment=Enterprise;source=Events", 0.10), *stated("segment=SMB;source=Events", 0.08)]  # fmt: skip


def mql_rows(evidence=None, drop=(), dup=()):
    """The model lanes of each plan input series (the derivations' grain) with the evidence's conversion at each."""
    plan_lane = {E_PAID: "source=Paid", S_PAID: "source=Paid", E_EVT: "segment=Enterprise;source=Events", S_EVT: "segment=SMB;source=Events"}  # fmt: skip
    evidence = evidence or {E_PAID: 0.30, E_EVT: 0.06, S_PAID: 0.25, S_EVT: 0.10}
    rows = [
        {"lane": lane, "plan_lane": pl, "item_id": f"mql_to_opportunity|{pl}", "evidence": evidence.get(lane), "evidence_note": None}
        for lane, pl in plan_lane.items()
        if lane not in drop
    ]  # fmt: skip
    return rows + [dict(r) for r in rows if r["lane"] in dup]


def win_lines(paid=0.5, events=0.25, bdr=0.4):
    """The plan's win rate by source, one value all year."""
    return [*stated("source=Paid", paid, "win_rate"), *stated("source=Events", events, "win_rate"), *stated("source=BDR Outbound", bdr, "win_rate")]  # fmt: skip


def win_rows(incidence=None, drop=(), dup=()):
    """The model lanes of each plan win-rate series with the evidence's win and loss incidence at each."""
    plan_lane = {E_PAID: "source=Paid", S_PAID: "source=Paid", E_EVT: "source=Events", S_EVT: "source=Events", E_BDR: "source=BDR Outbound"}  # fmt: skip
    incidence = INCIDENCE if incidence is None else incidence
    rows = [
        {"lane": lane, "plan_lane": pl, "item_id": f"win_rate|{pl}", "win": (incidence.get(lane) or (None, None))[0],
         "loss": (incidence.get(lane) or (None, None))[1], "evidence_note": None}
        for lane, pl in plan_lane.items()
        if lane not in drop
    ]  # fmt: skip
    return rows + [dict(r) for r in rows if r["lane"] in dup]


def step(day, end, n=11):
    """A cumulative win incidence by day that is zero before `day` and `end` from it: every win of the lane lands on one day."""
    return tuple(0.0 if d < day else end for d in range(n))


# lane -> (the evidence's win curve, the plan's win curve). The evidence's expected wins are 100 x 0.3 and 100 x 0.1; the plan's ends are the
# other way about (0.1 and 0.9), so weights taken from the plan's own curves would flip its median to the Events lane's.
CURVES = {
    E_PAID: (step(2, 0.3), step(4, 0.1)),
    E_EVT: (step(8, 0.1), step(8, 0.9)),
    E_BDR: (step(5, 0.0), step(5, 0.5)),  # the evidence expects no wins: no weight
    S_PAID: (step(3, 0.4), step(3, 0.4)),
    S_EVT: (step(6, 0.2), step(6, 0.2)),
}


def cycle_rows(curves=None, drop=(), dup=(), no_plan=(), no_evidence=()):
    """The model lanes of each plan win-rate series with the evidence's and the plan's cumulative win incidence by day at each."""
    curves = CURVES if curves is None else curves
    plan_lane = {E_PAID: "source=Paid", S_PAID: "source=Paid", E_EVT: "source=Events", S_EVT: "source=Events", E_BDR: "source=BDR Outbound"}  # fmt: skip
    rows = [
        {"lane": lane, "plan_lane": pl, "item_id": f"win_rate|{pl}",
         "evidence": None if lane in no_evidence else curves[lane][0],
         "plan": None if lane in no_plan else curves[lane][1], "evidence_note": None, "plan_note": None}
        for lane, pl in plan_lane.items()
        if lane not in drop
    ]  # fmt: skip
    return rows + [dict(r) for r in rows if r["lane"] in dup]


def extra(mql=None, win=None, cycle=None):
    return {
        "mql": mql_rows() if mql is None else mql,
        "win": win_rows() if win is None else win,
        "cycle": cycle_rows() if cycle is None else cycle,
    }


def it(metric, plan_lane, removal=100, add_back=300):
    return {"item_id": f"{metric}|{plan_lane}", "metric": metric, "plan_lane": plan_lane, "unit": "ratio",
            "plan_value": 0.2, "evidence_value": 0.1, "removal_cents": removal, "add_back_cents": add_back}  # fmt: skip


def cells(
    avg,
    forecast,
    actual,
    won,
    won_basis,
    bookings,
    book_basis,
    note="plan bookings divided by plan won deals of this row",
):
    return {
        "average_deal": {"plan": avg, "plan_basis": "derived", "plan_note": note, "forecast": forecast, "actual": actual, "forecast_scope": None},
        "won_deals": {"plan": won, "plan_basis": won_basis, "forecast_scope": None},
        "bookings": {"plan": bookings, "plan_basis": book_basis, "forecast_scope": None},
    }  # fmt: skip


ROWS = {  # the funnel's segment-first rows as the funnel builds them: stated plan figures differ from the plan run's implied ones
    "Total": (
        "total",
        cells(35_900, 36_400, 35_000, 100.0, "stated", 3_590_000, "stated"),
    ),
    "Enterprise": (
        "segment",
        cells(37_500, 36_000, 35_000, 40.0, "stated", 1_500_000, "stated"),
    ),
    "SMB": (
        "segment",
        cells(20_000, 21_000, 19_000, 60.0, "implied", 1_200_000, "implied"),
    ),
}


def funnel_doc():
    rows = [{"id": n, "label": n, "level": level, "hierarchy": "segment", "cells": copy.deepcopy(c)} for n, (level, c) in ROWS.items()]  # fmt: skip
    return {
        "rows": rows,
        "lanes": [
            {"lane": lane, "segment": lane.split(";")[0].split("=")[1]} for lane in WON
        ],
    }


def one(entries, metric):
    return next(e for e in entries if e["metric"] == metric)


def build(name="Enterprise", items=(), source=None, ext=None, funnel=None):
    rows = oa._rows({"rows": funnel_doc()["rows"]} if funnel is None else funnel)
    return oa.overall_for(
        name, list(items), source or raw(), ext or extra(), rows.get(name)
    )


# ---- the plan run's lanes and figures ----------------------------------------------------------------


def test_a_plan_volume_sums_the_lanes_in_the_members_dimensions_over_the_year():
    assert (
        funnel_data.plan_volume(raw(), "won_deals", {"segment": "Enterprise"}) == 41.0
    )
    assert funnel_data.plan_volume(raw(), "won_deals", {"source": "Events"}) == 40.0
    assert (
        funnel_data.plan_volume(raw(), "won_deals", {"segment": "Mid-Market"}) is None
    )


def test_the_lanes_of_a_stage_leave_out_lanes_it_does_not_apply_to_and_lanes_the_plan_run_leaves_out():
    ent = {"segment": "Enterprise"}
    assert funnel_data.plan_lanes(raw(), "mqls", ent) == [E_PAID, E_EVT]
    assert funnel_data.plan_lanes(raw(not_applicable=()), "mqls", ent) == [
        E_PAID,
        E_EVT,
        E_BDR,
    ]
    assert funnel_data.plan_lanes(raw(not_applicable=(), out_of_scope={"mqls": {E_BDR}}), "mqls", ent) == [E_PAID, E_EVT]  # fmt: skip
    assert funnel_data.plan_volume(raw(), "mqls", ent) == 400.0
    assert (
        funnel_data.plan_volume(raw(not_applicable=()), "mqls", ent) is None
    )  # a lane in the sum has no MQLs: no partial sum


# ---- win rate -----------------------------------------------------------------------------------------


def test_win_rate_weights_each_lane_by_the_plans_opportunities_expected_to_resolve_so_true_lane_rates_of_80_and_20_pool_to_30():
    # 100 opportunities per lane; the evidence resolves 20% of the first (80% won) and all of the second (20% won)
    two = {E_PAID: (0.16, 0.04), E_EVT: (0.20, 0.80)}
    source = raw(
        plan_lines=[
            *conversion_lines(),
            *stated("source=Paid", 0.8, "win_rate"),
            *stated("source=Events", 0.2, "win_rate"),
        ]
    )
    win = one(
        build("Enterprise", source=source, ext=extra(win=win_rows(two, drop=(E_BDR,))))[
            0
        ],
        "win_rate",
    )
    assert [(x["lane"], x["weight"]) for x in win["lanes"]] == [
        (E_PAID, pytest.approx(20.0)),
        (E_EVT, pytest.approx(100.0)),
    ]
    assert win["evidence_value"] == pytest.approx(36 / 120) == pytest.approx(0.30)
    assert win["plan_value"] == pytest.approx(0.30)  # the plan states the same rates
    # weighted by opportunities alone the same rates read 50%, the figure the resolved fraction corrects
    assert (100 * 0.8 + 100 * 0.2) / 200 == 0.5


def test_win_rate_plan_and_evidence_use_the_same_weights_and_the_labels_say_so():
    win = one(build("Enterprise")[0], "win_rate")
    assert (win["label"], win["unit"]) == ("Win rate", "ratio")
    assert (
        win["basis"]
        == "lane win rates at plan mix, weighted by plan opportunities expected to resolve"
    )
    assert [(x["lane"], x["weight"], x["plan_opportunities"], x["resolved_fraction"]) for x in win["lanes"]] == [
        (E_PAID, pytest.approx(20.0), 100.0, pytest.approx(0.2)),
        (E_EVT, pytest.approx(100.0), 100.0, pytest.approx(1.0)),
        (E_BDR, pytest.approx(5.0), 50.0, pytest.approx(0.1)),
    ]  # fmt: skip
    assert win["plan_value"] == pytest.approx((20 * 0.5 + 100 * 0.25 + 5 * 0.4) / 125)
    assert win["evidence_value"] == pytest.approx(
        (20 * 0.8 + 100 * 0.2 + 5 * 0.5) / 125
    )
    assert win["coverage"] == {"members": 3, "of": 3} and win["evidence_coverage"] == {
        "members": 3,
        "of": 3,
    }
    assert win["plan_value_matched"] == pytest.approx(win["plan_value"])
    assert not {
        "plan_value_ahead",
        "plan_months",
        "evidence_months",
        "plan_wins",
        "evidence_wins",
    } & set(win)


def test_the_total_weighs_every_segments_lanes_and_a_segment_only_its_own():
    total = one(build("Total")[0], "win_rate")
    assert total["plan_value"] == pytest.approx((10 + 25 + 2 + 20 + 10) / 205)
    assert total["evidence_value"] == pytest.approx((16 + 20 + 2.5 + 30 + 10) / 205)
    assert total["coverage"] == {"members": 5, "of": 5}
    smb = one(build("SMB")[0], "win_rate")
    assert smb["evidence_value"] == pytest.approx((40 * 0.75 + 40 * 0.25) / 80)


def test_a_lane_with_no_plan_opportunities_or_no_resolved_fraction_is_not_in_the_population_or_its_coverage():
    source = raw()
    source["implied"]["year"][E_BDR]["opportunities_created"] = 0.0
    win = one(build("Enterprise", source=source)[0], "win_rate")
    assert [x["lane"] for x in win["lanes"]] == [E_PAID, E_EVT] and win["coverage"] == {
        "members": 2,
        "of": 2,
    }
    nothing = {
        **INCIDENCE,
        E_PAID: (0.0, 0.0),
    }  # the evidence resolves nothing there: no weight
    win = one(build("Enterprise", ext=extra(win=win_rows(nothing)))[0], "win_rate")
    assert [x["lane"] for x in win["lanes"]] == [E_EVT, E_BDR] and win["coverage"] == {
        "members": 2,
        "of": 2,
    }
    assert win["plan_value"] == pytest.approx((100 * 0.25 + 5 * 0.4) / 105)


def test_a_lane_without_an_evidence_estimate_cannot_be_weighed_so_the_figures_are_over_the_rest_and_say_n_of_m():
    partial = {**INCIDENCE, E_EVT: None}
    win = one(build("Enterprise", ext=extra(win=win_rows(partial)))[0], "win_rate")
    assert win["coverage"] == {"members": 2, "of": 3} and win["evidence_coverage"] == {
        "members": 2,
        "of": 3,
    }
    assert (
        win["plan_value"]
        == pytest.approx((20 * 0.5 + 5 * 0.4) / 25)
        == pytest.approx(win["plan_value_matched"])
    )
    assert win["evidence_value"] == pytest.approx((20 * 0.8 + 5 * 0.5) / 25)
    none = {lane: None for lane in INCIDENCE}
    entries, omitted = build("Enterprise", ext=extra(win=win_rows(none)))
    assert "win_rate" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "win_rate" and "no evidence" in o["reason"] for o in omitted
    )


def test_a_weighted_lane_with_no_stated_plan_win_rate_or_two_derivations_omits_win_rate_with_the_reason():
    lines = [
        x
        for x in raw()["plan_lines"]
        if not (x.metric == "win_rate" and x.lane == "source=Events")
    ]
    entries, omitted = build("Enterprise", source=raw(plan_lines=lines))
    assert "win_rate" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "win_rate" and "one value" in o["reason"] for o in omitted
    )
    entries, omitted = build("Enterprise", ext=extra(win=win_rows(dup=(E_PAID,))))
    assert "win_rate" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "win_rate" and "more than one" in o["reason"] for o in omitted
    )
    source = raw()
    source["implied"]["year"][E_EVT]["opportunities_created"] = None
    entries, omitted = build("Enterprise", source=source)
    assert any(
        o["metric"] == "win_rate" and "plan opportunities" in o["reason"]
        for o in omitted
    )


def test_win_inputs_read_each_lane_of_each_win_rate_series_and_its_win_and_loss_incidence_at_the_supported_follow_up():
    curve = lambda w, loss: SimpleNamespace(payload=SimpleNamespace(creation=SimpleNamespace(incidence=SimpleNamespace(win=(0.0, w / 2, w), loss=(0.0, loss / 2, loss)))))  # fmt: skip
    items = [
        SimpleNamespace(metric="win_rate", plan_lane="source=Paid", model_lanes=(E_PAID, S_PAID)),
        SimpleNamespace(metric="mql_to_opportunity", plan_lane="source=Paid", model_lanes=(E_PAID,)),
    ]  # fmt: skip
    found = {("win_probability", E_PAID): curve(0.16, 0.04), ("win_probability", S_PAID): SimpleNamespace(payload=Unestimated("not_estimated", "too few deals"))}  # fmt: skip
    got = oa.win_inputs(items, found)
    assert [(r["lane"], r["plan_lane"], r["item_id"], r["win"], r["loss"]) for r in got] == [
        (E_PAID, "source=Paid", "win_rate|source=Paid", 0.16, 0.04),
        (S_PAID, "source=Paid", "win_rate|source=Paid", None, None),
    ]  # fmt: skip
    assert got[1]["evidence_note"] == "too few deals"


# ---- average deal -------------------------------------------------------------------------------------


def test_average_deal_is_the_funnel_rows_own_plan_and_forecast_and_actual_with_the_plans_provenance():
    entries, _ = build("Enterprise")
    deal = one(entries, "average_deal")
    assert (deal["label"], deal["unit"], deal["basis"]) == (
        "Average deal",
        "cents",
        "plan bookings / plan won deals; evidence is the full-year forecast including actuals to date",
    )
    assert (deal["plan_value"], deal["evidence_value"], deal["actual_to_date"]) == (
        37_500,
        36_000,
        35_000,
    )
    assert (
        deal["plan_basis"] == "derived"
        and deal["plan_note"] == "plan bookings divided by plan won deals of this row"
    )
    assert deal["coverage"] == {"members": 3, "of": 3}


def test_average_deal_coverage_names_the_lanes_the_forecast_does_not_cover():
    funnel = funnel_doc()
    funnel["rows"][1]["cells"]["won_deals"]["forecast_scope"] = {
        "excluded": ["Enterprise / BDR Outbound"]
    }
    deal = one(build("Enterprise", funnel=funnel)[0], "average_deal")
    assert deal["coverage"] == {"members": 2, "of": 3}


def test_average_deal_is_omitted_where_the_funnel_row_states_no_plan_or_there_is_no_row():
    funnel = funnel_doc()
    funnel["rows"][1]["cells"]["average_deal"].update(
        plan=None, plan_basis="absent", plan_note="the plan states no average deal"
    )
    entries, omitted = build("Enterprise", funnel=funnel)
    assert "average_deal" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "average_deal"
        and "the plan states no average deal" in o["reason"]
        for o in omitted
    )
    entries, omitted = oa.overall_for("Mid-Market", [], raw(), extra(), None)
    assert any(
        o["metric"] == "average_deal" and "funnel" in o["reason"] for o in omitted
    )


def test_the_stated_plan_and_the_plan_inputs_run_are_reported_side_by_side_not_reconciled():
    assert oa.reconciliation("Enterprise", raw(), oa._rows(funnel_doc())["Enterprise"]) == {
        "stated_won_deals": 40.0, "implied_won_deals": 41.0,
        "stated_bookings_cents": 1_500_000, "implied_bookings_cents": 1_500_000,
    }  # fmt: skip
    smb = oa.reconciliation("SMB", raw(), oa._rows(funnel_doc())["SMB"])
    assert (
        smb["stated_won_deals"] is None and smb["implied_won_deals"] == 60.0
    )  # the funnel's plan here is the implied one
    assert (
        smb["stated_bookings_cents"] is None
        and smb["implied_bookings_cents"] == 1_200_000
    )
    none = oa.reconciliation("Total", raw(), None)
    assert none == {"stated_won_deals": None, "implied_won_deals": 101.0, "stated_bookings_cents": None, "implied_bookings_cents": 2_700_000}  # fmt: skip


# ---- MQL to opportunity -------------------------------------------------------------------------------


def test_mql_to_opportunity_is_the_input_conversion_weighted_by_plan_mqls_at_model_lane_grain():
    mql = one(build("Enterprise")[0], "mql_to_opportunity")
    assert (mql["label"], mql["unit"], mql["basis"]) == (
        "MQL to opportunity",
        "ratio",
        "opportunities per MQL at plan MQL mix",
    )
    # the evidence is a same-month flow estimate over its own window, not linked cohorts: the item's own flag and wording
    assert (
        mql["comparable"] is False
        and mql["comparable_reason"] == sd.MQL_BASIS["not_comparable"]
    )
    # 100 MQLs at 20% and 300 at 10%: 50 of 400. The mean of the two inputs, 15%, is the wrong denominator
    assert mql["plan_value"] == pytest.approx(50 / 400)
    # the same MQLs at the evidence's 30% and 6%
    assert mql["evidence_value"] == pytest.approx((100 * 0.30 + 300 * 0.06) / 400)
    assert mql["coverage"] == {"members": 2, "of": 2}
    # the evidence is a same-month flow estimate over its own window, not linked cohorts: the item's own flag and wording
    assert (
        mql["comparable"] is False
        and mql["comparable_reason"] == sd.MQL_BASIS["not_comparable"]
    )
    assert [(x["lane"], x["plan_mqls"], x["plan_conversion"], x["evidence_conversion"]) for x in mql["lanes"]] == [
        (E_PAID, 100.0, 0.20, 0.30), (E_EVT, 300.0, 0.10, 0.06)
    ]  # fmt: skip


def test_one_input_series_spanning_segments_weighs_each_segments_lane_by_its_own_mqls_in_the_total():
    total = one(build("Total")[0], "mql_to_opportunity")
    assert total["plan_value"] == pytest.approx(
        (100 * 0.2 + 300 * 0.1 + 200 * 0.2 + 200 * 0.08) / 800
    )
    assert total["evidence_value"] == pytest.approx(
        (100 * 0.30 + 300 * 0.06 + 200 * 0.25 + 200 * 0.10) / 800
    )
    assert total["coverage"] == {"members": 4, "of": 4}
    smb = one(build("SMB")[0], "mql_to_opportunity")
    assert smb["plan_value"] == pytest.approx((200 * 0.2 + 200 * 0.08) / 400)


def test_a_lane_without_a_derivation_is_stated_as_n_of_m_and_the_rest_are_weighed_at_their_own_mqls():
    ext = extra(mql_rows(drop=(E_EVT,)))
    mql = one(build("Enterprise", ext=ext)[0], "mql_to_opportunity")
    assert mql["coverage"] == {"members": 1, "of": 2}
    assert mql["plan_value"] == pytest.approx(0.20) and mql[
        "evidence_value"
    ] == pytest.approx(0.30)


def test_a_lane_that_two_input_series_both_derive_omits_the_metric_overlap_is_not_summed_twice():
    entries, omitted = build("Enterprise", ext=extra(mql_rows(dup=(E_PAID,))))
    assert "mql_to_opportunity" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "mql_to_opportunity"
        and "more than one" in o["reason"]
        and "Paid" in o["reason"]
        for o in omitted
    )


def test_a_lane_whose_plan_mqls_are_missing_or_whose_conversion_is_not_stated_all_year_omits_the_metric():
    source = raw()
    source["implied"]["year"][E_EVT]["mqls"] = None
    entries, omitted = build("Enterprise", source=source)
    assert "mql_to_opportunity" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "mql_to_opportunity" and "plan MQLs" in o["reason"]
        for o in omitted
    )
    lines = [
        x
        for x in conversion_lines()
        if not (
            x.lane.endswith("Events")
            and "Enterprise" in x.lane
            and x.period == "2025-07-01"
        )
    ]
    entries, omitted = build("Enterprise", source=raw(plan_lines=lines))
    assert "mql_to_opportunity" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "mql_to_opportunity" and "one value" in o["reason"]
        for o in omitted
    )


def test_the_evidence_is_published_over_the_lanes_that_have_it_with_the_plan_over_the_same_lanes_and_its_coverage():
    ext = extra(
        mql_rows(evidence={E_PAID: 0.30, E_EVT: None, S_PAID: 0.25, S_EVT: 0.10})
    )
    mql = one(build("Enterprise", ext=ext)[0], "mql_to_opportunity")
    assert mql["plan_value"] == pytest.approx(
        50 / 400
    )  # the plan stays over every weighted lane
    assert mql["evidence_value"] == pytest.approx(0.30) and mql[
        "plan_value_matched"
    ] == pytest.approx(0.20)
    assert mql["evidence_coverage"] == {"members": 1, "of": 2} and mql["coverage"] == {
        "members": 2,
        "of": 2,
    }
    total = one(
        build("Total", ext=ext)[0], "mql_to_opportunity"
    )  # weights renormalized over the three lanes with evidence
    assert total["evidence_value"] == pytest.approx(
        (100 * 0.30 + 200 * 0.25 + 200 * 0.10) / 500
    )
    assert total["plan_value_matched"] == pytest.approx(
        (100 * 0.2 + 200 * 0.2 + 200 * 0.08) / 500
    )
    assert total["evidence_coverage"] == {"members": 3, "of": 4}


def test_the_matched_plan_equals_the_plan_and_the_evidence_coverage_is_full_when_every_lane_has_evidence():
    mql = one(build("Enterprise")[0], "mql_to_opportunity")
    assert mql["plan_value_matched"] == pytest.approx(mql["plan_value"])
    assert mql["evidence_coverage"] == {"members": 2, "of": 2}


def test_the_evidence_is_null_only_when_no_weighted_lane_has_any():
    ext = extra(
        mql_rows(evidence={E_PAID: None, E_EVT: None, S_PAID: 0.25, S_EVT: 0.10})
    )
    mql = one(build("Enterprise", ext=ext)[0], "mql_to_opportunity")
    assert mql["evidence_value"] is None and mql["plan_value_matched"] is None
    assert mql["evidence_coverage"] == {"members": 0, "of": 2} and mql[
        "plan_value"
    ] == pytest.approx(50 / 400)


def test_a_lane_with_zero_plan_mqls_is_not_in_the_population_for_plan_evidence_or_coverage():
    source = raw()
    source["implied"]["year"][E_PAID]["mqls"] = 0.0
    ext = extra(
        mql_rows(evidence={E_PAID: None, E_EVT: 0.06, S_PAID: 0.25, S_EVT: 0.10})
    )  # no estimate there, and none needed
    mql = one(build("Enterprise", source=source, ext=ext)[0], "mql_to_opportunity")
    assert mql["plan_value"] == pytest.approx(0.10) and mql[
        "evidence_value"
    ] == pytest.approx(0.06)
    assert mql["coverage"] == {"members": 1, "of": 1} and mql["evidence_coverage"] == {
        "members": 1,
        "of": 1,
    }
    assert [x["lane"] for x in mql["lanes"]] == [E_EVT]
    for lane in (E_PAID, E_EVT):
        source["implied"]["year"][lane]["mqls"] = 0.0
    entries, omitted = build("Enterprise", source=source, ext=ext)
    assert "mql_to_opportunity" not in [e["metric"] for e in entries]
    assert any(
        o["metric"] == "mql_to_opportunity" and "no plan MQLs" in o["reason"]
        for o in omitted
    )


def test_mql_inputs_read_each_model_lane_of_each_input_series_and_its_evidence_per_offer_ratio():
    items = [
        SimpleNamespace(metric="mql_to_opportunity", plan_lane="source=Paid", model_lanes=(E_PAID, S_PAID)),
        SimpleNamespace(metric="win_rate", plan_lane="source=Paid", model_lanes=(E_PAID,)),
        SimpleNamespace(metric="mql_to_opportunity", plan_lane="segment=Enterprise;source=Events", model_lanes=(E_EVT,)),
    ]  # fmt: skip
    found = {
        ("offers_per_mql", E_PAID): SimpleNamespace(payload=OffersPerMql(0.6)),
        ("offers_per_mql", S_PAID): SimpleNamespace(
            payload=Unestimated("not_estimated", "too few MQLs")
        ),
        ("offers_per_mql", E_EVT): SimpleNamespace(payload=OffersPerMql(0.3)),
    }
    got = oa.mql_inputs(items, found, {E_PAID: 2.0, S_PAID: 1.0, E_EVT: None})
    assert [(r["lane"], r["plan_lane"], r["item_id"], r["evidence"]) for r in got] == [
        (E_PAID, "source=Paid", "mql_to_opportunity|source=Paid", 0.3),
        (S_PAID, "source=Paid", "mql_to_opportunity|source=Paid", None),
        (E_EVT, "segment=Enterprise;source=Events", "mql_to_opportunity|segment=Enterprise;source=Events", None),
    ]  # fmt: skip
    assert all(r["evidence_note"] for r in got if r["evidence"] is None)


# ---- sales cycle and impacts ---------------------------------------------------------------------------


def cycle(name="Enterprise", **kw):
    entries, omitted = build(name, ext=extra(cycle=cycle_rows(**kw)))
    return next((e for e in entries if e["metric"] == "sales_cycle_median"), None), [o for o in omitted if o["metric"] == "sales_cycle_median"]  # fmt: skip


def test_sales_cycle_is_the_median_of_the_mixture_of_lane_win_time_curves_not_a_mean_of_lane_medians():
    e, omitted = cycle()
    assert omitted == []
    # evidence weights 30 and 10: three quarters of the expected wins land on day 2, so the mixture's median is day 2, not the 3.5 of the weighted mean of lane medians (2 and 8)
    assert e["evidence_value"] == 2.0
    assert e["plan_value"] == 4.0 and e["plan_value_matched"] == 4.0
    assert (e["metric"], e["unit"], e["label"]) == (
        "sales_cycle_median",
        "days",
        "Sales cycle",
    )
    assert (
        e["basis"]
        == "median of the lanes' win-time curves at plan mix, weighted by expected wins"
    )
    assert [
        (x["lane"], x["evidence_median"], x["plan_median"]) for x in e["lanes"]
    ] == [(E_PAID, 2, 4), (E_EVT, 8, 8)]


def test_sales_cycle_weighs_both_sides_by_plan_opportunities_times_the_evidences_win_incidence_so_the_difference_is_timing_only():
    e, _ = cycle()
    assert [x["weight"] for x in e["lanes"]] == [
        pytest.approx(100 * 0.3),
        pytest.approx(100 * 0.1),
    ]
    assert [x["plan_opportunities"] for x in e["lanes"]] == [100.0, 100.0]
    assert [x["evidence_win_incidence"] for x in e["lanes"]] == [0.3, 0.1]
    # the plan's own ends (0.1, 0.9) would put 90% of its wins on day 8; the shared weights keep its median at day 4
    assert e["plan_value"] == 4.0


def test_a_lane_the_evidence_expects_no_wins_in_is_not_in_the_population_or_its_coverage():
    e, _ = cycle()
    assert E_BDR not in [x["lane"] for x in e["lanes"]]
    assert (
        e["coverage"] == {"members": 2, "of": 2}
        and e["evidence_coverage"] == e["coverage"]
    )


def test_a_lane_without_a_curve_on_either_side_is_left_out_of_both_and_coverage_says_n_of_m():
    for kw in ({"no_plan": (E_EVT,)}, {"no_evidence": (E_EVT,)}):
        e, omitted = cycle(**kw)
        assert omitted == []
        assert [x["lane"] for x in e["lanes"]] == [E_PAID]
        assert (e["plan_value"], e["evidence_value"]) == (4.0, 2.0)
        assert (
            e["coverage"] == {"members": 1, "of": 2}
            and e["evidence_coverage"] == e["coverage"]
        )
        assert e["evidence_note"]


def test_sales_cycle_is_omitted_when_no_lane_has_both_curves_or_a_lane_is_derived_twice():
    e, omitted = cycle(no_plan=(E_PAID, E_EVT, E_BDR))
    assert e is None and "curve" in omitted[0]["reason"]
    e, omitted = cycle(dup=(E_PAID,))
    assert e is None and "more than one" in omitted[0]["reason"]
    e, omitted = cycle(drop=(E_PAID, E_EVT, E_BDR))
    assert e is None and omitted


def test_curves_of_different_follow_up_are_taken_over_their_common_range_and_the_entry_says_so():
    short = {
        **CURVES,
        E_EVT: (step(3, 0.3, n=6), step(3, 0.3)),
    }  # Events: evidence follows 5 days, the plan's curve 10
    long_ = {
        **short,
        E_PAID: (step(8, 0.1), step(8, 0.1)),
    }  # Paid's wins land on day 8, beyond the common range
    e, omitted = cycle(
        curves=long_
    )  # weights 10 and 30: day 3 holds 0.75 of the mixture
    assert omitted == [] and e["follow_up_days"] == 5
    assert (e["evidence_value"], e["plan_value"]) == (3.0, 3.0)
    heavy = {
        **long_,
        E_PAID: (step(8, 0.3), step(8, 0.3)),
        E_EVT: (step(3, 0.1, n=6), step(3, 0.1)),
    }  # 30 against 10: only 0.25 by day 5
    e, omitted = cycle(curves=heavy)
    assert e is None and "5" in omitted[0]["reason"] and "0.5" in omitted[0]["reason"]


def test_a_side_whose_mixture_does_not_reach_a_half_inside_the_common_range_omits_the_metric_naming_the_side():
    short_plan = {
        **CURVES,
        E_EVT: (CURVES[E_EVT][0], step(2, 0.9, n=4)),
        E_PAID: (CURVES[E_PAID][0], step(8, 0.1)),
    }  # the plan's Events curve follows 3 days
    e, omitted = cycle(
        curves=short_plan
    )  # by day 3 only the Events quarter of the plan's wins has landed
    assert e is None and "plan" in omitted[0]["reason"] and "3" in omitted[0]["reason"]


def test_sales_cycle_is_comparable_and_carries_its_method_note():
    e, _ = cycle()
    assert (
        e["comparable"] is True
        and e["comparable_reason"] is None
        and e["method_note"] == oa.CYCLE_METHOD
    )


def test_the_total_mixes_every_segments_lanes_and_a_segment_only_its_own():
    total, _ = cycle("Total")
    assert {x["lane"] for x in total["lanes"]} == {E_PAID, E_EVT, S_PAID, S_EVT}
    assert total["coverage"] == {"members": 4, "of": 4}
    # weights 30, 10, 40, 20 on the evidence: days 2 and 3 hold 70 of 100; the half is reached on day 3
    assert total["evidence_value"] == 3.0
    smb, _ = cycle("SMB")
    assert {x["lane"] for x in smb["lanes"]} == {S_PAID, S_EVT}


def test_cycle_inputs_read_each_lane_of_each_win_rate_series_with_the_evidences_and_the_plans_win_curve():
    inc = lambda w: SimpleNamespace(win=w, loss=(0.0,) * len(w))
    curve = lambda w: SimpleNamespace(
        payload=SimpleNamespace(creation=SimpleNamespace(incidence=inc(w)))
    )
    items = [
        SimpleNamespace(metric="win_rate", plan_lane="source=Paid", model_lanes=(E_PAID, S_PAID)),
        SimpleNamespace(metric="sales_cycle_median", plan_lane="source=Paid", model_lanes=(E_PAID,)),
    ]  # fmt: skip
    found = {("win_probability", E_PAID): curve((0.0, 0.1, 0.2)), ("win_probability", S_PAID): SimpleNamespace(payload=Unestimated("not_estimated", "too few deals"))}  # fmt: skip
    plan = {E_PAID: inc((0.0, 0.0, 0.5))}
    got = oa.cycle_inputs(items, found, plan)
    assert [(r["lane"], r["plan_lane"], r["item_id"], r["evidence"], r["plan"]) for r in got] == [
        (E_PAID, "source=Paid", "win_rate|source=Paid", (0.0, 0.1, 0.2), (0.0, 0.0, 0.5)),
        (S_PAID, "source=Paid", "win_rate|source=Paid", None, None),
    ]  # fmt: skip
    assert got[1]["evidence_note"] == "too few deals" and got[1]["plan_note"]
    assert oa.cycle_inputs(items, found, None)[0]["plan"] is None
    assert oa.sources(items, found, {}, plan)["cycle"] == got


def test_the_tie_out_keeps_the_plan_sets_creation_win_curves_by_lane_and_nothing_else():
    from engine.harness.planning import tieout

    inc = object()
    cell = lambda x: SimpleNamespace(creation=SimpleNamespace(incidence=x))
    plan_set = SimpleNamespace(assumptions=(
        SimpleNamespace(kind="win_probability", lane="a", payload=cell(inc)),
        SimpleNamespace(kind="win_probability", lane="b", payload=SimpleNamespace(reason="no")),
        SimpleNamespace(kind="win_probability", lane="c", payload=cell(None)),
        SimpleNamespace(kind="deal_size", lane="a", payload=cell(inc)),
    ))  # fmt: skip
    assert tieout.creation_win_curves(plan_set) == {"a": inc}
    default = next(
        f for f in dataclasses.fields(tieout.TieOut) if f.name == "plan_win_curves"
    )
    assert default.default_factory() == {} and tieout.TieOut.__dataclass_params__.frozen


def test_impacts_are_two_separate_sums_of_isolated_what_ifs_over_the_metrics_dollar_items_never_a_range():
    items = [it("win_rate", "source.group=Marketing", 5, 7), it("win_rate", "source.group=Sales", 6, 8), it("average_deal", "source.group=Sales", 1, 2)]  # fmt: skip
    win = one(build("Enterprise", items=items)[0], "win_rate")
    assert (win["removal_sum_cents"], win["add_back_sum_cents"]) == (11, 15)
    assert win["items"] == [
        "win_rate|source.group=Marketing",
        "win_rate|source.group=Sales",
    ]
    assert win["impact_basis"] == "sum of isolated lane what-ifs, not additive"
    assert not {"removal_cents", "add_back_cents", "range"} & set(win)
    assert (
        one(build("Enterprise", items=items)[0], "average_deal")["removal_sum_cents"]
        == 1
    )


def test_a_sum_is_null_when_an_item_has_no_figure_for_that_measure_and_a_metric_without_items_has_empty_sums():
    items = [
        it("win_rate", "a", 5, 7),
        it("win_rate", "b", sd.unavailable("no run"), 8),
    ]
    win = one(build("Enterprise", items=items)[0], "win_rate")
    assert win["removal_sum_cents"] is None and win["add_back_sum_cents"] == 15
    none = one(build("Enterprise")[0], "win_rate")
    assert (
        none["items"] == []
        and none["removal_sum_cents"] is None
        and none["add_back_sum_cents"] is None
    )


# ---- the document and its checks ------------------------------------------------------------------------


def built_doc(items=None):
    """A document whose bridge names hold the module's own roll-ups, and whose funnel rows are the hand-made ones."""
    funnel = funnel_doc()
    bridge = {}
    base = items or [it("win_rate", "a", 5, 7), it("win_rate", "b", 6, 8), it("average_deal", "a", 1, 2), it("mql_to_opportunity", "source=Paid", 3, 4)]  # fmt: skip
    for name in ROWS:
        bridge[name] = {"assumptions": {"items": copy.deepcopy(base)}}
    oa.attach(bridge, raw(), extra(), funnel)
    return {"bridge": bridge, "funnel": funnel}


def failing(checks):
    return sorted(c["name"] for c in checks if c["status"] == "failed")


def of(doc, name="Enterprise", metric="win_rate"):
    return one(doc["bridge"][name]["assumptions"]["overall"], metric)


def test_attach_puts_the_roll_ups_the_omissions_and_the_reconciliation_in_every_name():
    doc = built_doc()
    for name, block in doc["bridge"].items():
        a = block["assumptions"]
        assert [e["metric"] for e in a["overall"]] == [
            "win_rate",
            "sales_cycle_median",
            "average_deal",
            "mql_to_opportunity",
        ], name
        assert a["overall_omitted"] == [], name
        assert set(a["plan_reconciliation"]) == {"stated_won_deals", "implied_won_deals", "stated_bookings_cents", "implied_bookings_cents"}  # fmt: skip
    assert (
        doc["bridge"]["Enterprise"]["assumptions"]["plan_reconciliation"][
            "implied_won_deals"
        ]
        == 41.0
    )


def test_attach_without_the_funnels_sources_says_so_and_builds_nothing():
    bridge = {n: {"assumptions": {"items": []}} for n in ("Enterprise", "Total")}
    oa.attach(bridge, None, None, {"status": "unavailable", "reason": "x"})
    for b in bridge.values():
        assert b["assumptions"]["overall"] == []
        assert b["assumptions"]["overall_omitted"] == [
            {"metric": None, "reason": oa.NO_VOLUMES}
        ]
        assert set(b["assumptions"]["plan_reconciliation"].values()) == {None}


def test_attach_without_the_runs_outcomes_keeps_the_average_deal_and_omits_the_rest_naming_why():
    bridge = {"Enterprise": {"assumptions": {"items": []}}}
    oa.attach(bridge, raw(), None, funnel_doc())
    a = bridge["Enterprise"]["assumptions"]
    assert [e["metric"] for e in a["overall"]] == ["average_deal"]
    assert {o["metric"] for o in a["overall_omitted"]} == {
        "win_rate",
        "mql_to_opportunity",
        "sales_cycle_median",
    }


def test_the_average_deal_that_differs_from_the_funnel_row_in_any_cell_fails():
    for field in ("plan", "forecast", "actual"):
        d = built_doc()
        d["funnel"]["rows"][1]["cells"]["average_deal"][field] += 1
        assert failing(oa.overall_checks(d)) == [
            "overall_average_deal_equals_funnel_row:Enterprise"
        ], field


def test_an_mql_rate_that_is_not_the_weights_applied_to_the_lanes_fails_arithmetic():
    d = built_doc()
    of(d, metric="mql_to_opportunity")["lanes"][0]["plan_mqls"] *= 2
    assert "overall_arithmetic:Enterprise:mql_to_opportunity" in failing(
        oa.overall_checks(d)
    )


def test_coverage_larger_than_the_lanes_or_not_the_lanes_listed_fails():
    d = built_doc()
    of(d)["coverage"] = {"members": 4, "of": 3}
    assert failing(oa.overall_checks(d)) == ["overall_coverage:Enterprise:win_rate"]
    d = built_doc()
    of(d)["coverage"] = {"members": 2, "of": 3}
    assert failing(oa.overall_checks(d)) == ["overall_coverage:Enterprise:win_rate"]
    d = built_doc()
    mql = of(d, metric="mql_to_opportunity")
    mql["lanes"].append(dict(mql["lanes"][0]))
    mql["coverage"] = {"members": 3, "of": 3}
    assert "overall_coverage:Enterprise:mql_to_opportunity" in failing(
        oa.overall_checks(d)
    )  # a lane twice


def test_listed_items_must_be_the_names_dollar_items_of_the_metric_and_the_sums_their_values():
    d = built_doc()
    d["bridge"]["Enterprise"]["assumptions"]["items"].pop(0)
    assert "overall_items_exist:Enterprise:win_rate" in failing(oa.overall_checks(d))
    d = built_doc()
    of(d)["add_back_sum_cents"] += 1
    assert failing(oa.overall_checks(d)) == [
        "overall_impacts_equal_item_sums:Enterprise:win_rate"
    ]


def test_a_document_without_overall_blocks_has_no_overall_checks():
    d = built_doc()
    for b in d["bridge"].values():
        b["assumptions"].pop("overall")
    assert oa.overall_checks(d) == []


def test_the_schema_is_twelve():
    assert sd.SCHEMA_VERSION == 12


def test_the_assembled_document_carries_the_block_and_its_reason_when_it_has_no_funnel_sources():
    from engine.harness.tests.test_screen_data import small_doc

    doc = small_doc()
    for name, b in doc["bridge"].items():
        assert b["assumptions"]["overall"] == [], name
        assert b["assumptions"]["overall_omitted"][0]["reason"] == oa.NO_VOLUMES
    assert not [c for c in doc["checks"] if c["name"].startswith("overall_")]


# ---- the generated company (seed 1, demand_limited) -------------------------------------------------

VARIANT, SEED = "demand_limited", 1


@cache
def seed_one():
    """The document's own runs and bridge, built as `screen_data.build` builds them, without the document."""
    root = generated_dir(CompanyParams.for_variant(VARIANT), SEED)
    freeze, mid, plan = (
        rc.build_state(root, rc.PLAN_DATE),
        rc.build_state(root, rc.MID_YEAR),
        rc.read_plan(root),
    )
    b = gap_bridge(freeze, mid, plan, rc.MID_YEAR, ForecastOptions())
    fc = sd._second_d_run(b, mid)
    tie = tie_out(freeze.snapshot, freeze.deals, freeze.roster, plan, freeze.evidence, plan.frozen_on, replace(ForecastOptions(), known_at=freeze.known_at))  # fmt: skip
    months = sd._fiscal_months(b)
    closed = [m for m in months if sd.month_closed_by(m, rc.MID_YEAR)]
    shape = model_shape(
        mid.snapshot, mid.roster, rc.MID_YEAR, f"{rc.MID_YEAR}T23:59:59Z"
    )
    found = mid.evidence.resolve().assumptions
    roles = {lane: sd._lane_role(sd._estimate_options(), lane) for lane in fc.lanes}
    source = {
        "ahead": {lane: {} for lane in fc.lanes}, "actual": {}, "plan_lines": plan.lines, "year": months, "to_date": closed,
        "implied": {"year": funnel_data.lane_figures(tie.forecast, months)},
        "out_of_scope": {"plan": funnel_data.out_of_scope(tie.forecast, roles)},
    }  # fmt: skip
    return (
        b,
        tie,
        fc,
        oa.sources(b.items, found, shape.offer_ratio, tie.plan_win_curves),
        source,
        funnel_data.sources(
            root,
            rc.MID_YEAR,
            months,
            closed,
            plan.lines,
            fc,
            tie.forecast,
            mid.snapshot,
            roles,
            None,
        ),  # the funnel's own sources, as `build` reads them
    )


def test_seed_one_win_rate_lanes_come_from_the_bridge_items_and_weigh_plan_opportunities_by_the_evidences_resolved_fraction():
    b, tie, _, extra_, source, _ = seed_one()
    derived = {
        lane for i in b.items if i.metric == "win_rate" for lane in i.model_lanes
    }
    assert {r["lane"] for r in extra_["win"]} == derived
    entries, _ = oa.overall_for("Total", [], source, extra_, None)
    win = one(entries, "win_rate")
    assert 0 < win["plan_value"] < 1 and 0 < win["evidence_value"] < 1 and win["plan_value_matched"] == pytest.approx(win["plan_value"])  # fmt: skip
    rows = {r["lane"]: r for r in extra_["win"]}
    for x in win[
        "lanes"
    ]:  # the weight is the plan run's opportunities for the lane times the evidence's resolved fraction
        opps = float(tie.forecast.admissions[tie.forecast.lanes.index(x["lane"])][[tie.forecast.months.index(m) for m in source["year"]]].sum())  # fmt: skip
        assert x["weight"] == pytest.approx(
            opps * (rows[x["lane"]]["win"] + rows[x["lane"]]["loss"])
        )
        assert x["evidence_rate"] == pytest.approx(rows[x["lane"]]["win"] / (rows[x["lane"]]["win"] + rows[x["lane"]]["loss"]))  # fmt: skip


def test_seed_one_mql_lanes_come_from_the_bridge_items_and_weigh_the_plan_runs_own_mqls():
    b, tie, _, extra_, source, funnel_raw = seed_one()
    derived = {
        lane
        for i in b.items
        if i.metric == "mql_to_opportunity"
        for lane in i.model_lanes
    }
    assert {r["lane"] for r in extra_["mql"]} == derived
    entries, _ = oa.overall_for("Total", [], source, extra_, None)
    mql = one(entries, "mql_to_opportunity")
    weighted = {
        lane for lane in derived if source["implied"]["year"][lane]["mqls"] > 0
    }  # a lane with no plan MQLs is not in the population
    assert 0 < len(weighted) < len(derived)
    assert mql["coverage"]["members"] == len(weighted) and mql["coverage"]["of"] == len(
        weighted
    )
    assert (
        mql["evidence_value"] is not None
        and mql["evidence_coverage"] == mql["coverage"]
    )  # the lanes with no MQLs were the ones with no estimate
    assert 0 < mql["plan_value"] < 1
    assert sum(x["plan_mqls"] for x in mql["lanes"]) == pytest.approx(
        sum(tie.forecast.mqls[tie.forecast.lanes.index(x["lane"])][[tie.forecast.months.index(m) for m in source["year"]]].sum() for x in mql["lanes"])
    )  # fmt: skip
    # the glue of `screen_data.build`: the same functions produce `explore["overall"]`, which `attach` and the checks read on a document-shaped dict
    funnel = sd.funnel_blocks(funnel_raw, b, {})
    bridge = {"Total": {"assumptions": sd._assumptions(b, None)}} | {sd._name(x.lane): {"assumptions": sd._assumptions(b, x.lane)} for x in b.by_lane}  # fmt: skip
    oa.attach(bridge, funnel_raw, seed_one()[3], funnel)
    assert len(bridge) == 4
    for name, block in bridge.items():
        a = block["assumptions"]
        assert [e["metric"] for e in a["overall"]] == [
            "win_rate",
            "sales_cycle_median",
            "average_deal",
            "mql_to_opportunity",
        ], name
        assert a["overall_omitted"] == [], name
    for name, block in bridge.items():
        cycle_ = one(block["assumptions"]["overall"], "sales_cycle_median")
        lane_medians = [x["evidence_median"] for x in cycle_["lanes"]]
        assert 0 < cycle_["evidence_value"] and 0 < cycle_["plan_value"] and cycle_["follow_up_days"] > 0, name  # fmt: skip
        assert min(lane_medians) <= cycle_["evidence_value"] <= max(lane_medians), name
    assert {r["lane"]: r["plan"] for r in extra_["cycle"] if r["plan"]} == {k: tuple(v.win) for k, v in tie.plan_win_curves.items() if k in {r["lane"] for r in extra_["cycle"]}}  # the plan's own curves, kept by the tie-out  # fmt: skip
    checks = oa.overall_checks({"bridge": bridge, "funnel": funnel})
    assert checks and all(c["status"] == "ok" or (c["status"] == "skipped" and c["reason"]) for c in checks), [c for c in checks if c["status"] == "failed"]  # fmt: skip


# ---- the checks on the new definitions ------------------------------------------------------------------


def test_a_consistent_document_passes_every_check_and_every_check_is_document_consistency():
    checks = oa.overall_checks(built_doc())
    assert failing(checks) == [] and checks
    assert {c["kind"] for c in checks} == {"document_consistency"}
    assert not [c for c in checks if c["status"] == "skipped"]
    assert not [
        c for c in checks if "implied" in c["name"]
    ]  # the stated against implied figures are reported, not compared
    assert {c["name"].rsplit(":", 1)[1] for c in checks if c["name"].startswith("overall_average_deal_equals_funnel_row:")} == {"Enterprise", "SMB", "Total"}  # fmt: skip


def test_a_win_rate_that_is_not_the_lane_rates_at_the_listed_weights_fails_arithmetic():
    for field in ("plan_value", "evidence_value"):
        d = built_doc()
        of(d)[field] += 0.01
        assert "overall_arithmetic:Enterprise:win_rate" in failing(
            oa.overall_checks(d)
        ), field
    d = built_doc()
    of(d)["lanes"][0]["weight"] *= (
        2  # a weight that is not opportunities times the resolved fraction
    )
    assert "overall_arithmetic:Enterprise:win_rate" in failing(oa.overall_checks(d))


def test_the_totals_weights_are_the_sum_of_the_segments():
    d = built_doc()
    of(d, "Total")["lanes"][0]["weight"] += 1
    assert "overall_total_is_sum_of_segments:win_rate:weight" in failing(
        oa.overall_checks(d)
    )
    d = built_doc()
    of(d, "Total", "mql_to_opportunity")["lanes"][0]["plan_mqls"] += 1
    assert "overall_total_is_sum_of_segments:mql_to_opportunity:plan_mqls" in failing(
        oa.overall_checks(d)
    )


# ---- the checks on sales cycle ---------------------------------------------------------------------------


def test_a_sales_cycle_that_is_not_the_mixture_of_the_listed_curves_at_the_listed_weights_fails_arithmetic():
    for field in ("plan_value", "evidence_value"):
        d = built_doc()
        of(d, metric="sales_cycle_median")[field] += 1
        assert "overall_arithmetic:Enterprise:sales_cycle_median" in failing(
            oa.overall_checks(d)
        ), field
    d = built_doc()
    of(d, metric="sales_cycle_median")["lanes"][0]["weight"] *= (
        4  # the first lane's wins now carry the half before the claimed day
    )
    assert "overall_arithmetic:Enterprise:sales_cycle_median" in failing(
        oa.overall_checks(d)
    )
    d = built_doc()
    of(d, metric="sales_cycle_median")["lanes"][0]["evidence_win_incidence"] = (
        0.2  # not the weight's factor
    )
    assert "overall_arithmetic:Enterprise:sales_cycle_median" in failing(
        oa.overall_checks(d)
    )
    d = built_doc()
    of(d, metric="sales_cycle_median")["evidence_coverage"] = {"members": 1, "of": 2}
    assert "overall_arithmetic:Enterprise:sales_cycle_median" in failing(
        oa.overall_checks(d)
    )


def test_a_sales_cycle_outside_the_range_of_its_lanes_own_medians_fails():
    d = built_doc()
    e = of(d, metric="sales_cycle_median")
    assert [x["evidence_median"] for x in e["lanes"]] == [2, 8]
    for lane in e["lanes"]:
        lane["evidence_median"], lane["plan_median"] = (
            3,
            5,
        )  # every lane's median is past the mixture's (2 and 4)
    assert failing(oa.overall_checks(d)) == [
        "overall_median_within_lane_medians:Enterprise:sales_cycle_median"
    ]


def test_sales_cycle_coverage_and_the_totals_weights_are_checked_like_the_other_metrics():
    d = built_doc()
    of(d, metric="sales_cycle_median")["coverage"] = {"members": 3, "of": 3}
    assert "overall_coverage:Enterprise:sales_cycle_median" in failing(
        oa.overall_checks(d)
    )
    d = built_doc()
    of(d, "Total", "sales_cycle_median")["lanes"][0]["weight"] += 1
    assert "overall_total_is_sum_of_segments:sales_cycle_median:weight" in failing(
        oa.overall_checks(d)
    )
