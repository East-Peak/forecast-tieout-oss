"""The Overview and Pipeline pages' engine data: the `history` block and the per-deal forecast of the screen document.

Everything here is reconstructed from the record at the as-of date: one knowledge date (the document's), by business
date. No "as known then" view is built, so a late-entered win changes a past week the way it changes a past month in
the Funnel, and the two stay tied. Scope is new-business opportunities throughout.

`history_block` is pure, from deals already read (`Deal`, `Latest`) to the block; `load_history_sources` is the thin
layer that reads them once from the evidence store. Definitional choices, each stated so a reader can hold the figures to them:

- Weeks run Monday to Sunday and are clipped to the window, so the first and the last may be short. A week is named by
  its last day. Activity is kept by day and every week and month is a sum of days, so months reconcile exactly.
- Admissions are the Funnel's "opportunities created" rule: the opportunities of its records, on the day each was counted
  (its demand episode's admission day when the leads read exactly, else its CRM creation day). Their dollars are the
  amount on record on that day, as known at the as-of date; a deal with no amount that day is counted apart.
- Won and lost deals are the Funnel's rule: a new-business opportunity whose latest stage is Closed Won (or Closed Lost),
  by effective close date, in the window. Bookings are the sum of the won deals' amounts; a won deal with no amount is in
  the count, outside the dollars, and counted apart. Lost dollars are the lost deals' last recorded amounts.
- Commercially open on a day: created by then, not closed by its effective close date (a closing's close date is its
  day), not deleted; reopening and restoring start it again. The balance is read at the end of the day: count of such
  deals and the face value of the known amounts on record that day. Deals without an amount, and deals with no known
  model lane that day, stay in the count and are named (`without_amount`, `without_lane`, with the lane-less face value).
- The quarter bridge is an endpoint balance bridge, not gross activity. Its population on a day is the commercially open
  deals whose CRM close date that day falls in the quarter. Its window is from the end of the day before the first day of
  the current fiscal quarter to the as-of date, for the current and the next quarter alike (the next quarter has not begun:
  what changed in it is how its pipeline moved since the current quarter began). A deal's whole change in face value
  (a deal with no amount counts as zero, and is listed beside the bridge) goes to exactly one cause, taken from the deal's
  state at the two ends, in this order of precedence: new (it did not exist at the start); won, lost (it left the
  population by closing; a deletion still in force takes precedence as deleted); close date moved out (still open, with a
  known date outside the quarter); close date moved in (it was open with a known date outside the quarter at the start);
  amount first recorded or no longer recorded (in the population at both ends, the amount unknown at one end and known at
  the other); amount increased or decreased (in the population at both ends, known at both); reopened (it was closed at the start); deleted or restored; close date became known or unknown. A deal that arrives and leaves
  inside the window changes nothing and appears nowhere, as an endpoint bridge must. A change no rule explains is
  reported as `unexplained`, never folded into another cause; the document check requires it to be zero. Won and lost are
  valued at the amount on record at the opening date, not at booked dollars. The deals of a close date move whose amount
  also differed between the two ends are counted beside the move (`amount_differs`, outside the bridge arithmetic).
- The per-deal forecast (`deal_forecast_block`) exports, for every deal open at the as-of date in the forecast's open book, the
  expectation run's monthly win chance and expected cents on its current selling spell and on the path where it is lost,
  reopens and wins, with the basis of the curve it follows (`cell` or `creation`) and whether the lane's size stood in for
  a missing amount. A deal with no curve is listed `unsupported` and carries no arrays: that is not a forecast of a loss.
  Deals the book leaves out for lack of a known lane are not in it (the document counts them as open_deals_without_known_lane).
- Balances in the block are of every commercially open deal, not of the forecast's open book: the book drops deals that
  have no known lane, and these are counted apart here.
"""

import bisect
import calendar
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import numpy as np

from engine.harness.evidence import load
from engine.harness.evidence.lanes import make_asof

BASIS = "rebuilt from the record as known on the as-of date, with each event placed on its business date"
SCOPE = "new-business"
FISCAL_YEAR_START_MONTH = 2
OPENING = {
    "admission": "open",
    "reopened": "open",
    "win": "won",
    "loss": "lost",
    "deleted": "deleted",
}
SERIES = {
    "admissions": "Opportunities created, by the Funnel's rule: counted on the day each was admitted. Dollars are the amount on record that day",
    "won": "Deals closed won, by effective close date. Dollars are bookings, the amounts of the won deals",
    "lost": "Deals closed lost, by effective close date. Dollars are the last recorded amounts of the lost deals",
    "bookings": "New-business bookings: the amounts of the won deals. A won deal with no amount is counted as won and also counted separately as won without an amount",
}
ACTIVITY_BASIS = (
    "won and lost follow each deal's latest recorded outcome and its effective close date. A deal that is "
    "reopened afterwards is not counted as lost in the earlier week, although the open balances carry that transition. This is "
    "the Funnel's rule, so the weeks tie to the Funnel"
)
COUNTED = ("admissions", "won", "lost")
CAUSES = (
    "new", "won", "lost", "close_date_out", "close_date_in", "amount_first_recorded", "amount_no_longer_recorded",
    "amount_increased", "amount_decreased", "reopened", "deleted_or_restored", "close_date_known_or_unknown",
)  # fmt: skip
CAUSE_LABELS = {
    "new": "New deals",
    "won": "Won",
    "lost": "Lost",
    "close_date_out": "Close date moved out of the quarter",
    "close_date_in": "Close date moved into the quarter",
    "amount_first_recorded": "Amount first recorded",
    "amount_no_longer_recorded": "Amount no longer recorded",
    "amount_increased": "Amount increased",
    "amount_decreased": "Amount decreased",
    "reopened": "Reopened",
    "deleted_or_restored": "Deleted or restored",
    "close_date_known_or_unknown": "Close date became known or unknown",
}
UNEXPLAINED = "unexplained"
MOVES = (
    "close_date_out",
    "close_date_in",
)  # their deals' amount changes are disclosed beside them
BRIDGE_BASIS = (
    "a change in the balance of open face value with a CRM close date in the quarter, between two dates. It is net change, "
    "not gross activity. Each deal's whole change in open face value goes to one cause, based on its state at both ends, "
    "in this order: new, won, lost, close date moved out, close date moved in, amount first recorded, amount no "
    "longer recorded, amount increased, amount decreased, reopened, deleted or restored, close date became known or unknown. "
    "A deletion still in force takes precedence over won and lost. Won and lost are opening deals that closed, "
    "valued at the amount on record at the opening date rather than booked dollars. The weekly bookings are the won deals' amounts "
    "at their close. A deal that both moved quarter and changed amount shows its whole change under the move. The deals of a "
    "move whose amount differed between the two ends are counted beside it, outside the bridge arithmetic. "
    "Increases and decreases are changes between two known amounts"
)


class Latest(NamedTuple):
    """A new-business opportunity as the record stands at the as-of date: the Funnel's reading of won, lost and bookings."""

    opp: str
    stage: str
    close_date: date | None
    amount_cents: int | None


@dataclass(frozen=True)
class Deal:
    """One opportunity's history by business day. `events` are the facts that change the commercial open stock, in order
    (admission, reopened, win, loss, deleted); `points` the changes of amount and close date (day, cents, close date),
    each holding until the next; `lane_intervals` the (first day, day after the last or None) runs in which the deal's lane
    was one the model covers (empty: never)."""

    id: str
    events: tuple
    points: tuple
    lane_intervals: tuple
    lane: str | None = (
        None  # the deal's latest lane as the record names it, for the index of deals behind the figures
    )

    def status_on(self, day: date) -> str | None:
        """open, won, lost or deleted at the end of `day`; None before the deal existed."""
        last = None
        for when, kind in self.events:
            if when > day:
                break
            last = kind
        return OPENING[last] if last else None

    def _point(self, day: date):
        i = bisect.bisect_right([p[0] for p in self.points], day)
        return self.points[i - 1] if i else None

    def amount_on(self, day: date) -> int | None:
        p = self._point(day)
        return p[1] if p else None

    def close_on(self, day: date) -> date | None:
        p = self._point(day)
        return p[2] if p else None

    def lane_known_on(self, day: date) -> bool:
        return any(a <= day and (b is None or day < b) for a, b in self.lane_intervals)


@dataclass
class Daily:
    """The activity series, one entry per day from `start`."""

    start: date
    admissions: list
    admissions_cents: list
    admissions_without_amount: list
    won: list
    won_cents: list
    won_without_amount: list
    lost: list
    lost_cents: list
    lost_without_amount: list
    ids: dict = dataclass_field(
        default_factory=dict
    )  # series -> day offset -> [(opportunity, cents or None)], kept with the counts


FIELDS = tuple(f for f in Daily.__dataclass_fields__ if f not in ("start", "ids"))
LISTED = {
    "admissions": "admissions",
    "won": "won",
    "lost": "lost",
}  # the series whose deals a week lists


# ---- calendars -----------------------------------------------------------------------------------


def weeks(start: date, end: date) -> list[tuple[date, date]]:
    """Monday-to-Sunday weeks clipped to [start, end]: every day in exactly one."""
    out, day = [], start
    while day <= end:
        stop = min(day + timedelta(days=6 - day.weekday()), end)
        out.append((day, stop))
        day = stop + timedelta(days=1)
    return out


def months(start: date, end: date) -> list[tuple[str, date, date]]:
    """(label, first day, last day) of each calendar month touched by [start, end], clipped to it."""
    out, day = [], start
    while day <= end:
        last = date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])
        out.append((f"{day.year}-{day.month:02d}", day, min(last, end)))
        day = last + timedelta(days=1)
    return out


def _quarter(day: date) -> tuple[str, date, date]:
    """The fiscal quarter holding `day`: its label (the fiscal year named by the calendar year it starts in), first and last day."""
    offset = (day.month - FISCAL_YEAR_START_MONTH) % 12
    year, month = divmod(day.year * 12 + day.month - 1 - offset % 3, 12)
    end_year, end_month = divmod(year * 12 + month + 2, 12)
    fiscal = day.year if day.month >= FISCAL_YEAR_START_MONTH else day.year - 1
    last = date(
        end_year, end_month + 1, calendar.monthrange(end_year, end_month + 1)[1]
    )
    return f"FY{fiscal} Q{offset // 3 + 1}", date(year, month + 1, 1), last


def quarters(as_of: date) -> list[tuple[str, date, date]]:
    """The fiscal quarter of the as-of date and the next one, as (label, first day, last day)."""
    current = _quarter(as_of)
    return [current, _quarter(current[2] + timedelta(days=1))]


# ---- weekly activity -----------------------------------------------------------------------------


def daily_activity(admitted: dict, rows, deals: dict, start: date, end: date) -> Daily:
    """The activity series by day over [start, end]. `admitted` maps an opportunity to the day the Funnel counts it
    admitted; `rows` are the `Latest` rows; `deals` give the amount on record on the admission day."""
    n = (end - start).days + 1
    d = Daily(start, *([0] * n for _ in FIELDS))
    d.ids = {series: defaultdict(list) for series in LISTED}
    for opp, day in admitted.items():
        if not start <= day <= end:
            continue
        i = (day - start).days
        amount = deals[opp].amount_on(day) if opp in deals else None
        d.admissions[i] += 1
        d.admissions_cents[i] += amount or 0
        d.admissions_without_amount[i] += amount is None
        d.ids["admissions"][i].append((opp, amount))
    for r in rows:
        if r.close_date is None or not start <= r.close_date <= end:
            continue
        side = {"Closed Won": "won", "Closed Lost": "lost"}.get(r.stage)
        if side is None:
            continue
        i = (r.close_date - start).days
        getattr(d, side)[i] += 1
        getattr(d, f"{side}_cents")[i] += r.amount_cents or 0
        getattr(d, f"{side}_without_amount")[i] += r.amount_cents is None
        d.ids[side][i].append((r.opp, r.amount_cents))
    return d


def _listed(pairs, key) -> list[dict]:
    """(deal, cents) pairs as rows, largest first (a deal with no amount last), then by id."""
    return [{"id": i, "cents": c} for i, c in sorted(pairs, key=key)]


def rollup(daily: Daily, spans, deals: bool = False) -> list[dict]:
    """Each (first day, last day) span as the sum of its days; with `deals`, also the deals behind its admissions, wins and
    losses, taken from the same days (`cents` is the amount the day's figure counted, null where it counted none)."""
    out = []
    for a, b in spans:
        i, j = (a - daily.start).days, (b - daily.start).days + 1
        row = {"start": a.isoformat(), "end": b.isoformat(), "days": j - i,
               **{f: sum(getattr(daily, f)[i:j]) for f in FIELDS}}  # fmt: skip
        if deals:
            row["deals"] = {
                series: _listed((p for k in range(i, j) for p in daily.ids[series].get(k, ())), lambda p: (-(p[1] or 0), p[1] is None, p[0]))
                for series in LISTED
            }  # fmt: skip
        out.append(row)
    return out


# ---- the open balance ----------------------------------------------------------------------------


def _selected(deal: Deal, day: date, quarter) -> bool:
    """Commercially open on `day` and, when a quarter is given, with a CRM close date in it."""
    if deal.status_on(day) != "open":
        return False
    if quarter is None:
        return True
    close = deal.close_on(day)
    return close is not None and quarter[0] <= close <= quarter[1]


def open_balance(
    deals: dict,
    day: date,
    quarter: tuple[date, date] | None = None,
    name_lane_less: bool = False,
) -> dict:
    """The commercially open deals at the end of `day`: their count and the face value of the known amounts, with the
    deals that have no amount and the deals with no known lane on that day counted apart (they stay in the count); with
    `name_lane_less`, the ids of the latter too (`without_lane_ids`, sorted)."""
    count = cents = no_amount = no_lane = no_lane_cents = 0
    lane_less = []
    for deal in deals.values():
        if not _selected(deal, day, quarter):
            continue
        amount = deal.amount_on(day)
        count += 1
        cents += amount or 0
        no_amount += amount is None
        if not deal.lane_known_on(day):
            no_lane += 1
            no_lane_cents += amount or 0
            lane_less.append(deal.id)
    return {"date": day.isoformat(), "count": count, "face_cents": cents, "without_amount": no_amount,
            "without_lane": no_lane, "without_lane_face_cents": no_lane_cents,
            **({"without_lane_ids": sorted(lane_less)} if name_lane_less else {})}  # fmt: skip


# ---- the quarter bridge --------------------------------------------------------------------------


def _cause(deal: Deal, opening: date, closing: date, quarter) -> str | None:
    """The one cause of a deal's change between the two ends (see the module's precedence), None when it has none."""
    before, after = _selected(deal, opening, quarter), _selected(deal, closing, quarter)
    start, end = deal.status_on(opening), deal.status_on(closing)
    if before and after:
        a, b = deal.amount_on(opening), deal.amount_on(closing)
        if a is None or b is None:
            return (
                None
                if a is b
                else "amount_first_recorded"
                if a is None
                else "amount_no_longer_recorded"
            )
        return "amount_increased" if b > a else "amount_decreased" if b < a else None
    if after:
        if start is None:
            return "new"
        if start in ("won", "lost"):
            return "reopened"
        if start == "deleted":
            return "deleted_or_restored"
        return (
            "close_date_known_or_unknown"
            if deal.close_on(opening) is None
            else "close_date_in"
        )
    if before:
        if end == "deleted":
            return "deleted_or_restored"
        if end in ("won", "lost"):
            return end
        if end == "open":
            return (
                "close_date_known_or_unknown"
                if deal.close_on(closing) is None
                else "close_date_out"
            )
        return UNEXPLAINED
    return None


def _faces(pairs) -> list[dict]:
    return [
        {"id": i, "face_cents": c}
        for i, c in sorted(pairs, key=lambda p: (-p[1], p[0]))
    ]


def quarter_bridge(
    deals: dict, quarter: tuple[date, date], start: date, end: date
) -> dict:
    """The change in the open face value with a CRM close date in `quarter`, from the end of the day before `start` to
    the end of `end`, split by the one cause of each deal's change. Money only: a deal with no amount is listed beside."""
    opening = start - timedelta(days=1)
    found = {c: [0, 0] for c in (*CAUSES, UNEXPLAINED)}
    behind = {
        c: [] for c in found
    }  # each cause's deals with their signed cents, from the same pass as the counts
    held = {
        "opening": [],
        "closing": [],
    }  # the priced deals at each end with their face value
    ends = {
        "opening": [0, 0, 0],
        "closing": [0, 0, 0],
    }  # deals with an amount, deals without, cents
    unpriced = []
    differs = {
        c: [0, 0] for c in MOVES
    }  # deals whose own amount differed between the ends, and their net change
    for deal in deals.values():
        cents = {}
        for name, day in (("opening", opening), ("closing", end)):
            cents[name] = 0
            if _selected(deal, day, quarter):
                amount = deal.amount_on(day)
                ends[name][amount is None] += 1
                ends[name][2] += amount or 0
                cents[name] = amount or 0
                if amount is not None:
                    held[name].append((deal.id, amount))
                if name == "closing" and amount is None:
                    unpriced.append(deal.id)
        if cents["opening"] != cents["closing"]:
            cause = _cause(deal, opening, end, quarter) or UNEXPLAINED
            found[cause][0] += 1
            found[cause][1] += cents["closing"] - cents["opening"]
            behind[cause].append((deal.id, cents["closing"] - cents["opening"]))
            if cause in MOVES and deal.amount_on(opening) != deal.amount_on(end):
                differs[cause][0] += 1
                differs[cause][1] += (deal.amount_on(end) or 0) - (
                    deal.amount_on(opening) or 0
                )
    (first, no_first, opening_cents), (last, no_last, closing_cents) = (
        ends["opening"],
        ends["closing"],
    )
    moved = sum(v[1] for v in found.values())
    by_change = lambda p: (-abs(p[1]), p[0])
    return {
        "window": {"opening_date": opening.isoformat(), "closing_date": end.isoformat()},
        "opening": {"count": first, "face_cents": opening_cents, "items": _faces(held["opening"])},
        "closing": {"count": last, "face_cents": closing_cents, "items": _faces(held["closing"])},
        "causes": [{"cause": c, "label": CAUSE_LABELS[c], "deals": found[c][0], "cents": found[c][1],
                    **({"amount_differs": {"deals": differs[c][0], "cents": differs[c][1]}} if c in MOVES else {}),
                    "items": _listed(behind[c], by_change)}
                   for c in CAUSES if found[c][0]],
        "unexplained": {"deals": found[UNEXPLAINED][0], "cents": found[UNEXPLAINED][1], "items": _listed(behind[UNEXPLAINED], by_change)},
        "residual_cents": opening_cents + moved - closing_cents,
        "closes": opening_cents + moved == closing_cents,
        "without_amount": {"opening": no_first, "closing": no_last, "deals": sorted(unpriced)},
    }  # fmt: skip


DEAL_INDEX_BASIS = (
    "the deals named in the weekly lists and the bridge lists that the deals block has no row for, "
    "as the record stands at the as-of date. Status is the commercial status (open, won, lost or deleted) under the rule that "
    "gives the counts, not the latest recorded CRM stage. A closing counts only on its effective close date, so a deal recorded "
    "Closed Won or Closed Lost with no close date, or with one after the as-of date, is open. Close date is the CRM close date "
    "as known at the as-of date (the effective close for a won or lost deal) and amount is the latest amount on record. "
    "Segment and source are governed attribution from the deal observations, which may be as of the deal's creation. "
    "Null means unknown or outside the model's coverage (a segment and source outside the model's axis is not carried), not that the record "
    "names none. A deal in a list is in this index or in the deals block, never both. Its amount in a list is the figure that "
    "list's own total counted"
)
EVIDENCE_OPEN_BASIS = (
    "a second, independent count of the same week ends, using a separate open-deal query and its own reading of amounts, over the same "
    "population: the new-business opportunities of this block. It gives the count and the face value of the known amounts on record"
)


def _evidence_part(weeks_read) -> dict:
    return (
        {}
        if weeks_read is None
        else {"evidence_weeks": weeks_read, "evidence_basis": EVIDENCE_OPEN_BASIS}
    )


# ---- the block -----------------------------------------------------------------------------------


def _referenced(weeks_rows, bridges) -> set:
    ids = {i["id"] for w in weeks_rows for lists in w["deals"].values() for i in lists}
    for item in bridges:
        b = item["bridge"]
        ids |= {
            i["id"]
            for c in (*b["causes"], b["unexplained"], b["opening"], b["closing"])
            for i in c["items"]
        }
    return ids


STATUS_OF_STAGE = {"Closed Won": "won", "Closed Lost": "lost"}


def deal_index(ids, deals: dict, latest_rows, as_of: date, segment=None) -> list[dict]:
    """One row for each of `ids`, the minimum a drawer row needs, as the record stands at the as-of date: the document's
    own names (`segment`, `source_lane`, `created`, `amount_cents`), the latest `status` (open, won, lost or deleted) and the
    CRM `close_date` (the effective close for a won or lost deal). The lane is null where the record names none. A deal with no
    history of its own is described by its latest row alone."""
    rows = {r.opp: r for r in latest_rows}
    out = []
    for i in sorted(ids):
        deal, row = deals.get(i), rows.get(i)
        lane = deal.lane if deal else None
        close = deal.close_on(as_of) if deal else row.close_date if row else None
        out.append({
            "id": i,
            "segment": segment(lane) if lane and segment else None,
            "source_lane": lane,
            "status": deal.status_on(as_of) if deal else STATUS_OF_STAGE.get(row.stage, "open") if row else None,
            "created": min(d for d, _ in deal.events).isoformat() if deal and deal.events else None,
            "close_date": close.isoformat() if close else None,
            "amount_cents": deal.amount_on(as_of) if deal else row.amount_cents if row else None,
        })  # fmt: skip
    return out


def close_dates(deals: dict, as_of: date) -> dict:
    """Each deal's CRM close date as known at the end of `as_of` (ISO, or None where none is known)."""
    return {
        i: (d.close_on(as_of).isoformat() if d.close_on(as_of) else None)
        for i, d in deals.items()
    }


def history_block(
    sources: dict, start: date, as_of: date, described=(), segment=None
) -> dict:
    """The history block from `sources`: `deals` (id -> Deal), `admitted` (opportunity -> counted day) and `latest`
    (the `Latest` rows). Pure: nothing is read or estimated here. `described` are the deals the document already has rows
    for (the index leaves them out: a list names such a deal by its id alone); `segment` turns a lane into the document's
    segment name."""
    deals, daily = (
        sources["deals"],
        daily_activity(
            sources["admitted"], sources["latest"], sources["deals"], start, as_of
        ),
    )
    spans = weeks(start, as_of)
    weekly = rollup(daily, spans, deals=True)
    current, upcoming = quarters(as_of)
    window_start = current[1]
    bridges = []
    for label, first, last in (current, upcoming):
        bridge = quarter_bridge(deals, (first, last), window_start, as_of)
        bridges.append({
            "quarter": {"label": label, "start": first.isoformat(), "end": last.isoformat()},
            "bridge": bridge,
            "population": {"opening": open_balance(deals, window_start - timedelta(days=1), (first, last)),
                           "closing": open_balance(deals, as_of, (first, last), name_lane_less=True)},
        })  # fmt: skip
    return {
        "basis": BASIS,
        "scope": SCOPE,
        "window": {"start": start.isoformat(), "as_of": as_of.isoformat()},
        "week_rule": "Monday to Sunday, clipped to the window, each named by its last day",
        "series": SERIES,
        "activity_basis": ACTIVITY_BASIS,
        "daily": {"start": start.isoformat(), **{f: list(getattr(daily, f)) for f in FIELDS}},
        "weeks": weekly,
        "monthly": [{"month": label, **row} for (label, a, b), row in zip(months(start, as_of), rollup(daily, [(a, b) for _, a, b in months(start, as_of)]), strict=True)],
        "open_balance": {
            "weeks": [open_balance(deals, b) for _, b in spans],
            "as_of": open_balance(deals, as_of),
            "basis": "every commercially open new-business deal at the end of the day. The forecast's open deals leave out the deals counted here as having no known segment and source",
            **_evidence_part(sources.get("evidence_open")),
        },
        "bridges": bridges,
        "bridge_basis": BRIDGE_BASIS,
        "bridge_precedence": list(CAUSES),
        "deal_index_basis": DEAL_INDEX_BASIS,
        "deal_index": deal_index(_referenced(weekly, bridges) - set(described), deals, sources["latest"], as_of, segment),
    }  # fmt: skip


# ---- the per-deal forecast -----------------------------------------------------------------------

CURVE_BASES = {
    "cell": "the win incidence of deals at the same stage and age, continued past the evidence along the creation curve of the deal's segment and source",
    "creation": "the creation curve of the deal's segment and source, conditioned on the deal's age, because too little evidence exists at the deal's own stage and age",
}
NO_CURVE = "no incidence curve reaches this deal's age or segment and source. The deal is carried as unresolved and books nothing. It is not a predicted loss"
FORECAST_BASIS = (
    "the forecast's chance that each open deal wins in each month, and the cents that books. The cents are the chance times the amount "
    "the engine books: the recorded amount at the booked-to-recorded ratio of the deal's segment and source, or that segment and source's expected deal size where none is recorded. "
    "The reopen figures are the chance that the deal is lost, reopens and then wins. The two add to the forecast's open-deal bookings"
)
PROBABILITY_PLACES = 6


def _cents(dollars) -> list[int]:
    return [int(x) for x in np.rint(np.asarray(dollars) * 100)]


def _chance(values) -> list[float]:
    return [round(float(x), PROBABILITY_PLACES) for x in values]


OPEN_BOOK_BASIS = (
    "the forecast's own open-deal bookings by month, in cents, summed over all segments and sources and split into "
    "the current sales attempt and the path where the deal is lost, reopens and wins"
)
OPEN_BOOK_TOLERANCE = (
    "half a cent for each supported deal, because each deal's month is rounded to a whole cent, plus one cent for the forecast's own "
    "figure, rounded once, in each month"
)


def open_book_months(run) -> dict | None:
    """The run's open-deal bookings by month in whole cents, summed over its lanes: the current spell (`bookings_open` less
    the part from deals lost in the run that reopen and win) and that reopening part. None when the run has none or a
    figure is not a number: there is nothing to tie to."""
    total, reopen = (
        getattr(run, "bookings_open", None),
        getattr(run, "bookings_reopen_of_open", None),
    )
    if total is None or reopen is None:
        return None
    total, reopen = np.asarray(total, dtype=float), np.asarray(reopen, dtype=float)
    if not (np.isfinite(total).all() and np.isfinite(reopen).all()):
        return None
    return {
        "current_cents": _cents((total - reopen).sum(axis=0)),
        "reopen_cents": _cents(reopen.sum(axis=0)),
    }


def deal_forecast_block(expectation, months, open_book: dict | None = None) -> dict:
    """The monthly win chance and expected cents of every open deal in the expectation run, in the book's order. A deal the
    model has no curve for is listed `unsupported` with a reason and no arrays. `months` labels the run's periods;
    `open_book` (`open_book_months`) is the run's own figure for the same cents, published beside them for the tie."""
    if expectation is None:
        return {
            "status": "unavailable",
            "reason": "the forecast kept no per-deal expectation",
        }
    deals = []
    for j, deal_id in enumerate(expectation.deal_id):
        source = expectation.curve_source[j]
        row = {"id": deal_id, "amount_imputed": bool(expectation.amount_imputed[j])}
        if source not in CURVE_BASES:
            deals.append(
                {**row, "status": "unsupported", "basis": None, "reason": NO_CURVE}
            )
            continue
        row |= {"status": "supported", "basis": source, "win_probability": _chance(expectation.win_prob[j]),
                "expected_cents": _cents(expectation.expected_bookings[j])}  # fmt: skip
        if expectation.win_prob_after_reopen[j].any():
            row |= {"reopen_win_probability": _chance(expectation.win_prob_after_reopen[j]),
                    "reopen_expected_cents": _cents(expectation.expected_bookings_after_reopen[j])}  # fmt: skip
        deals.append(row)
    supported = sum(d["status"] == "supported" for d in deals)
    return {
        "basis": FORECAST_BASIS,
        "bases": CURVE_BASES,
        "months": list(months),
        "counts": {
            "deals": len(deals),
            "supported": supported,
            "unsupported": len(deals) - supported,
            "amount_imputed": sum(d["amount_imputed"] for d in deals),
        },
        **(
            {
                "open_book": {
                    **open_book,
                    "basis": OPEN_BOOK_BASIS,
                    "tolerance": OPEN_BOOK_TOLERANCE,
                }
            }
            if open_book
            else {}
        ),
        "deals": deals,
    }


# ---- reading the sources -------------------------------------------------------------------------


def extract_folders(root, when: date) -> list[Path]:
    """The system folders of every extract made on or before `when`, found from the extract manifests under
    `<root>/extracts`. Nothing else under the company's folder is listed or read."""
    found = []
    for manifest in sorted((Path(root) / "extracts").glob("*/*/manifest.json")):
        if (
            date.fromisoformat(json.loads(manifest.read_text())["extracted_at"][:10])
            <= when
        ):
            found.append(manifest.parent)
    return found


def index_deals(
    events, points, lane_coverage: dict, lanes: dict | None = None
) -> list[Deal]:
    """`Deal`s from the flat rows: `events` are (opportunity, day, kind) in the order they happened, `points` are
    (opportunity, day, amount cents, close date) in order, `lane_coverage` maps an opportunity to its covered-lane intervals,
    `lanes` an opportunity to its latest lane name."""
    by_events, by_points = defaultdict(list), defaultdict(list)
    for opp, day, kind in events:
        by_events[opp].append((day, kind))
    for opp, day, cents, close in points:
        by_points[opp].append((day, cents, close))
    return [
        Deal(opp, tuple(sorted(by_events[opp], key=lambda e: e[0])), tuple(sorted(by_points[opp], key=lambda p: p[0])), lane_coverage.get(opp, ()), (lanes or {}).get(opp))
        for opp in by_events
    ]  # fmt: skip


def read_sources(
    store,
    as_of: date,
    known_at: datetime,
    lane_coverage: dict,
    lanes: dict | None = None,
) -> dict:
    """The deals and the latest rows of the new-business opportunities, read once from the evidence store as of `as_of`
    and the knowledge instant `known_at` (the one knowledge date of the document)."""
    asof = make_asof(store, as_of, known_at)
    rows = asof._rows("SELECT opportunity_id, stage, close_date, amount_cents FROM asof_opportunity(?, ?) WHERE type = 'New Business'", asof.t, asof.k)  # fmt: skip
    ids = [r[0] for r in rows]
    events = asof._rows(
        """SELECT opportunity_id, business_date, event FROM asof_opportunity_flow(?, ?)
           WHERE delta <> 0 AND list_contains(?, opportunity_id) ORDER BY opportunity_id, business_date, observed_at""",
        asof.t, asof.k, ids,
    )  # fmt: skip
    points = asof._rows(
        """SELECT opportunity_id, CAST(valid_from AS DATE), amount_cents, close_date FROM asof_opportunity_state(?, ?)
           WHERE list_contains(?, opportunity_id) ORDER BY opportunity_id, valid_from""",
        asof.t, asof.k, ids,
    )  # fmt: skip
    return {
        "latest": [Latest(opp, stage, close, None if cents is None else int(cents)) for opp, stage, close, cents in rows],
        "deals": {d.id: d for d in index_deals(events, points, lane_coverage, lanes)},
    }  # fmt: skip


def lane_coverage(deals, lanes) -> dict[str, tuple]:
    """Each deal's intervals in which its lane was one the model covers: (first day, day after the last or None for still
    covered), from the deal observations' lane history, each lane holding until the next row of the same deal. Adjacent
    covered lanes are one interval; a deal never covered is left out."""
    covered, found = set(lanes), defaultdict(list)
    order = sorted(
        range(len(deals.lane_deal)),
        key=lambda r: (deals.lane_deal[r], deals.lane_valid_from[r]),
    )
    rows = [
        (
            str(deals.deal_ids[deals.lane_deal[r]]),
            deals.lane_valid_from[r].astype("datetime64[D]").item(),
            deals.lanes[deals.lane_index[r]] in covered,
        )
        for r in order
    ]
    for i, (opp, day, known) in enumerate(rows):
        stop = rows[i + 1][1] if i + 1 < len(rows) and rows[i + 1][0] == opp else None
        if not known or stop == day:
            continue
        runs = found[opp]
        if runs and runs[-1][1] == day:
            runs[-1] = (runs[-1][0], stop)
        else:
            runs.append((day, stop))
    return {opp: tuple(runs) for opp, runs in found.items()}


def latest_lanes(deals) -> dict[str, str]:
    """Each deal's latest lane name from the deal observations' lane history."""
    order = sorted(
        range(len(deals.lane_deal)),
        key=lambda r: (deals.lane_deal[r], deals.lane_valid_from[r]),
    )
    return {
        str(deals.deal_ids[deals.lane_deal[r]]): deals.lanes[deals.lane_index[r]]
        for r in order
    }


def evidence_open_balances(store, days, known_at: datetime, ids: set) -> list[dict]:
    """The open deals at the end of each of `days`, from the evidence layer's own queries (`AsOf.open_ids`, and each open
    deal's `AsOf.field_at` for its Amount on that day), kept to `ids`, the new-business opportunities of the history block:
    the count and the face value of the known amounts. Nothing of this module's own open predicate or amount reading is
    used. (`asof_opportunity`'s amount is the latest one, not the one on that day, so it cannot stand in for `field_at`.)"""
    out = []
    for day in days:
        asof = make_asof(store, day, known_at)
        open_ids = sorted(set(asof.open_ids()) & ids)
        amounts = [asof.field_at("Opportunity", i, "Amount").value for i in open_ids]
        out.append({"date": day.isoformat(), "count": len(open_ids),
                    "face_cents": sum(round(float(v) * 100) for v in amounts if v is not None)})  # fmt: skip
    return out


def history_sources(
    root,
    as_of: date,
    records: list[dict],
    deal_observations,
    lanes,
    start: date | None = None,
) -> dict:
    """What `history_block` reads, for the generated company at `root`: one store loaded once, the Funnel's own opportunity
    records for the admission days, and the lane coverage each deal had over time from the deal observations. With the window's `start`, the open deals at each
    week end are also read by a direct evidence query, for the block's tie."""
    store = load(extract_folders(root, as_of))
    known_at = datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)
    found = read_sources(
        store,
        as_of,
        known_at,
        lane_coverage(deal_observations, lanes),
        latest_lanes(deal_observations),
    )
    admitted = {
        r["id"]: date.fromisoformat(r["counted"] or r["created"]) for r in records
    }
    evidence = (
        None
        if start is None
        else evidence_open_balances(store, [b for _, b in weeks(start, as_of)], known_at, set(found["deals"]))
    )  # fmt: skip
    return {**found, "admitted": admitted, "evidence_open": evidence}


# ---- the document's checks -----------------------------------------------------------------------

TIES = (
    ("admissions", "opportunities_created"),
    ("won", "won_deals"),
    ("won_cents", "bookings"),
)
FUNNEL_BASIS = (
    "the history's days summed by month against the Funnel's own as-of query actuals"
)


def _month_closed(month: str, as_of: date) -> bool:
    year, number = int(month[:4]), int(month[5:7])
    return date(year + number // 12, number % 12 + 1, 1) <= as_of + timedelta(days=1)


ARITHMETIC = "arithmetic"  # true by construction: a sum of the same figures, or two reads of one predicate
TIE = "tie"  # compared with a figure computed by a different path; it names that path in `basis`
FORECAST_ROWS_BASIS = "the open deal rows of the document's deals block, assembled apart from the per-deal arrays from the same expectation run"


def _row(
    name,
    left,
    right,
    compared,
    unit="count",
    basis=None,
    reason="nothing was compared",
    tolerance=0,
    *,
    kind=ARITHMETIC,
) -> dict:
    assert (kind == TIE) == bool(basis), (
        f"{name}: a tie names its other path, an arithmetic check does not"
    )
    return {"name": name, "kind": kind, "left": left, "right": right, "tolerance": tolerance, "unit": unit,
            "compared": compared, "basis": basis, "reason": reason}  # fmt: skip


OPEN_ROWS_BASIS = (
    "the ids of the open deal rows of the document's deals block (the forecast's open book) with a CRM close date in the quarter, "
    "against the quarter's closing population (the bridge's closing deals, priced and unpriced): equal, apart from exactly the "
    "closing deals named as having no known lane, which the book leaves out. Only this population of ids is independent evidence: "
    "the close dates are read by the same call (`Deal.close_on`) that selects the bridge's population, so they are not independent"
)


def _deal_list_rows(
    history: dict, described: set | None, open_rows: list[dict] | None
) -> list[dict]:
    """The checks that the deals listed behind a figure are the figure: each list's length and total against its count and
    dollars, one cause per deal, entries and exits against the two ends, every listed deal described in exactly one place,
    and the open deal rows' close dates against the next quarter's closing population."""
    rows, described = [], set(described or ())
    for item in history["bridges"]:
        label, b = item["quarter"]["label"], item["bridge"]
        gaps = [
            abs(len(c["items"]) - c["deals"])
            + abs(sum(i["cents"] for i in c["items"]) - c["cents"])
            for c in (*b["causes"], b["unexplained"])
        ]
        gaps += [abs(len(b[e]["items"]) - b[e]["count"]) + abs(sum(i["face_cents"] for i in b[e]["items"]) - b[e]["face_cents"]) for e in ("opening", "closing")]  # fmt: skip
        rows.append(
            _row(
                f"history_bridge_deal_lists_equal_their_causes:{label}",
                max(gaps),
                0,
                len(gaps),
                "cents",
            )
        )
        listed = [i["id"] for c in (*b["causes"], b["unexplained"]) for i in c["items"]]
        rows.append(
            _row(
                f"history_bridge_each_deal_has_one_cause:{label}",
                len(listed) - len(set(listed)),
                0,
                len(listed),
            )
        )
        face = {
            e: {i["id"]: i["face_cents"] for i in b[e]["items"]}
            for e in ("opening", "closing")
        }
        stray = [i["id"] for c in b["causes"] for i in c["items"] if i["cents"] != face["closing"].get(i["id"], 0) - face["opening"].get(i["id"], 0)]  # fmt: skip
        changed = {
            i
            for i in {*face["opening"], *face["closing"]}
            if face["opening"].get(i, 0) != face["closing"].get(i, 0)
        }
        rows.append(_row(f"history_bridge_deal_lists_reconcile_entries_and_exits:{label}", len(stray) + len(changed - set(listed)), 0, len(changed)))  # fmt: skip
    gaps = [
        abs(len(w["deals"][s]) - w[s]) + abs(sum(i["cents"] or 0 for i in w["deals"][s]) - w[f"{s}_cents"]) + abs(sum(i["cents"] is None for i in w["deals"][s]) - w[f"{s}_without_amount"])
        for w in history["weeks"] for s in LISTED
    ]  # fmt: skip
    rows.append(
        _row(
            "history_week_deal_lists_equal_the_weeks_figures",
            max(gaps, default=0),
            0,
            len(gaps),
            "cents",
        )
    )
    index = [r["id"] for r in history["deal_index"]]
    referenced = _referenced(history["weeks"], history["bridges"])
    unresolved = len(referenced - set(index) - described) + len(set(index) & described) + len(index) - len(set(index)) + len(set(index) - referenced)  # fmt: skip
    rows.append(
        _row(
            "history_deal_index_resolves_every_listed_deal_once",
            unresolved,
            0,
            len(referenced),
        )
    )
    ahead = history["bridges"][-1]
    start, end = ahead["quarter"]["start"], ahead["quarter"]["end"]
    wanted = {
        r["id"]
        for r in open_rows or ()
        if "close_date" in r and r["close_date"] and start <= r["close_date"] <= end
    }
    closing = {i["id"] for i in ahead["bridge"]["closing"]["items"]} | set(
        ahead["bridge"]["without_amount"]["deals"]
    )
    # the book leaves out the deals with no known lane: the population is the rows' ids and exactly those ids
    left_out = set(ahead["population"]["closing"].get("without_lane_ids", ()))
    gap = len(closing ^ (wanted | left_out)) + len(wanted & left_out)
    rows.append(_row("history_open_deal_close_dates_give_the_next_quarters_closing_deals", gap, 0, sum("close_date" in r for r in open_rows or ()),
                     basis=OPEN_ROWS_BASIS, reason="the open deal rows were not supplied with close dates", kind=TIE))  # fmt: skip
    return rows


def history_comparisons(
    history: dict,
    funnel: dict | None,
    described: set | None = None,
    open_rows: list[dict] | None = None,
) -> list[dict]:
    """The block's reconciliations, as rows of (name, left, right, unit, compared) that `screen_data` turns into checks:
    weeks and months are sums of the days; months and the year to date equal the Funnel's actuals (closed months only: the
    Funnel states no actual for the part month); each bridge closes to the cent with nothing unexplained and ends at the
    open balances of its own population; the as-of balance is the last week's."""
    as_of = date.fromisoformat(history["window"]["as_of"])
    daily, rows, unit = (
        history["daily"],
        [],
        lambda f: "cents" if f.endswith("cents") else "count",
    )
    first = date.fromisoformat(daily["start"])
    for kind, groups in (("weeks", history["weeks"]), ("months", history["monthly"])):
        for field in FIELDS:
            gaps = [
                abs(g[field] - sum(daily[field][(date.fromisoformat(g["start"]) - first).days : (date.fromisoformat(g["end"]) - first).days + 1]))
                for g in groups
            ]  # fmt: skip
            rows.append(
                _row(
                    f"history_{kind}_are_sums_of_days:{field}",
                    max(gaps, default=0),
                    0,
                    len(gaps),
                    unit(field),
                )
            )
    total = {r["id"]: r for r in (funnel or {}).get("rows", ())}.get("total")
    for field, stage in TIES:
        cell = total["cells"][stage] if total else None
        month_gaps, year_gap = [], []
        if cell:
            by = {m["month"]: m[field] for m in history["monthly"]}
            month_gaps = [abs(by[e["month"]] - e["actual"]) for e in cell["monthly"] or () if e["actual"] is not None and e["month"] in by and _month_closed(e["month"], as_of)]  # fmt: skip
            year_gap = (
                [abs(sum(daily[field]) - cell["actual"])]
                if cell["actual"] is not None
                else []
            )
        why = "the Funnel states no actual to compare"
        rows.append(_row(f"history_months_equal_funnel_actual:{stage}", max(month_gaps, default=0), 0, len(month_gaps), unit(field), FUNNEL_BASIS, why, kind=TIE))  # fmt: skip
        rows.append(_row(f"history_year_to_date_equals_funnel_actual:{stage}", max(year_gap, default=0), 0, len(year_gap), unit(field), FUNNEL_BASIS, why, kind=TIE))  # fmt: skip
    for item in history["bridges"]:
        label, bridge, population = (
            item["quarter"]["label"],
            item["bridge"],
            item["population"],
        )
        rows.append(
            _row(
                f"history_bridge_closes:{label}",
                bridge["residual_cents"],
                0,
                1,
                "cents",
            )
        )
        rows.append(
            _row(
                f"history_bridge_has_no_unexplained_change:{label}",
                bridge["unexplained"]["deals"],
                0,
                1,
            )
        )
        gaps = [
            abs(bridge[end]["face_cents"] - population[end]["face_cents"]) + abs(bridge[end]["count"] + bridge["without_amount"][end] - population[end]["count"])
            for end in ("opening", "closing")
        ]  # fmt: skip
        rows.append(
            _row(
                f"history_bridge_endpoints_equal_open_balances:{label}",
                max(gaps),
                0,
                2,
                "cents",
            )
        )
    balances = history["open_balance"]
    mine = {w["date"]: w for w in balances["weeks"]}
    read = {w["date"]: w for w in balances.get("evidence_weeks", ())}
    for field in ("count", "face_cents"):
        gaps = [abs(mine[d][field] - w[field]) for d, w in read.items() if d in mine]
        rows.append(_row(f"history_open_balance_equals_evidence_open_deals_at_week_end:{field}", max(gaps, default=0), 0, len(gaps),
                         "cents" if field == "face_cents" else "count", EVIDENCE_OPEN_BASIS, "no direct evidence query of the open deals was read", kind=TIE))  # fmt: skip
    gap = [abs(balances["as_of"][k] - balances["weeks"][-1][k]) for k in balances["as_of"] if k != "date"] if balances["weeks"] else []  # fmt: skip
    rows.append(
        _row(
            "history_open_balance_at_as_of_equals_last_week_end",
            max(gap, default=0),
            0,
            len(gap),
        )
    )
    return rows + _deal_list_rows(history, described, open_rows)


def deal_forecast_comparisons(
    block: dict, open_rows: list[dict] | None, fiscal_months: list[str]
) -> list[dict]:
    """The per-deal forecast against the deal rows beside it, which carry each open deal's fiscal-year figures from the same
    run: the same deals, a month for every deal, the monthly chances and cents summing to the row's over the fiscal year (to
    the rounding of a cent or a millionth per month), and every chance a probability."""
    if block.get("status") == "unavailable":
        return []
    deals = block["deals"]
    supported = [d for d in deals if d["status"] == "supported"]
    n, counts = len(block["months"]), block["counts"]
    short = sum(
        abs(len(d[k]) - n)
        for d in supported
        for k in ("win_probability", "expected_cents")
    )
    chances = [
        p
        for d in supported
        for k in ("win_probability", "reopen_win_probability")
        for p in d.get(k, ())
    ]
    rows = [
        _row("deal_forecast_counts_add_up", abs(counts["deals"] - len(deals)) + abs(counts["supported"] + counts["unsupported"] - len(deals)), 0, 1),
        _row("deal_forecast_every_supported_deal_has_a_value_for_every_month", short, 0, len(supported)),
        _row("deal_forecast_chances_are_probabilities", max((max(0.0, -p, p - 1) for p in chances), default=0.0), 0, len(chances), "probability", tolerance=1e-9),
    ]  # fmt: skip
    book = block.get("open_book")
    tolerance = math.ceil(len(supported) / 2) + 1
    for key, label, parts in (("current_cents", "current_spell", ("expected_cents",)), ("reopen_cents", "after_reopen", ("reopen_expected_cents",))):  # fmt: skip
        gaps = [abs(sum(d.get(parts[0], [0] * n)[i] for d in supported) - book[key][i]) for i in range(n)] if book else []  # fmt: skip
        rows.append(_row(f"deal_forecast_monthly_cents_equal_the_runs_open_book:{label}", max(gaps, default=0), 0, len(gaps), "cents",
                         OPEN_BOOK_BASIS, "the run's own open-book figure was not supplied", tolerance=tolerance, kind=TIE))  # fmt: skip
    if open_rows is None:
        return rows
    by_id = {r["id"]: r for r in open_rows}
    rows.append(
        _row(
            "deal_forecast_lists_the_open_deal_rows",
            len({d["id"] for d in deals} ^ set(by_id)),
            0,
            1,
            basis=FORECAST_ROWS_BASIS,
            kind=TIE,
        )
    )
    wanted = set(fiscal_months)
    ahead = [i for i, m in enumerate(block["months"]) if m in wanted]
    cents, odds = [], []
    for d in supported:
        row = by_id.get(d["id"])
        if row is None or "expected_cents_fiscal_year" not in row:
            continue
        year = {k: sum(d.get(k, [0] * n)[i] for i in ahead) for k in ("expected_cents", "reopen_expected_cents", "win_probability", "reopen_win_probability")}  # fmt: skip
        cents.append(
            abs(
                year["expected_cents"]
                + year["reopen_expected_cents"]
                - row["expected_cents_fiscal_year"]
            )
        )
        odds.append(
            abs(
                year["win_probability"]
                + year["reopen_win_probability"]
                - row["win_probability_fiscal_year"]
            )
        )
    slack = max(len(ahead), 1)
    rows.append(_row("deal_forecast_monthly_cents_sum_to_the_deal_rows_fiscal_year", max(cents, default=0), 0, len(cents), "cents", FORECAST_ROWS_BASIS, tolerance=slack, kind=TIE))  # fmt: skip
    rows.append(_row("deal_forecast_monthly_chances_sum_to_the_deal_rows_fiscal_year", max(odds, default=0.0), 0, len(odds), "probability", FORECAST_ROWS_BASIS, tolerance=slack * 10**-PROBABILITY_PLACES, kind=TIE))  # fmt: skip
    return rows
