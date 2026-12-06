"""The data dictionary names the quota objects and says which numbers are synthetic assumptions."""

from pathlib import Path

README = (Path(__file__).resolve().parents[1] / "README.md").read_text()


def section() -> str:
    start = README.index("## Quota objects")
    end = README.find("\n## ", start + 1)
    return README[start : end if end != -1 else None]


def test_every_quota_object_is_described():
    for name in ("QuotaSeat", "QuotaPlan", "QuotaAssignment"):
        assert f"`{name}`" in section()


def test_the_synthetic_assumptions_are_named_as_such():
    text = section()
    for assumption in (
        "over-assignment",
        "quota ramp",
        "planned quota",
        "unmatched",
    ):
        assert assumption in text, assumption
    assert "synthetic assumption" in text and "not measurements" in text


def test_the_reading_rule_and_the_deferred_measures_are_stated():
    text = section()
    assert "latest revision recorded at or before" in text
    assert "no attainment" in text or "not built" in text
    assert "quota_over" in text


def test_quota_stays_on_the_seat_and_the_two_readings_are_stated():
    text = section()
    assert "departure relief" not in text
    for phrase in (
        "stays on the seat",
        "frozen",
        "team obligation",
        "individual obligation",
        "`PlannedQuotaCents`",
        "`HolderQuotaCents`",
        "`UnstaffedQuotaCents`",
        "`RampGapCents`",
        "`ExcessAssignedCents`",
        "Promotion is not modeled",
        "no calibration",
        "re-plans",
    ):
        assert phrase in text, phrase


def test_the_ledger_text_says_who_is_absent_and_the_departure_policy_is_explicit():
    from engine.harness.contract.schemas import SCHEMAS

    docs = (section(), SCHEMAS["QuotaAssignment"].doc, SCHEMAS["QuotaSeat"].doc)
    assert "leaves later" not in "".join(docs) and "leave later" not in "".join(docs)
    assert "left on or before the plan date" in docs[0]
    assert "left on or before the plan date" in docs[2]
    for text in docs[:2]:
        assert "end of the plan year" in text or "plan year" in text
        assert "unstaffed" in text


def test_the_docs_do_not_overstate_unstaffed_quota_or_the_zero_before_a_planned_start():
    from engine.harness.contract.schemas import SCHEMAS

    docs = section() + SCHEMAS["QuotaAssignment"].doc
    assert "cost of attrition" not in docs
    assert "whatever the reason" in docs and "planned vacancy" in section()
    assert "zero *planned* quota before a planned start" in section()
    assert "carries zero" not in docs and "planned quota of a seat is zero" in docs
