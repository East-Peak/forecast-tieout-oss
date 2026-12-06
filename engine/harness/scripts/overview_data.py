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
  amount increased or decreased (in the population at both ends; an amount that first becomes known is an increase);
  reopened (it was closed at the start); deleted or restored; close date became known or unknown. A deal that arrives and leaves
  inside the window changes nothing and appears nowhere, as an endpoint bridge must. A change no rule explains is
  reported as `unexplained`, never folded into another cause; the document check requires it to be zero.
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
from dataclasses import dataclass
from datetime import date, timedelta
from typing import NamedTuple

import numpy as np

BASIS = "reconstructed from the record at the as-of date: one knowledge date, the document's, by business date"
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
    "admissions": "Opportunities created, by the Funnel's rule: counted on the day each was admitted; dollars are the amount on record that day",
    "won": "Deals closed won, by effective close date; dollars are bookings, the won deals' amounts",
    "lost": "Deals closed lost, by effective close date; dollars are the lost deals' last recorded amounts",
    "bookings": "New-business bookings: the won deals' amounts; a won deal with no amount is counted in `won` and apart in `won_without_amount`",
}
COUNTED = ("admissions", "won", "lost")
CAUSES = (
    "new", "won", "lost", "close_date_out", "close_date_in", "amount_increased", "amount_decreased",
    "reopened", "deleted_or_restored", "close_date_known_or_unknown",
)  # fmt: skip
CAUSE_LABELS = {
    "new": "New deals",
    "won": "Won",
    "lost": "Lost",
    "close_date_out": "Close date moved out of the quarter",
    "close_date_in": "Close date moved into the quarter",
    "amount_increased": "Amount increased",
    "amount_decreased": "Amount decreased",
    "reopened": "Reopened",
    "deleted_or_restored": "Deleted or restored",
    "close_date_known_or_unknown": "Close date became known or unknown",
}
UNEXPLAINED = "unexplained"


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
    each holding until the next; `lane_since` the day from which the deal had a known model lane (None: never)."""

    id: str
    events: tuple
    points: tuple
    lane_since: date | None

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
        return self.lane_since is not None and self.lane_since <= day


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


FIELDS = tuple(Daily.__dataclass_fields__)[1:]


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
    for opp, day in admitted.items():
        if not start <= day <= end:
            continue
        i = (day - start).days
        amount = deals[opp].amount_on(day) if opp in deals else None
        d.admissions[i] += 1
        d.admissions_cents[i] += amount or 0
        d.admissions_without_amount[i] += amount is None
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
    return d


def rollup(daily: Daily, spans) -> list[dict]:
    """Each (first day, last day) span as the sum of its days."""
    out = []
    for a, b in spans:
        i, j = (a - daily.start).days, (b - daily.start).days + 1
        out.append({"start": a.isoformat(), "end": b.isoformat(), "days": j - i,
                    **{f: sum(getattr(daily, f)[i:j]) for f in FIELDS}})  # fmt: skip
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
    deals: dict, day: date, quarter: tuple[date, date] | None = None
) -> dict:
    """The commercially open deals at the end of `day`: their count and the face value of the known amounts, with the
    deals that have no amount and the deals with no known lane counted apart (they stay in the count)."""
    count = cents = no_amount = no_lane = no_lane_cents = 0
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
    return {"date": day.isoformat(), "count": count, "face_cents": cents, "without_amount": no_amount,
            "without_lane": no_lane, "without_lane_face_cents": no_lane_cents}  # fmt: skip


# ---- the quarter bridge --------------------------------------------------------------------------


def _cause(deal: Deal, opening: date, closing: date, quarter) -> str | None:
    """The one cause of a deal's change between the two ends (see the module's precedence), None when it has none."""
    before, after = _selected(deal, opening, quarter), _selected(deal, closing, quarter)
    start, end = deal.status_on(opening), deal.status_on(closing)
    if before and after:
        a, b = deal.amount_on(opening) or 0, deal.amount_on(closing) or 0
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


def quarter_bridge(
    deals: dict, quarter: tuple[date, date], start: date, end: date
) -> dict:
    """The change in the open face value with a CRM close date in `quarter`, from the end of the day before `start` to
    the end of `end`, split by the one cause of each deal's change. Money only: a deal with no amount is listed beside."""
    opening = start - timedelta(days=1)
    found = {c: [0, 0] for c in (*CAUSES, UNEXPLAINED)}
    ends = {
        "opening": [0, 0, 0],
        "closing": [0, 0, 0],
    }  # deals with an amount, deals without, cents
    unpriced = []
    for deal in deals.values():
        cents = {}
        for name, day in (("opening", opening), ("closing", end)):
            cents[name] = 0
            if _selected(deal, day, quarter):
                amount = deal.amount_on(day)
                ends[name][amount is None] += 1
                ends[name][2] += amount or 0
                cents[name] = amount or 0
                if name == "closing" and amount is None:
                    unpriced.append(deal.id)
        if cents["opening"] != cents["closing"]:
            cause = _cause(deal, opening, end, quarter) or UNEXPLAINED
            found[cause][0] += 1
            found[cause][1] += cents["closing"] - cents["opening"]
    (first, no_first, opening_cents), (last, no_last, closing_cents) = (
        ends["opening"],
        ends["closing"],
    )
    moved = sum(v[1] for v in found.values())
    return {
        "window": {"opening_date": opening.isoformat(), "closing_date": end.isoformat()},
        "opening": {"count": first, "face_cents": opening_cents},
        "closing": {"count": last, "face_cents": closing_cents},
        "causes": [{"cause": c, "label": CAUSE_LABELS[c], "deals": found[c][0], "cents": found[c][1]} for c in CAUSES if found[c][0]],
        "unexplained": {"deals": found[UNEXPLAINED][0], "cents": found[UNEXPLAINED][1]},
        "residual_cents": opening_cents + moved - closing_cents,
        "closes": opening_cents + moved == closing_cents,
        "without_amount": {"opening": no_first, "closing": no_last, "deals": sorted(unpriced)},
    }  # fmt: skip


# ---- the block -----------------------------------------------------------------------------------


def history_block(sources: dict, start: date, as_of: date) -> dict:
    """The history block from `sources`: `deals` (id -> Deal), `admitted` (opportunity -> counted day) and `latest`
    (the `Latest` rows). Pure: nothing is read or estimated here."""
    deals, daily = (
        sources["deals"],
        daily_activity(
            sources["admitted"], sources["latest"], sources["deals"], start, as_of
        ),
    )
    spans = weeks(start, as_of)
    current, upcoming = quarters(as_of)
    window_start = current[1]
    bridges = []
    for label, first, last in (current, upcoming):
        bridge = quarter_bridge(deals, (first, last), window_start, as_of)
        bridges.append({
            "quarter": {"label": label, "start": first.isoformat(), "end": last.isoformat()},
            "bridge": bridge,
            "population": {"opening": open_balance(deals, window_start - timedelta(days=1), (first, last)),
                           "closing": open_balance(deals, as_of, (first, last))},
        })  # fmt: skip
    return {
        "basis": BASIS,
        "scope": SCOPE,
        "window": {"start": start.isoformat(), "as_of": as_of.isoformat()},
        "week_rule": "Monday to Sunday, clipped to the window; a week is named by its last day",
        "series": SERIES,
        "daily": {"start": start.isoformat(), **{f: list(getattr(daily, f)) for f in FIELDS}},
        "weeks": rollup(daily, spans),
        "monthly": [{"month": label, **row} for (label, a, b), row in zip(months(start, as_of), rollup(daily, [(a, b) for _, a, b in months(start, as_of)]), strict=True)],
        "open_balance": {
            "weeks": [open_balance(deals, b) for _, b in spans],
            "as_of": open_balance(deals, as_of),
            "basis": "every commercially open new-business deal at the end of the day; the forecast's open book leaves out the deals counted here as without a lane",
        },
        "bridges": bridges,
        "bridge_basis": "a change in the balance of open face value with a CRM close date in the quarter, between two dates; not gross activity",
    }  # fmt: skip


# ---- the per-deal forecast -----------------------------------------------------------------------

CURVE_BASES = {
    "cell": "the deal's own stage and age cell: the win incidence of deals like it, continued past the evidence on the lane's creation curve",
    "creation": "the lane's creation curve conditioned on the deal's age: no stage and age cell had enough evidence for this deal",
}
NO_CURVE = "no incidence curve reaches this deal's age or lane: it is carried as unresolved, books nothing, and is not a predicted loss"
FORECAST_BASIS = (
    "the expectation run's chance that each open deal wins in each month, and the cents that books (the chance times the amount "
    "the engine books: the recorded amount at the lane's booked-to-recorded ratio, or the lane's expected deal size where none is recorded); "
    "`reopen_*` is the chance that the deal is lost in the run, reopens and then wins; the two add to the run's open-deal bookings"
)
PROBABILITY_PLACES = 6


def _cents(dollars) -> list[int]:
    return [int(x) for x in np.rint(np.asarray(dollars) * 100)]


def _chance(values) -> list[float]:
    return [round(float(x), PROBABILITY_PLACES) for x in values]


def deal_forecast_block(expectation, months) -> dict:
    """The monthly win chance and expected cents of every open deal in the expectation run, in the book's order. A deal the
    model has no curve for is listed `unsupported` with a reason and no arrays. `months` labels the run's periods."""
    if expectation is None:
        return {
            "status": "unavailable",
            "reason": "the run kept no per-deal expectation",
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
        "deals": deals,
    }
