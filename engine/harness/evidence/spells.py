"""Selling spells: the one reading of a deal's stage evidence that the Snapshot and the deal observations share.

A spell runs from creation (or a reopening) to the observed closing transition (won or lost), or to
the first extract lacking the record (deleted: a censoring outcome, never a loss). A closing, a
reopening or a deletion counts when it was recorded by K and happened by the end of day T.
A restored record starts a new spell, as a reopening does.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime

from .asof import AsOf

OPEN, WON, LOST, DELETED = "open", "won", "lost", "deleted"


@dataclass(frozen=True)
class Spell:
    opp: str
    no: int
    start: datetime
    start_recorded: datetime
    end: (
        datetime | None
    )  # observed time of the closing (or the first extract lacking the record)
    end_recorded: datetime | None
    outcome: str  # open, won, lost or deleted
    close_date: date | None  # the effective CloseDate, for won and lost


def read_spells(asof: AsOf) -> list[Spell]:
    """Every spell of every opportunity known by K that started by T, in (opportunity, spell) order."""
    con, end = asof.store.con, asof.day_end
    deletions: dict[str, list] = {}
    for opp, field, effective, recorded in con.execute(
        """SELECT id, field, effective_at, recorded_at FROM assertion
           WHERE entity = 'Opportunity' AND field IN ('_deleted', '_restored')
             AND recorded_at <= ? AND effective_at <= ? ORDER BY id, effective_at""",
        [asof.k, end],
    ).fetchall():
        deletions.setdefault(opp, []).append((field, effective, recorded))
    raw: dict[str, list] = {}
    for row in con.execute(
        """SELECT opportunity_id, start_at, start_recorded_at, is_closed, final_stage, closed_at, closed_rec, close_date
           FROM spells_core(?) ORDER BY opportunity_id, spell_no""",
        [asof.k],
    ).fetchall():
        if row[1] <= end:
            raw.setdefault(row[0], []).append(row[1:])
    out: list[Spell] = []
    for opp, spells in raw.items():
        events = deletions.get(opp, [])
        built: list[Spell] = []
        for (
            start,
            start_rec,
            is_closed,
            final,
            closed_at,
            closed_rec,
            close_date,
        ) in spells:
            closed = bool(is_closed) and closed_at <= end
            stop = closed_at if closed else None
            for i, (kind, deleted_at, deleted_rec) in enumerate(events):
                if (
                    kind != "_deleted"
                    or deleted_at < start
                    or (stop and deleted_at >= stop)
                ):
                    continue
                built.append(
                    Spell(
                        opp, 0, start, start_rec, deleted_at, deleted_rec, DELETED, None
                    )
                )
                restored = next(
                    (e for e in events[i + 1 :] if e[0] == "_restored"), None
                )
                if restored is None:
                    start = None
                    break
                start, start_rec = restored[1], restored[2]
            if start is None:
                continue
            outcome = OPEN if not closed else WON if final == "Closed Won" else LOST
            built.append(
                Spell(
                    opp, 0, start, start_rec,
                    closed_at if closed else None, closed_rec if closed else None,
                    outcome, close_date if closed else None,
                )
            )  # fmt: skip
        out += [replace(s, no=n) for n, s in enumerate(built, 1)]
    return out
