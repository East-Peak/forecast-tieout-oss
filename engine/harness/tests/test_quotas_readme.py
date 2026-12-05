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
        "departure relief",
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


def test_the_ledger_text_says_who_is_absent_and_the_departure_policy_is_explicit():
    from engine.harness.contract.schemas import SCHEMAS

    docs = (section(), SCHEMAS["QuotaAssignment"].doc, SCHEMAS["QuotaSeat"].doc)
    assert "leaves later" not in "".join(docs) and "leave later" not in "".join(docs)
    assert "left on or before the plan date" in docs[0]
    assert "left on or before the plan date" in docs[2]
    for text in docs[:2]:
        assert "every later quarter of the plan year" in text
        assert "attainment" in text and "carried quota" in text
