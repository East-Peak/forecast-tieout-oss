"""Assumption types: typed payload per kind, three bases, scenarios as sparse overlays."""

import dataclasses

import pytest

from engine.harness.planning.assumptions import (
    KINDS,
    Assumption,
    AssumptionSet,
    Attrition,
    CarryingCeiling,
    MqlConversion,
    Provenance,
    SpendResponse,
    Unestimated,
    WinProbability,
)


def prov(**kw):
    base = {
        "count": 12,
        "exposure": 40.0,
        "parent": "*",
        "weight": 0.25,
        "as_of": "2025-06-30",
        "known_at": "2025-06-30T00:00:00Z",
        "completeness": "complete",
    }
    return Provenance(**{**base, **kw})


def evidence(kind, lane, payload, **kw):
    fields = {
        "kind": kind,
        "lane": lane,
        "payload": payload,
        "valid_from": "2025-06-30",
        "valid_to": None,
        "basis": "evidence",
        "author": "estimate",
        "recorded_at": "2025-06-30T00:00:00Z",
        "provenance": prov(),
    }
    return Assumption(**{**fields, **kw})


def test_the_design_table_lists_its_kinds():
    assert set(KINDS) == {
        "win_probability", "timing", "deal_size", "mql_conversion", "offers_per_mql", "mql_lag", "load_stretch",
        "spend", "spend_response", "bdr_output", "ae_self_sourcing", "run_rate",
        "carrying_ceiling", "ramp", "heads", "attrition", "demand_trend", "replacement", "reopen",
    }  # fmt: skip


def test_a_payload_must_match_its_kind():
    evidence("mql_conversion", "lane-a", MqlConversion(p=0.3))
    with pytest.raises(ValueError, match="mql_conversion"):
        evidence(
            "mql_conversion",
            "lane-a",
            Attrition(monthly_hazard=0.01, low95=0.0, high95=0.02),
        )
    with pytest.raises(ValueError, match="kind"):
        evidence("not_a_kind", "lane-a", MqlConversion(p=0.3))


def test_any_kind_may_carry_an_explicit_status_instead_of_a_number():
    a = evidence("spend", "lane-a", Unestimated("unavailable", "spend_cents is masked"))
    assert a.payload.status == "unavailable" and "masked" in a.payload.reason
    with pytest.raises(ValueError, match="status"):
        Unestimated("guessed", "x")


def test_spend_response_is_a_placeholder_labelled_not_estimated():
    p = SpendResponse()
    assert p.status == "not_estimated"


def test_provenance_requires_the_fields_an_estimate_always_carries():
    for bad in ({"completeness": "mostly"}, {"as_of": ""}, {"known_at": ""}):
        with pytest.raises(ValueError):
            prov(**bad)
    p = prov()
    assert (p.count, p.exposure, p.parent, p.weight) == (12, 40.0, "*", 0.25)
    assert p.completeness == "complete"


def test_the_clock_fields_validate():
    with pytest.raises(ValueError, match="basis"):
        evidence("mql_conversion", "a", MqlConversion(p=0.3), basis="guess")
    with pytest.raises(ValueError, match="valid_to"):
        evidence("mql_conversion", "a", MqlConversion(p=0.3), valid_to="2025-01-01")


def test_a_set_is_keyed_by_kind_and_lane_and_rejects_duplicates():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3))
    b = evidence("mql_conversion", "b", MqlConversion(p=0.4))
    s = AssumptionSet("evidence", (a, b))
    assert s.get("mql_conversion", "b").payload.p == 0.4
    assert s.lanes("mql_conversion") == ("a", "b")
    assert s.kinds() == ("mql_conversion",)
    with pytest.raises(ValueError, match="duplicate"):
        AssumptionSet("evidence", (a, a))
    with pytest.raises(KeyError):
        s.get("mql_conversion", "z")


def test_each_assumption_basis_must_match_its_set():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3), basis="plan")
    with pytest.raises(ValueError, match="basis"):
        AssumptionSet("evidence", (a,))
    AssumptionSet("plan", (a,))


def test_a_scenario_is_a_sparse_overlay_that_never_changes_structure():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3))
    b = evidence("mql_conversion", "b", MqlConversion(p=0.4))
    base = AssumptionSet("evidence", (a, b))
    tweak = dataclasses.replace(
        a, payload=MqlConversion(p=0.5), basis="scenario", author="stuart"
    )
    scenario = base.overlay((tweak,))
    assert scenario.basis == "scenario" and len(scenario.assumptions) == 1
    resolved = scenario.resolve()
    assert resolved.get("mql_conversion", "a").payload.p == 0.5
    assert resolved.get("mql_conversion", "b").payload.p == 0.4  # untouched
    assert (
        base.get("mql_conversion", "a").payload.p == 0.3
    )  # the evidence is not edited
    assert resolved.keys() == base.keys()


def test_overlaying_an_unknown_kind_or_lane_is_an_error():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3))
    base = AssumptionSet("evidence", (a,))
    new_lane = dataclasses.replace(a, lane="zzz", basis="scenario")
    new_kind = evidence("attrition", "a", Attrition(0.01, 0.0, 0.02), basis="scenario")
    for bad in (new_lane, new_kind):
        with pytest.raises(ValueError, match="unknown"):
            base.overlay((bad,))


def test_only_a_scenario_has_a_base_and_only_an_evidence_set_can_be_one():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3))
    with pytest.raises(ValueError, match="base"):
        AssumptionSet("scenario", (dataclasses.replace(a, basis="scenario"),))
    plan_set = AssumptionSet("plan", (dataclasses.replace(a, basis="plan"),))
    with pytest.raises(ValueError, match="evidence"):
        plan_set.overlay((dataclasses.replace(a, basis="scenario"),))
    with pytest.raises(ValueError, match="base"):
        AssumptionSet("evidence", (a,), base=AssumptionSet("evidence", (a,)))


def test_resolving_a_scenario_of_a_scenario_is_not_allowed():
    a = evidence("mql_conversion", "a", MqlConversion(p=0.3))
    scenario = AssumptionSet("evidence", (a,)).overlay(
        (dataclasses.replace(a, basis="scenario"),)
    )
    with pytest.raises(ValueError, match="evidence"):
        scenario.overlay((dataclasses.replace(a, basis="scenario"),))


def test_win_probability_and_ceiling_payloads_carry_their_structure():
    c = CarryingCeiling(
        ceiling=None, status="unidentified", reason="too few constrained months",
        months_used=40, constrained_months=0, observed_upper_tail=12.0,
    )  # fmt: skip
    assert c.ceiling is None and c.status == "unidentified"
    assert WinProbability(cells=(), creation=None).cells == ()
