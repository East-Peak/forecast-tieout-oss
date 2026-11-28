"""Acceptance: the builder reads only the extracts and reproduces the observable truth, cell by cell.

For every unmasked measure of the truth's Snapshot at the final extract (K = that extract), the
builder's Snapshot must equal it by lane and month (team and month for heads). One test per
generated company keeps the companies from being regenerated in every worker.

The only differences are of one kind, named below: a deal whose account was re-tiered before its
first sighting is, in the truth, placed by the lane it was created in when the re-tiered segment and
its source are not a generator lane. That lane shows in no extract (information the extracts do not
carry), so under rules R1 to R8 the truth is wrong for these records and the builder follows the
catalog (attribute time at_creation, the account as first observed). Each such comparison is expected
to differ (strictly: if it stops differing, or any other comparison differs, the test fails), and
re-attributing exactly the named records to their generator lane removes every difference.
"""

import pytest

from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    LANE_MEASURES,
    catalog,
    compare,
    end_of,
    snapshot_for,
    unseen_lane_records,
)

VARIANTS = ("demand_limited", "capacity_constrained")
CASES = [(v, s, True) for s in (1, 2, 3) for v in VARIANTS] + [
    (v, 1, False) for v in VARIANTS
]
PAIR = {"arrivals", "admissions", "opportunities_created", "open_start", "open_end"}
DEFAULT_DL = PAIR | {"queue_start", "queue_end", "wins", "losses", "bookings_cents"}
# (variant, seed, small) -> (opportunities placed by a hidden lane, measures that differ because of them)
LANE_FALLBACK = {
    ("demand_limited", 2, True): (["006SY0000000055"], PAIR | {"losses"}),
    ("capacity_constrained", 2, True): (["006SY0000000055"], PAIR | {"losses"}),
    ("demand_limited", 1, False): (
        [
            "006SY0000000132",
            "006SY0000000209",
            "006SY0000000214",
            "006SY0000000726",
            "006SY0000000951",
            "006SY0000001108",
        ],
        DEFAULT_DL,
    ),
    ("capacity_constrained", 1, False): (
        ["006SY0000000130", "006SY0000000207", "006SY0000000924"],
        (DEFAULT_DL | PAIR) - {"losses"},
    ),
}


@pytest.mark.parametrize(
    "variant,seed,small", CASES, ids=lambda x: str(x).replace("True", "small")
)
def test_every_unmasked_measure_equals_the_observable_truth(variant, seed, small):
    co, snapshot = snapshot_for(variant, seed, small)
    differing = {m for m, d in compare(snapshot, co.truth).items() if d}
    hidden, measures = LANE_FALLBACK.get((variant, seed, small), ([], set()))
    assert differing == measures, "measures that differ from the truth"
    assert sorted(unseen_lane_records(co)) == hidden
    assert measures <= {*LANE_MEASURES, "exits", "heads"}
    if hidden:  # the named records explain every difference
        fixed = build_snapshot(
            co.store,
            catalog(),
            end_of(co),
            mode="reconstructed",
            lane_overrides=unseen_lane_records(co),
        )
        assert {m for m, d in compare(fixed, co.truth).items() if d} == set()
