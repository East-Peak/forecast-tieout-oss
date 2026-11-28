"""People, heads, requisitions and sourcing counts: the roster side of a Snapshot, from the evidence.

The people system has no history, so every observation is recorded at the first extract that
showed it and is effective at the person's own start (or end) date. A departure shows as a
second observation, effective at the end date, which supersedes the first (`latest`).
Heads are AEs on the roster at each month's last day (or T, in the last month).
"""

from datetime import date, datetime, timedelta

import numpy as np

from ..catalog import Catalog
from ..contract.snapshot import (
    Measure,
    PendingRequisition,
    RosterObservation,
    RosterObservations,
)
from .asof import AsOf
from .lanes import LONG_AGO, hashed_once, make_asof
from .store import Store

SOURCING_METRIC = "opportunities_created"
SOURCING_DIMENSION = "sourcing_person"


def _stamp(day: date) -> str:
    return f"{day.isoformat()}T00:00:00Z"


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def roster_rows(asof: AsOf) -> tuple[RosterObservation, ...]:
    """One observation per person started by T, and a second one for a departure on or before T."""
    rows = asof._rows(
        """SELECT p.person_id, p.role, p.team, p.segment, p.start_date, p.end_date,
                  (SELECT min(planned_start) FROM asof_requisition(?, ?) r WHERE r.person_id = p.person_id),
                  (SELECT min(recorded_at) FROM assertion a WHERE a.entity = 'people' AND a.id = p.person_id
                      AND a.recorded_at <= ?),
                  (SELECT min(recorded_at) FROM assertion a WHERE a.entity = 'people' AND a.id = p.person_id
                      AND a.field = 'end_date' AND a.value IS NOT NULL AND a.recorded_at <= ?)
           FROM asof_person(?, ?) p
           WHERE p.start_date IS NOT NULL AND p.start_date <= ? AND p.role IN ('AE', 'BDR', 'Marketing', 'Manager')
           ORDER BY p.person_id""",
        asof.t,
        asof.k,
        asof.k,
        asof.k,
        asof.t,
        asof.k,
        asof.t,
    )
    out = []
    for pid, role, team, segment, start, end, planned, first, ended in rows:
        planned_text = None if planned is None else planned.isoformat()
        out.append(
            RosterObservation(
                pid,
                role,
                team,
                segment,
                start.isoformat(),
                None,
                planned_text,
                _stamp(start),
                _iso(first),
            )
        )
        if end is not None and end <= asof.t:
            out.append(
                RosterObservation(
                    pid,
                    role,
                    team,
                    segment,
                    start.isoformat(),
                    end.isoformat(),
                    planned_text,
                    _stamp(end),
                    _iso(ended or first),
                )
            )
    return tuple(out)


def build_roster_observations(
    store: Store,
    catalog: Catalog | None,
    as_of: date,
    known_at: datetime | None = None,
    mode: str | None = None,
) -> RosterObservations:
    """Person-level roster observations as of T and K (the catalog is accepted for symmetry)."""
    return RosterObservations(roster_rows(make_asof(store, as_of, known_at, mode)))


def ae_intervals(asof: AsOf) -> list[tuple[str, date, date | None]]:
    """(team, first day, first day after) of every AE assignment interval started by T."""
    return [
        (team, start, until)
        for team, start, until in asof._rows(
            """SELECT team, valid_from, valid_to FROM asof_assignment(?, ?) WHERE role = 'AE' ORDER BY 1, 2""",
            asof.t,
            asof.k,
        )
    ]


def month_end(first: str, i: int, t: date) -> date:
    """Last day of month `i` counted from `first` ("YYYY-MM"), but no later than T."""
    y, m = divmod(int(first[:4]) * 12 + int(first[5:7]) - 1 + i, 12)
    nxt = date(y + (m == 11), (m + 1) % 12 + 1, 1)
    return min(t, nxt - timedelta(days=1))


def heads_by_team(
    asof: AsOf, teams: tuple[str, ...], months: tuple[str, ...]
) -> np.ndarray:
    """AEs on each team's roster on each month's last day (T in the last month)."""
    heads = np.zeros((len(teams), len(months)), dtype=np.int64)
    ix = {t: i for i, t in enumerate(teams)}
    for team, start, until in ae_intervals(asof):
        for j in range(len(months)):
            eom = month_end(months[0], j, asof.t)
            if start <= eom and (until is None or until > eom):
                heads[ix[team], j] += 1
    return heads


def pending_requisitions(asof: AsOf) -> tuple[PendingRequisition, ...]:
    """Every requisition opened by T and not closed by T, whatever its role."""
    rows = asof._rows(
        """SELECT req_id, team, role, planned_start FROM asof_requisition(?, ?)
           WHERE status_at_t = 'open' AND planned_start IS NOT NULL ORDER BY req_id""",
        asof.t,
        asof.k,
    )
    return tuple(
        PendingRequisition(req, team, role, planned.isoformat())
        for req, team, role, planned in rows
    )


def sourcing_persons(asof: AsOf) -> tuple[str, ...]:
    """AEs and BDRs started by T: the people whose sourcing is counted."""
    return tuple(
        r[0]
        for r in asof._rows(
            """SELECT person_id FROM asof_person(?, ?)
               WHERE role IN ('AE', 'BDR') AND start_date IS NOT NULL AND start_date <= ? ORDER BY 1""",
            asof.t,
            asof.k,
            asof.t,
        )
    )


def sourced_by_person(
    store: Store,
    catalog: Catalog,
    asof: AsOf,
    persons: tuple[str, ...],
    months: tuple[str, ...],
) -> Measure:
    """Opportunities each person sourced, by creation month (the catalog's sourcing-person dimension)."""
    from ..query import query

    user = dict(
        asof._rows(
            "SELECT user_id, person_id FROM asof_person(?, ?) WHERE user_id IS NOT NULL",
            asof.t,
            asof.k,
        )
    )
    cells = query(
        store,
        catalog,
        SOURCING_METRIC,
        [SOURCING_DIMENSION, "month"],
        None,
        (LONG_AGO, asof.t),
        asof.t,
        known_at=asof.k,
    )
    pix = {p: i for i, p in enumerate(persons)}
    mix = {m: i for i, m in enumerate(months)}
    values = np.zeros((len(persons), len(months)), dtype=np.int64)
    for c in cells:
        who, month = c.key
        if c.value and user.get(who) in pix and month in mix:
            values[pix[user[who]], mix[month]] += int(c.value)
    return Measure(("person", "month"), values)


def build_sourcing_counts(
    store: Store,
    catalog: Catalog,
    as_of: date,
    known_at: datetime | None = None,
    mode: str | None = None,
    months: tuple[str, ...] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...], Measure]:
    """(persons, months, opportunities each person sourced by creation month) as of T and K.

    `months` default to the first month with a new-business opportunity through T's month, as in the Snapshot.
    """
    from .lanes import month_labels
    from .snapshot_builder import default_first_month

    asof = make_asof(store, as_of, known_at, mode)
    labels = (
        tuple(months)
        if months
        else month_labels(default_first_month(asof), as_of.isoformat()[:7])
    )
    persons = sourcing_persons(asof)
    return (
        persons,
        labels,
        sourced_by_person(store, hashed_once(catalog), asof, persons, labels),
    )
