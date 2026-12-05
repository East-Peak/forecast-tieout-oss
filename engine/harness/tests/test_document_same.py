"""The CI comparison of a rebuilt screen document with the committed one: exact, except floats within a last-bits
tolerance (two runners with different processors disagree in the last bits) and the commit the document names."""

from engine.harness.scripts.document_same import differences


def doc(**over):
    base = {
        "meta": {"commit": "aaa", "schema": 8},
        "deals": {"open": [{"id": "D1", "p": 0.5506574669635531, "cents": 120000}]},
        "checks": [{"id": "c", "difference": 0.0, "ok": True}],
    }
    base.update(over)
    return base


def test_the_commit_and_last_bit_floats_are_not_differences():
    new = doc(
        deals={"open": [{"id": "D1", "p": 0.5506574669635532, "cents": 120000}]},
        checks=[{"id": "c", "difference": 1.4e-14, "ok": True}],
    )
    new["meta"]["commit"] = "bbb"
    assert differences(new, doc()) == []


def test_a_real_change_names_its_place():
    assert differences(
        doc(deals={"open": [{"id": "D1", "p": 0.5507, "cents": 120000}]}), doc()
    ) == ["deals/open/0/p"]
    assert differences(
        doc(deals={"open": [{"id": "D1", "p": 0.5506574669635531, "cents": 120001}]}),
        doc(),
    ) == ["deals/open/0/cents"]
    assert differences(
        doc(checks=[{"id": "c", "difference": 0.0, "ok": False}]), doc()
    ) == ["checks/0/ok"]


def test_integers_text_shape_and_type_are_exact():
    assert differences({"a": 1}, {"a": 1.0}) == ["a"]
    assert differences({"a": True}, {"a": 1}) == ["a"]
    assert differences({"a": [1, 2]}, {"a": [1]}) == ["a"]
    assert differences({"a": 1}, {"b": 1}) == ["a", "b"]
    assert differences({"a": "x"}, {"a": "y"}) == ["a"]
    assert differences({"a": None}, {"a": 0.0}) == ["a"]
    assert differences({"a": float("nan")}, {"a": float("nan")}) == []
    assert differences({"a": float("nan")}, {"a": 1.0}) == ["a"]
