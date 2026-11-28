"""Set-based construction: the number of governed queries does not grow with the number of months,
and a Snapshot over fewer months is the same series (its opening stocks carry what came before)."""

import numpy as np
import pytest

from engine.harness.evidence import lanes, snapshot_builder
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    LANE_MEASURES,
    catalog,
    company,
    end_of,
)


@pytest.fixture
def query_calls(monkeypatch):
    import engine.harness.query as q

    calls = []
    real = q.query

    def counting(*args, **kwargs):
        calls.append(args[2])
        return real(*args, **kwargs)

    monkeypatch.setattr(q, "query", counting)
    monkeypatch.setattr(lanes, "query", counting)
    return calls


def test_the_number_of_queries_does_not_depend_on_the_number_of_months(query_calls):
    co = company("demand_limited", 1, True)
    end = end_of(co)
    full = build_snapshot(co.store, catalog(), end, mode="reconstructed")
    many = len(query_calls)
    query_calls.clear()
    short = build_snapshot(
        co.store, catalog(), end, mode="reconstructed", months=full.months[-3:]
    )
    assert len(full.months) > 3 and short.months == full.months[-3:]
    assert len(query_calls) == many
    assert many <= 8  # four governed series, two lane maps, one sourcing series


def test_a_shorter_window_carries_its_opening_stocks_and_matches_the_longer_one():
    co = company("capacity_constrained", 1, True)
    end = end_of(co)
    full = build_snapshot(co.store, catalog(), end, mode="reconstructed")
    short = build_snapshot(
        co.store, catalog(), end, mode="reconstructed", months=full.months[-4:]
    )
    assert short.lanes == tuple(l for l in full.lanes if l in short.lanes)
    for name in LANE_MEASURES:
        mine = getattr(short, name).values
        theirs = np.array(
            [getattr(full, name).values[full.lanes.index(l), -4:] for l in short.lanes]
        )
        assert np.array_equal(mine, theirs), name


def test_months_must_end_in_the_month_of_t():
    co = company("demand_limited", 1, True)
    with pytest.raises(ValueError, match="end in T's month"):
        build_snapshot(
            co.store,
            catalog(),
            end_of(co),
            mode="reconstructed",
            months=("2025-01", "2025-02"),
        )


def test_the_module_exposes_its_public_names():
    assert snapshot_builder.build_snapshot is build_snapshot
