"""Lanes and governed monthly series: the catalog's model grain read through `query()`.

A lane is a cell of the catalog's `model_grain` (segment x source leaf, say). The catalog
decides which lane a lead or an opportunity is in, with its attribute-time rules (`at_creation`
keeps a deal in the lane it had when it was created, whatever the account becomes later); this
module only asks. Nothing here reads raw rows.
"""

from dataclasses import dataclass, fields
from datetime import date, datetime
from functools import cached_property

import numpy as np

from ..catalog import Catalog
from ..contract.keys import RECONSTRUCTED, lane_key
from ..query import query, records
from .asof import AsOf

LONG_AGO = date(1900, 1, 1)


class _HashedOnce(Catalog):
    """A catalog whose content hash is computed once: every cell of a query pins it, and the
    plain property re-hashes the whole catalog (about 3 ms) for each cell."""

    @cached_property
    def content_hash(self) -> str:  # type: ignore[override]
        return Catalog.content_hash.fget(self)


def hashed_once(catalog: Catalog) -> Catalog:
    """The same catalog (same fields, same hash) that a query can pin cheaply."""
    if isinstance(catalog, _HashedOnce):
        return catalog
    return _HashedOnce(**{f.name: getattr(catalog, f.name) for f in fields(catalog)})


@dataclass(frozen=True)
class MetricNames:
    """The governed metrics a Snapshot's lane-by-month measures are read from."""

    leads: str = "leads_created"
    mqls: str = "mqls"
    opportunities: str = "opportunities_created"
    bookings: str = "bookings"


def make_asof(
    store, t: date, known_at: datetime | None = None, mode: str | None = None
) -> AsOf:
    if known_at is not None and mode is not None:
        raise ValueError("give known_at or mode, not both")
    if known_at is not None:
        return AsOf(store, t, known_at)
    return AsOf.at(store, t, mode or RECONSTRUCTED)


def lane_from(catalog: Catalog, key: tuple) -> str:
    return lane_key(dict(zip(catalog.model_grain, key, strict=True)))


def record_lanes(store, catalog: Catalog, asof: AsOf, metric: str) -> dict[str, str]:
    """Lane key of every record the metric counts (to T, as known by K), by the catalog's rules."""
    cells = query(
        store,
        catalog,
        metric,
        list(catalog.model_grain),
        None,
        (LONG_AGO, asof.t),
        asof.t,
        known_at=asof.k,
    )
    found: dict[str, str] = {}
    for cell in cells:
        if cell.value:
            lane = lane_from(catalog, cell.key)
            for row in records(store, catalog, cell):
                found[row.id] = lane
    return found


@dataclass
class Series:
    """One governed measure on (lane, month): values, a missing mask and its bound."""

    values: dict[tuple[str, str], int]
    missing: set[tuple[str, str]]
    bound: str


def monthly_series(
    store, catalog: Catalog, asof: AsOf, metric: str, start: date
) -> Series:
    """The metric by lane and month from `start` to T: one query, grouped by the grain and month."""
    cells = query(
        store,
        catalog,
        metric,
        [*catalog.model_grain, "month"],
        None,
        (start, asof.t),
        asof.t,
        known_at=asof.k,
    )
    values, missing, bound = {}, set(), "exact"
    for cell in cells:
        at = (lane_from(catalog, cell.key[:-1]), cell.key[-1])
        if cell.applicability == "not_applicable":
            continue  # no business meaning here (an MQL count for outbound demand): nothing to count
        if cell.value is None:
            missing.add(at)
        else:
            values[at] = int(cell.value)
        if cell.contract.bound == "lower_bound":
            bound = "lower_bound"
    return Series(values, missing, bound)


def lane_order(catalog: Catalog, lanes) -> list[str]:
    """Lanes in the catalog's member order, dimension by dimension."""
    position = []
    for name in catalog.model_grain:
        dim = catalog.dimensions[name]
        position.append({m: i for i, m in enumerate(dim.members)})

    def key(lane: str):
        members = dict(part.split("=", 1) for part in lane.split(";"))
        return tuple(
            position[i].get(members[name], len(position[i]))
            for i, name in enumerate(catalog.model_grain)
        ) + (lane,)

    return sorted(lanes, key=key)


def month_labels(first: str, last: str) -> tuple[str, ...]:
    """Consecutive "YYYY-MM" labels from `first` to `last`."""
    y, m = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out = []
    while (y, m) <= (ly, lm):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return tuple(out)


def month_index(first: str):
    """A function from a date or ISO text to its month's index counted from `first`."""
    base = int(first[:4]) * 12 + int(first[5:7]) - 1

    def index(day) -> int:
        if isinstance(day, str):
            return int(day[:4]) * 12 + int(day[5:7]) - 1 - base
        return day.year * 12 + day.month - 1 - base

    return index


def grid(series: Series, lanes: dict[str, int], months: dict[str, int]):
    """(values, missing) arrays of a series on the snapshot's lanes and months."""
    values = np.zeros((len(lanes), len(months)), dtype=np.int64)
    missing = np.zeros(values.shape, dtype=bool)
    for (lane, month), v in series.values.items():
        if lane in lanes and month in months:
            values[lanes[lane], months[month]] = v
    for lane, month in series.missing:
        if lane in lanes and month in months:
            missing[lanes[lane], months[month]] = True
    return values, missing
