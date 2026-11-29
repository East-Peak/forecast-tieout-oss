"""Plan inputs as an assumption set at the model's grain: the declared inheritance rule, the mapping
table, what the plan does not state and which lines cannot be used. Hand-built evidence, no generator."""

import dataclasses
from datetime import date

import numpy as np
import pytest

from engine.harness.contract.plan import PlanLine, PlanLines
from engine.harness.planning.assumptions import (
    AeSelfSourcing,
    Assumption,
    AssumptionSet,
    BdrOutput,
    CarryingCeiling,
    DealSize,
    Heads,
    OffersPerMql,
    Ramp,
    RequisitionStart,
    StartDelay,
    Unestimated,
    WinProbability,
)
from engine.harness.planning.plan_assumptions import (
    MAPPING,
    ModelShape,
    plan_assumptions,
)
from engine.harness.tests.forecast_support import (
    deal_size,
    prov,
    win_probability,
)

AS_OF = date(2025, 1, 24)
MONTHS = [f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}-01" for m in range(2, 14)]
SMB_PAID, SMB_EVENTS, SMB_BDR, ENT_PAID, ENT_SELF = (
    "segment=SMB;source=Paid",
    "segment=SMB;source=Events",
    "segment=SMB;source=BDR Outbound",
    "segment=Enterprise;source=Paid",
    "segment=Enterprise;source=AE Self-Sourced",
)
LANES = (SMB_PAID, SMB_EVENTS, SMB_BDR, ENT_PAID, ENT_SELF)
TEAMS = ("AE-SMB", "AE-SMB", "AE-SMB", "AE-Enterprise", "AE-Enterprise")


def delay(days=(0, 30), survival=(0.5, 0.0)):
    return StartDelay(days, survival, 4, 0, "AE", days[-1])


def evidence() -> AssumptionSet:
    a = lambda kind, lane, payload: Assumption(
        kind,
        lane,
        payload,
        str(AS_OF),
        None,
        "evidence",
        "test",
        f"{AS_OF}T23:59:59Z",
        prov(),
    )
    rows = []
    for lane in LANES:
        rows.append(a("win_probability", lane, win_probability(0.01, 0.02, 400)))
        rows.append(a("deal_size", lane, deal_size(10_000.0)))
        rows.append(a("offers_per_mql", lane, OffersPerMql(0.6)))
    rows += [
        a("bdr_output", SMB_BDR, BdrOutput(1.5, 1.0, 2.0, 1.5, 1.0, "SMB")),
        a(
            "ae_self_sourcing",
            ENT_SELF,
            AeSelfSourcing(0.2, 0.1, 0.3, 0.2, 1.0, "Enterprise"),
        ),
        a("carrying_ceiling", "AE-SMB", CarryingCeiling(6.0)),
        a(
            "carrying_ceiling",
            "AE-Enterprise",
            Unestimated("unidentified", "never bound"),
        ),
        a(
            "ramp",
            "role=AE",
            Ramp(
                "AE",
                ((1, 12),),
                (0.5,),
                ((0.4, 0.6),),
                (0.5,) * 12,
                (1.0,),
                5.0,
                "fitted",
            ),
        ),
        a("ramp", "role=BDR", Unestimated("not_estimated", "too few")),
        a("attrition", "role=AE", Unestimated("not_estimated", "none")),
        a(
            "heads",
            "*",
            Heads(
                (
                    RequisitionStart("R1", "AE-SMB", "AE", "2025-03-03", 0, delay()),
                    RequisitionStart(
                        "R2", "AE-Enterprise", "AE", "2025-04-01", 0, delay()
                    ),
                )
            ),
        ),
    ]
    return AssumptionSet("evidence", tuple(rows))


def shape(offer=1.25) -> ModelShape:
    return ModelShape(
        LANES,
        TEAMS,
        dict.fromkeys(LANES, offer),
        {("AE", "SMB"): 2, ("AE", "Enterprise"): 1, ("BDR", None): 1},
        {
            ("AE", "SMB"): "AE-SMB",
            ("AE", "Enterprise"): "AE-Enterprise",
            ("BDR", None): "BDR-1",
        },
    )


def line(metric, lane, value, unit="ratio", role="input", months=MONTHS):
    return [
        PlanLine(
            "FY25-v1",
            metric,
            lane,
            m,
            value,
            unit,
            role,
            "Plan author",
            "2025-01-24T14:00:00Z",
        )
        for m in months
    ]


def plan(*groups) -> PlanLines:
    return PlanLines(
        "FY25-v1", "2025-01-24T23:59:59Z", tuple(x for g in groups for x in g)
    )


def build(*groups, ev=None, sh=None):
    return plan_assumptions(plan(*groups), ev or evidence(), sh or shape(), AS_OF)


def share(w: WinProbability) -> float:
    c = w.creation.incidence
    return c.win[-1] / (c.win[-1] + c.loss[-1])


def median_day(w: WinProbability) -> int:
    c = np.array(w.creation.incidence.win)
    return int(np.argmax(c >= 0.5 * c[-1]))


def get(pa, kind, lane):
    return pa.assumptions.get(kind, lane)


def test_a_rate_stated_for_a_segment_and_group_reaches_every_lane_beneath_unchanged():
    pa = build(line("win_rate", "segment=SMB;source.group=Marketing", 0.30))
    for lane in (SMB_PAID, SMB_EVENTS):
        assert share(get(pa, "win_probability", lane).payload) == pytest.approx(0.30)
        assert get(pa, "win_probability", lane).basis == "plan"
    # lanes the line does not cover keep the evidence curve, and are listed as such
    ev = evidence().get("win_probability", SMB_BDR)
    assert (
        get(pa, "win_probability", SMB_BDR).payload
        == dataclasses.replace(ev, basis="plan").payload
    )
    assert any(
        n.kind == "win_probability" and SMB_BDR in n.lanes for n in pa.not_stated
    )
    # a derived lane is no longer wholly carried; only the cycle (not stated) is listed for it
    assert not any(
        n.kind == "win_probability" and not n.component and SMB_PAID in n.lanes
        for n in pa.not_stated
    )
    assert listed(pa, "win_probability", "sales cycle median") >= {SMB_PAID}


def test_a_win_rate_changes_the_mix_of_outcomes_not_the_resolved_share():
    pa = build(line("win_rate", "segment=SMB;source.group=Marketing", 0.30))
    old = evidence().get("win_probability", SMB_PAID).payload.creation.incidence
    new = get(pa, "win_probability", SMB_PAID).payload.creation.incidence
    assert new.win[-1] + new.loss[-1] == pytest.approx(old.win[-1] + old.loss[-1])
    assert new.support_end == old.support_end
    for c in (new,):
        assert np.all(np.diff(c.win) >= -1e-12) and np.all(np.diff(c.loss) >= -1e-12)
        assert np.allclose(np.array(c.win) + c.loss + c.survival, 1.0)


def test_the_most_specific_stated_line_applies():
    pa = build(
        line("win_rate", "segment=SMB", 0.20),
        line("win_rate", "segment=SMB;source.group=Marketing", 0.30),
    )
    assert share(get(pa, "win_probability", SMB_PAID).payload) == pytest.approx(0.30)
    assert share(get(pa, "win_probability", SMB_BDR).payload) == pytest.approx(0.20)


def test_a_stated_cycle_sets_the_median_day_of_a_win():
    old = median_day(evidence().get("win_probability", SMB_PAID).payload)
    pa = build(
        line(
            "sales_cycle_median",
            "segment=SMB;source.group=Marketing",
            2.0 * old,
            "days",
        )
    )
    assert abs(median_day(get(pa, "win_probability", SMB_PAID).payload) - 2 * old) <= 1


def test_a_stated_deal_size_is_the_expected_dollars_of_a_win():
    pa = build(line("average_deal", "segment=SMB", 2_500_000, "cents"))
    for lane in (SMB_PAID, SMB_EVENTS, SMB_BDR):
        d = get(pa, "deal_size", lane).payload
        assert isinstance(d, DealSize) and d.expected_dollars == pytest.approx(25_000.0)
        assert d.booked_to_recorded == 1.0  # not stated: the evidence's ratio stands
    assert get(pa, "deal_size", ENT_PAID).payload.expected_dollars == 10_000.0


def test_mql_to_opportunity_becomes_offers_through_the_evidence_offer_ratio():
    pa = build(line("mql_to_opportunity", "source=Paid", 0.4), sh=shape(offer=1.5))
    for lane in (SMB_PAID, ENT_PAID):
        assert get(pa, "offers_per_mql", lane).payload.per_mql == pytest.approx(0.6)
    assert (
        get(pa, "offers_per_mql", SMB_EVENTS).payload.per_mql == 0.6
    )  # evidence, listed
    none = build(line("mql_to_opportunity", "source=Paid", 0.4), sh=shape(offer=None))
    assert get(none, "offers_per_mql", SMB_PAID).payload.per_mql == 0.6
    assert any(
        u.metric == "mql_to_opportunity" and "offer" in u.reason for u in none.unused
    )


def test_a_segment_volume_splits_in_proportion_to_the_evidence_and_sums_back():
    ev = evidence()
    second = "segment=SMB;source=Outbound B"
    rows = [
        dataclasses.replace(a, payload=BdrOutput(0.375, 0.2, 0.5, 1.5, 0.25, "SMB"))
        if a.kind == "bdr_output"
        else a
        for a in ev.assumptions
    ]
    rows.append(
        dataclasses.replace(
            ev.get("bdr_output", SMB_BDR),
            lane=second,
            payload=BdrOutput(1.125, 1.0, 2.0, 1.5, 0.75, "SMB"),
        )
    )
    sh = dataclasses.replace(
        shape(), lanes=(*LANES, second), lane_team=(*TEAMS, "AE-SMB")
    )
    pa = build(
        line("provisional_bdr_opps_per_ramped_month", "segment=SMB", 6.0, "count"),
        ev=AssumptionSet("evidence", tuple(rows)),
        sh=sh,
    )
    one, two = (get(pa, "bdr_output", lane).payload for lane in (SMB_BDR, second))
    assert (one.rate, two.rate) == pytest.approx((1.5, 4.5))
    assert one.rate + two.rate == pytest.approx(6.0, abs=1e-12)
    assert one.aggregate_rate == two.aggregate_rate == 6.0 and (
        one.share,
        two.share,
    ) == (0.25, 0.75)


def test_self_sourcing_and_capacity_and_ramp_are_mapped():
    pa = build(
        line(
            "provisional_ae_self_sourced_per_ramped_month",
            "segment=Enterprise",
            0.4,
            "count",
        ),
        line("provisional_carrying_capacity_per_ae", "segment=Enterprise", 9, "count"),
        line("provisional_ramp_days", "role=AE", 100, "days"),
    )
    assert get(pa, "ae_self_sourcing", ENT_SELF).payload.rate == pytest.approx(0.4)
    c = get(pa, "carrying_ceiling", "AE-Enterprise").payload
    assert (
        isinstance(c, CarryingCeiling) and c.ceiling == 9.0 and c.status == "estimated"
    )
    r = get(pa, "ramp", "role=AE").payload
    assert r.source == "entered"
    assert r.weights == (
        0.0,
        0.0,
        0.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
    )  # ramped from month 4 (mid-month 106 >= 100)
    assert pa.carry_ramp.weights == r.weights
    assert get(pa, "ramp", "role=BDR").payload.status == "not_estimated"


def test_a_stated_slip_and_planned_heads_make_the_requisitions():
    heads = [
        *line(
            "provisional_planned_heads",
            "role=AE;segment=SMB",
            2,
            "count",
            months=MONTHS[:2],
        ),
        *line(
            "provisional_planned_heads",
            "role=AE;segment=SMB",
            3,
            "count",
            months=MONTHS[2:5],
        ),
        *line(
            "provisional_planned_heads",
            "role=AE;segment=SMB",
            4,
            "count",
            months=MONTHS[5:],
        ),
    ]
    pa = build(heads, line("provisional_hire_slip_days", "role=AE", 0, "days"))
    reqs = get(pa, "heads", "*").payload.requisitions
    planned = [(r.team, r.planned_start) for r in reqs if r.team == "AE-SMB"]
    assert planned == [
        ("AE-SMB", MONTHS[2]),
        ("AE-SMB", MONTHS[5]),
    ]  # 2 -> 3 and 3 -> 4
    assert all(
        r.delay.days == (0,) and r.delay.survival == (0.0,) and r.delay.source == "plan"
        for r in reqs
    )
    assert [r.team for r in reqs if r.team != "AE-SMB"] == [
        "AE-Enterprise"
    ]  # evidence requisition kept, plan slip applied
    assert not any(u.metric.startswith("provisional_planned_heads") for u in pa.unused)


def test_every_input_line_is_used_or_listed_with_a_reason():
    groups = [
        line("win_rate", "segment=SMB", 0.3),
        line("win_rate", "segment=Nowhere", 0.3),
        line("provisional_spend", "program=Search", 100_000, "cents"),
        line("provisional_source_mix", "segment=SMB;source=Paid", 0.5),
        line("not_a_metric", "segment=SMB", 1.0, "count"),
        [
            PlanLine(
                "FY25-v1",
                "average_deal",
                "segment=SMB",
                m,
                1_000_000 + i,
                "cents",
                "input",
                "a",
                "2025-01-24T14:00:00Z",
            )
            for i, m in enumerate(MONTHS)
        ],
    ]
    pa = build(*groups)
    series = {(g[0].metric, g[0].lane) for g in groups}
    used = set(pa.used)
    listed = {(u.metric, u.lane) for u in pa.unused}
    assert used | listed == series and not used & listed
    assert used == {("win_rate", "segment=SMB")}
    why = {(u.metric, u.lane): u.reason for u in pa.unused}
    assert "no model lane" in why["win_rate", "segment=Nowhere"]
    assert "not a mapped metric" in why["not_a_metric", "segment=SMB"]
    assert "spend" in why["provisional_spend", "program=Search"]
    assert "varies" in why["average_deal", "segment=SMB"]
    assert set(MAPPING) >= {"win_rate", "average_deal", "provisional_planned_heads"}


def test_targets_and_checks_are_never_read():
    inputs = line("win_rate", "segment=SMB", 0.3)
    base = build(inputs)
    more = build(
        inputs,
        line("bookings", "segment=SMB", 5, "cents", "target"),
        line("won_deals", "segment=SMB", 9, "count", "check"),
    )
    assert more.assumptions == base.assumptions and more.unused == base.unused


def test_lines_recorded_after_the_as_of_day_are_not_read():
    late = [
        dataclasses.replace(x, recorded_at="2025-01-25T00:00:01Z", value=0.9)
        for x in line("win_rate", "segment=SMB", 0.3)
    ]
    assert build(late).assumptions == build().assumptions


def test_a_derived_assumption_says_which_line_it_came_from_and_how():
    pa = build(
        line("win_rate", "segment=SMB;source.group=Marketing", 0.30),
        line("provisional_ramp_days", "role=AE", 100, "days"),
    )
    a = get(pa, "win_probability", SMB_PAID)
    assert (
        a.basis == "plan"
        and a.author == "Plan author"
        and a.recorded_at == "2025-01-24T14:00:00Z"
    )
    assert (
        "win_rate" in a.provenance.note
        and "segment=SMB;source.group=Marketing" in a.provenance.note
    )
    assert "FY25-v1" in a.provenance.note and "unchanged" in a.provenance.note
    d = next(
        x for x in pa.derivations if x.kind == "win_probability" and x.lane == SMB_PAID
    )
    assert (d.metric, d.plan_lane, d.rule) == (
        "win_rate",
        "segment=SMB;source.group=Marketing",
        "rate",
    )


def test_every_evidence_key_is_derived_or_carried_and_carried_ones_are_listed():
    pa = build(line("win_rate", "segment=SMB;source.group=Marketing", 0.30))
    ev = evidence()
    assert set(pa.assumptions.keys()) == set(ev.keys())
    derived = {(d.kind, d.lane) for d in pa.derivations}
    # a whole assumption is carried (listed with no component); a derived one may also list the
    # components of it the plan did not state, so a key is never both derived and wholly carried
    listed = {(n.kind, lane) for n in pa.not_stated for lane in n.lanes}
    carried = {
        (n.kind, lane) for n in pa.not_stated if not n.component for lane in n.lanes
    }
    assert derived | carried == set(ev.keys()) and not derived & carried
    assert carried <= listed
    assert {a.basis for a in pa.assumptions.assumptions} == {
        "plan"
    } and pa.assumptions.basis == "plan"


def test_a_series_that_does_not_cover_the_plan_year_is_unused_and_the_evidence_stands():
    january_only = line("win_rate", "segment=SMB", 0.3, months=MONTHS[-1:])
    half_year = line("win_rate", "segment=SMB", 0.3, months=MONTHS[:6])
    for partial in (january_only, half_year):
        pa = build(partial)
        assert pa.assumptions == build().assumptions  # the evidence value stands
        assert ("win_rate", "segment=SMB") not in pa.used
        why = {(u.metric, u.lane): u.reason for u in pa.unused}
        assert "cover" in why["win_rate", "segment=SMB"]
        listed = {(n.kind, lane) for n in pa.not_stated for lane in n.lanes}
        assert ("win_probability", SMB_PAID) in listed


def test_a_constant_series_over_every_month_of_the_plan_year_is_used():
    pa = build(line("win_rate", "segment=SMB", 0.3))
    assert ("win_rate", "segment=SMB") in pa.used and not pa.unused
    assert share(get(pa, "win_probability", SMB_PAID).payload) == pytest.approx(0.3)


def test_lines_outside_the_plan_year_do_not_change_a_covered_series():
    outside = line("win_rate", "segment=SMB", 0.9, months=["2025-01-01"])
    pa = build(line("win_rate", "segment=SMB", 0.3), outside)
    assert ("win_rate", "segment=SMB") in pa.used
    assert share(get(pa, "win_probability", SMB_PAID).payload) == pytest.approx(0.3)


def heads_series(role_lane, values):
    return [
        x
        for v, m in zip(values, MONTHS, strict=True)
        for x in line("provisional_planned_heads", role_lane, v, "count", months=[m])
    ]


def test_a_planned_head_reduction_is_not_partly_applied():
    # AE SMB has two employed: 2 -> 1 falls below them; 3 -> 2 falls month over month
    for values in (
        [2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1],
        [3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2],
    ):
        pa = build(heads_series("role=AE;segment=SMB", values))
        key = ("provisional_planned_heads", "role=AE;segment=SMB")
        assert key not in pa.used
        why = {(u.metric, u.lane): u.reason for u in pa.unused}
        assert "planned reductions are not modeled" in why[key]
        assert get(pa, "heads", "*").payload == evidence().get("heads", "*").payload
        assert "heads" in {n.kind for n in pa.not_stated}


def listed(pa, kind, component):
    return {
        lane
        for n in pa.not_stated
        if (n.kind, n.component) == (kind, component)
        for lane in n.lanes
    }


def test_a_cycle_only_plan_lists_the_win_rate_as_not_stated_for_the_lanes_it_reaches():
    pa = build(line("sales_cycle_median", "segment=SMB", 120, "days"))
    assert ("sales_cycle_median", "segment=SMB") in pa.used
    assert listed(pa, "win_probability", "win rate") == {SMB_PAID, SMB_EVENTS, SMB_BDR}
    assert not listed(pa, "win_probability", "sales cycle median")
    # a rate-only plan lists the cycle instead; a plan stating both lists neither
    only_rate = build(line("win_rate", "segment=SMB", 0.3))
    assert listed(only_rate, "win_probability", "sales cycle median") == {
        SMB_PAID,
        SMB_EVENTS,
        SMB_BDR,
    }
    both = build(
        line("win_rate", "segment=SMB", 0.3),
        line("sales_cycle_median", "segment=SMB", 120, "days"),
    )
    assert not [
        n for n in both.not_stated if n.kind == "win_probability" and n.component
    ]


def test_a_line_that_reaches_only_some_lanes_beneath_it_lists_the_uncovered_lanes():
    sh = dataclasses.replace(
        shape(), offer_ratio={**dict.fromkeys(LANES, 1.25), SMB_EVENTS: None}
    )
    pa = build(line("mql_to_opportunity", "segment=SMB", 0.2), sh=sh)
    assert ("mql_to_opportunity", "segment=SMB") in pa.used
    assert listed(pa, "offers_per_mql", "mql_to_opportunity") == {SMB_EVENTS}
    why = next(n.reason for n in pa.not_stated if n.component == "mql_to_opportunity")
    assert "segment=SMB" in why and "offers per admission" in why


def test_stated_heads_list_the_slip_and_the_other_teams_heads_as_not_stated():
    pa = build(heads_series("role=AE;segment=SMB", [3] * 12))
    assert listed(pa, "heads", "hire slip (AE)") == {"*"}
    assert listed(pa, "heads", "planned heads (AE Enterprise)") == {"*"}
    assert not listed(pa, "heads", "planned heads (AE SMB)")


def bdr_shape(by_segment):
    base = shape()
    return dataclasses.replace(
        base,
        employed={**base.employed, ("BDR", None): sum(by_segment.values())},
        bdr_by_segment=by_segment,
    )


def test_planned_bdr_hires_stated_above_the_segment_are_allocated_by_employed_bdrs():
    sh = bdr_shape({"SMB": 3, "Enterprise": 1})
    pa = build(heads_series("role=BDR", [4, 4, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6]), sh=sh)
    key = ("provisional_planned_heads", "role=BDR")
    assert key in pa.used
    planned = [
        r
        for r in get(pa, "heads", "*").payload.requisitions
        if r.req_id.startswith("PLAN-BDR")
    ]
    assert len(planned) == 2  # the plan's count, whole hires
    assert all(r.team == "BDR-1" and r.role == "BDR" for r in planned)
    assert sorted(r.segment for r in planned) == ["Enterprise", "SMB"]
    note = next(
        d.how for d in pa.derivations if d.metric == key[0] and d.plan_lane == key[1]
    )
    assert "in proportion to the BDRs employed" in note and "SMB 3" in note


def test_allocated_bdr_hires_sum_back_and_follow_the_employed_split():
    sh = bdr_shape({"SMB": 3, "Mid-Market": 2, "Enterprise": 1})
    pa = build(
        heads_series("role=BDR", [6, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12]), sh=sh
    )
    planned = [
        r
        for r in get(pa, "heads", "*").payload.requisitions
        if r.req_id.startswith("PLAN-BDR")
    ]
    by = {
        s: sum(r.segment == s for r in planned)
        for s in ("SMB", "Mid-Market", "Enterprise")
    }
    assert len(planned) == 6 and by == {"SMB": 3, "Mid-Market": 2, "Enterprise": 1}


def test_a_segment_stated_bdr_series_keeps_its_segment():
    sh = bdr_shape({"SMB": 3, "Enterprise": 1})
    pa = build(heads_series("role=BDR;segment=SMB", [3, 4] + [4] * 10), sh=sh)
    planned = [
        r
        for r in get(pa, "heads", "*").payload.requisitions
        if r.req_id.startswith("PLAN-BDR")
    ]
    assert [r.segment for r in planned] == ["SMB"]


def test_planned_bdr_hires_with_no_bdr_employed_are_unused():
    sh = dataclasses.replace(shape(), bdr_by_segment={})
    sh = dataclasses.replace(
        sh, employed={k: v for k, v in sh.employed.items() if k[0] != "BDR"}
    )
    pa = build(heads_series("role=BDR", [0, 2] + [2] * 10), sh=sh)
    why = {(u.metric, u.lane): u.reason for u in pa.unused}
    assert "no BDR is employed" in why["provisional_planned_heads", "role=BDR"]
