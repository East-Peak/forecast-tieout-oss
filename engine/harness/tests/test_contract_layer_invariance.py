"""Decision 1 of the contract layer: the new-business book is exactly what it was before it.

Each development company is reduced to digests (see `contract_layer_baseline`) and compared with the
digests main produced before the contract layer existed. A failure names every place that moved.
"""

import pytest

from engine.harness.tests.contract_layer_baseline import (
    COMPANIES,
    fingerprints,
    load_baseline,
    moved,
)


@pytest.fixture(scope="module")
def baseline():
    return load_baseline()


@pytest.mark.parametrize(("variant", "seed"), COMPANIES)
def test_the_new_business_book_is_unchanged_on_development_seeds(
    baseline, variant, seed
):
    before = baseline["companies"][f"{variant}/{seed}"]
    after = fingerprints(variant, seed, baseline["objects"])
    places = moved(before, after)
    assert not places, "\n".join(places)


def test_compare_names_what_moved_what_is_new_and_what_is_missing():
    from engine.harness.tests.contract_layer_baseline import compare

    one = {
        "extracts": {"d/sf/Opportunity": "aa"},
        "pipeline": {"d/forecast": {"x": {"e": "h"}}},
    }
    same = {"companies": {"v/1": one, "v/2": one}}
    assert compare(same, same) == {"v/1": [], "v/2": []}
    other = {"extracts": {"d/sf/Opportunity": "bb", "d/sf/Extra": "cc"}, "pipeline": {}}
    found = compare(same, {"companies": {"v/1": other}})
    assert found["v/2"] == ["missing: after"]
    assert "changed: extracts: d/sf/Opportunity" in found["v/1"]
    assert "new: extracts: d/sf/Extra" in found["v/1"]
    assert any(p.startswith("changed: pipeline: d/forecast") for p in found["v/1"])


def test_every_extract_date_and_both_pipeline_dates_are_covered(baseline):
    for digests in baseline["companies"].values():
        dates = {key.split("/")[0] for key in digests["extracts"]}
        assert len(dates) == 13  # the plan date and twelve month ends
        assert {key.split("/")[0] for key in digests["pipeline"]} == {
            "2025-01-24",
            "2025-07-31",
        }
        assert any(key.endswith("plan_file/plan_lines") for key in digests["extracts"])


def test_float_images_hold_within_tolerance_and_catch_real_change():
    import numpy as np

    from engine.harness.tests.contract_layer_baseline import differences, numeric_image

    a = np.array([1.0, 123456.789012345, 1e-7, -2.5, 0.0, 1.0000000005])
    noisy = np.nextafter(a, np.inf)
    noisy[-1] = 1.0000000004999999  # straddles a nine-digit rounding boundary
    assert differences(numeric_image({"x": a}), numeric_image({"x": noisy})) == []
    moved = a * (1 + 1e-6)
    assert differences(numeric_image({"x": a}), numeric_image({"x": moved})) == ["x"]
    assert differences(numeric_image({"k": "a"}), numeric_image({"k": "b"})) == ["k"]
    assert differences(numeric_image({"n": 3}), numeric_image({"n": 3.0})) == ["n"]
    gone = differences(numeric_image({"x": a}), numeric_image({"y": a}))
    assert {p.split("#")[0] for p in gone} == {"x", "y"}


def test_nan_and_infinity_are_counted_not_summed():
    import numpy as np

    from engine.harness.tests.contract_layer_baseline import differences, numeric_image

    a = np.array([np.nan, 1.0, np.inf])
    assert differences(numeric_image({"x": a}), numeric_image({"x": a.copy()})) == []
    b = np.array([np.nan, np.nan, np.inf])
    assert differences(numeric_image({"x": a}), numeric_image({"x": b})) == ["x"]


def test_a_hash_of_the_assumptions_is_left_to_the_assumptions_themselves():
    """The forecast manifest's assumption fingerprint hashes `repr` of float payloads: one
    last-bit difference between platforms changes all of it. The assumptions it hashes are
    compared within the tolerance, so the hash is not compared again; nothing else is skipped."""
    from engine.harness.tests.contract_layer_baseline import differences, numeric_image

    def run(fp, seed=7):
        return numeric_image({"manifest": {"assumption_fingerprint": fp, "seed": seed}})

    assert differences(run("aaaa"), run("bbbb")) == []
    assert differences(run("aaaa"), run("aaaa", seed=8)) == ["manifest/seed"]
