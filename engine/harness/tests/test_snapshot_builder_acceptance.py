"""Acceptance: the builder reads only the extracts and reproduces the observable truth, cell by cell.

For every unmasked measure of the truth's Snapshot at the final extract (K = that extract), the
builder's Snapshot must equal it by lane and month (team and month for heads), with no exceptions
and no lane overrides. One test per generated company keeps the companies from being regenerated.
"""

import pytest

from engine.harness.tests.test_snapshot_builder_support import (
    compare,
    snapshot_for,
)

VARIANTS = ("demand_limited", "capacity_constrained")
CASES = [(v, s, True) for s in (1, 2, 3) for v in VARIANTS] + [
    (v, 1, False) for v in VARIANTS
]


@pytest.mark.parametrize(
    "variant,seed,small", CASES, ids=lambda x: str(x).replace("True", "small")
)
def test_every_unmasked_measure_equals_the_observable_truth(variant, seed, small):
    co, snapshot = snapshot_for(variant, seed, small)
    assert {m: d[:5] for m, d in compare(snapshot, co.truth).items() if d} == {}
