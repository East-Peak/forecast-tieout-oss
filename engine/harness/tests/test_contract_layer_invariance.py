"""Decision 1 of the contract layer: the new-business book is exactly what it was before it.

Each development company is reduced to digests (see `contract_layer_baseline`) and compared with the
digests main produced before the contract layer existed. A failure names every place that moved.
"""

import pytest

from engine.harness.tests.contract_layer_baseline import (
    COMPANIES,
    fingerprints,
    load_baseline,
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
    moved = [
        f"{part}: {key}"
        for part, digests in before.items()
        for key, value in digests.items()
        if after[part].get(key) != value
    ]
    appeared = [
        f"{part}: {key}"
        for part, digests in after.items()
        for key in digests
        if key not in before[part]
    ]
    assert not moved, "changed:\n" + "\n".join(moved)
    assert not appeared, "new and not in the baseline:\n" + "\n".join(appeared)


def test_every_extract_date_and_both_pipeline_dates_are_covered(baseline):
    for digests in baseline["companies"].values():
        dates = {key.split("/")[0] for key in digests["extracts"]}
        assert len(dates) == 13  # the plan date and twelve month ends
        assert {key.split("/")[0] for key in digests["pipeline"]} == {
            "2025-01-24",
            "2025-07-31",
        }
        assert any(key.endswith("plan_file/plan_lines") for key in digests["extracts"])


def test_digests_ignore_last_bit_float_noise_between_platforms_but_not_real_change():
    import numpy as np

    from engine.harness.tests.contract_layer_baseline import digest

    a = np.array([1.0, 123456.789012345, 1e-7, -2.5, 0.0])
    assert digest(a) == digest(np.nextafter(a, np.inf))
    assert digest(a) != digest(a * (1 + 1e-6))
    assert digest({"x": 0.1 + 0.2}) == digest({"x": 0.3})
    assert digest(-0.0) == digest(0.0)
    assert digest(np.array([1, 2])) != digest(np.array([1.0, 2.0]))
