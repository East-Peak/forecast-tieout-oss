"""People and their capacity: exposure arithmetic, sourcing ramp, attrition, requisition slip.

Everything is read off `RosterObservations` as known at K and as of T: a person
counts from their start date; a departure counts through its end date, and only
once it had happened by T and been recorded by K.

Exposure takes any ramp curve (weights by tenure month, 1 after the last) and
returns person-days and ramped person-days by team and calendar month. A tenure
month is an anniversary month, so a mid-month start ramps by tenure, not by
calendar month.

The sourcing ramp is fitted from `sourced_by_person`: creation is credited to the
person who sourced it, not to whoever owns the deal at booking. It is the ratio
of what people in tenure month k sourced to what tenured people sourced in the
same calendar month (so company growth is not mistaken for ramp). A person's
monthly count is split over their tenure classes in proportion to the days spent
in each. Attrition is departures over person-months with an exact-style Poisson
interval. Slip is actual start minus planned start for past hires.
"""

import calendar
import math
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from engine.harness.contract.snapshot import (
    PendingRequisition,
    RosterObservations,
    Snapshot,
)

from .assumptions import RequisitionStart, SlipFit
from .clock import add_months_date, as_date, check_clocks, iso_instant

DAYS_PER_MONTH = 30.4375
Z95 = 1.959964
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Person:
    person_id: str
    role: str
    team: str
    segment: str | None
    start: date
    end: date | None
    planned_start: date | None


def to_day(x) -> date:
    return date.fromisoformat(str(as_date(x)))


def people_at(roster: RosterObservations, as_of, known_at) -> tuple[Person, ...]:
    """Who was on the roster at T as the system knew it at K."""
    T, K = to_day(as_of), iso_instant(known_at)
    latest: dict[str, object] = {}
    for r in roster.rows:
        if r.recorded_at > K or date.fromisoformat(r.effective_at[:10]) > T:
            continue
        cur = latest.get(r.person_id)
        if cur is None or (r.effective_at, r.recorded_at) > (
            cur.effective_at,
            cur.recorded_at,
        ):
            latest[r.person_id] = r
    out = []
    for r in latest.values():
        start = date.fromisoformat(r.start_date)
        if start > T:
            continue
        end = date.fromisoformat(r.end_date) if r.end_date else None
        planned = date.fromisoformat(r.planned_start) if r.planned_start else None
        out.append(
            Person(
                r.person_id,
                r.role,
                r.team,
                r.segment,
                start,
                end if end and end <= T else None,
                planned,
            )
        )
    return tuple(out)


def tenure_month(start: date, on: date) -> int:
    """1 in the first anniversary month, 0 before the start."""
    if on < start:
        return 0
    k = (on.year - start.year) * 12 + on.month - start.month
    if add_months_date(start, k) > on:
        k -= 1
    return k + 1


@dataclass(frozen=True)
class RampCurve:
    """Share of a fully ramped person's output by tenure month 1, 2, ...; 1 after the last."""

    weights: tuple[float, ...]

    def weight(self, tenure: int) -> float:
        if tenure < 1:
            return 0.0
        return self.weights[tenure - 1] if tenure <= len(self.weights) else 1.0


def month_bounds(label: str) -> tuple[date, date]:
    y, m = int(label[:4]), int(label[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


@dataclass(frozen=True, eq=False)
class Exposure:
    teams: tuple[str, ...]
    months: tuple[str, ...]
    person_days: np.ndarray  # (team, month): days employed
    ramped_days: np.ndarray  # (team, month): days weighted by the ramp curve
    heads_at_month_end: np.ndarray

    def _days(self) -> np.ndarray:
        return np.array([month_bounds(m)[1].day for m in self.months], dtype=float)

    def ramped_months(self) -> np.ndarray:
        """Ramp-weighted person-months, a full month fully ramped counting 1 (a Snapshot's ramp_exposure)."""
        return self.ramped_days / self._days()

    def heads(self) -> np.ndarray:
        return self.heads_at_month_end


def exposure(people, ramp: RampCurve, teams, months, role: str = "AE") -> Exposure:
    shape = (len(teams), len(months))
    person_days, ramped, heads = (
        np.zeros(shape),
        np.zeros(shape),
        np.zeros(shape, dtype=np.int64),
    )
    spans = [month_bounds(m) for m in months]
    for p in people:
        if p.role != role or p.team not in teams:
            continue
        t = list(teams).index(p.team)
        bounds = [add_months_date(p.start, k) for k in range(len(ramp.weights) + 1)]
        for mi, (first, last) in enumerate(spans):
            a, b = max(first, p.start), last if p.end is None else min(last, p.end)
            if a > b:
                continue
            person_days[t, mi] += (b - a).days + 1
            for k, w in enumerate(ramp.weights):
                lo, hi = max(a, bounds[k]), min(b, bounds[k + 1] - DAY)
                if lo <= hi:
                    ramped[t, mi] += w * ((hi - lo).days + 1)
            lo = max(a, bounds[-1])
            if lo <= b:
                ramped[t, mi] += (b - lo).days + 1
            if p.start <= last and (p.end is None or p.end >= last):
                heads[t, mi] += 1
    return Exposure(tuple(teams), tuple(months), person_days, ramped, heads)


# ---- attrition --------------------------------------------------------------------------


@dataclass(frozen=True)
class AttritionFit:
    hazard: float  # departures per person-month
    low95: float
    high95: float
    departures: int
    person_months: float
    since: str
    as_of: str


def poisson_interval(count: int, z: float = Z95) -> tuple[float, float]:
    """Approximate 95% interval for a Poisson mean from one count (Wilson-Hilferty)."""
    low = (
        count * (1 - 1 / (9 * count) - z / (3 * math.sqrt(count))) ** 3
        if count
        else 0.0
    )
    n = count + 1
    return max(0.0, low), n * (1 - 1 / (9 * n) + z / (3 * math.sqrt(n))) ** 3


def fit_attrition(
    roster, as_of, known_at, since, role: str = "AE", team: str | None = None
) -> AttritionFit:
    """Departures dated within [since, T] over person-months employed in it, as known at K."""
    T, first = to_day(as_of), to_day(since)
    chosen = [
        p
        for p in people_at(roster, as_of, known_at)
        if p.role == role and team in (None, p.team)
    ]
    departures = sum(1 for p in chosen if p.end is not None and first <= p.end <= T)
    days = 0
    for p in chosen:
        lo, hi = max(p.start, first), min(p.end or T, T)
        days += max(0, (hi - lo).days + 1)
    months = days / DAYS_PER_MONTH
    if months == 0:
        raise ValueError("no one was employed in the window")
    low, high = poisson_interval(departures)
    return AttritionFit(
        departures / months,
        low / months,
        high / months,
        departures,
        months,
        str(first),
        str(T),
    )


# ---- requisition slip --------------------------------------------------------------------


def fit_slip(roster, as_of, known_at, min_n: int = 3) -> SlipFit | None:
    """Actual start minus planned start (days) of past hires with a requisition; None below `min_n`."""
    slips = sorted(
        (p.start - p.planned_start).days
        for p in people_at(roster, as_of, known_at)
        if p.planned_start is not None
    )
    if len(slips) < min_n:
        return None
    sd = float(np.std(slips, ddof=1))
    return SlipFit(tuple(slips), float(np.mean(slips)), sd)


def requisition_starts(
    reqs: tuple[PendingRequisition, ...], slip: SlipFit | None, as_of
) -> tuple[RequisitionStart, ...]:
    """Expected start = planned + mean slip, never before the day after T."""
    earliest = to_day(as_of) + DAY
    shift = timedelta(days=round(slip.mean_days)) if slip else timedelta(0)
    return tuple(
        RequisitionStart(
            r.req_id, r.team, r.role, r.planned_start,
            str(max(date.fromisoformat(r.planned_start) + shift, earliest)),
        )
        for r in reqs
    )  # fmt: skip


def draw_slips(slip: SlipFit, rng: np.random.Generator, n: int) -> np.ndarray:
    """Bootstrap draws of slip days from the fitted history."""
    return rng.choice(np.array(slip.samples), size=n)


# ---- sourcing ramp -----------------------------------------------------------------------


@dataclass(frozen=True)
class RampOptions:
    role: str = "AE"
    min_reps: int = 8  # people observed from hire through their sixth month
    min_tenured: int = 3
    eligible_months: int = 6
    tenured_after: int = 12  # tenure months 1..11 are fitted; month 12 is neither
    entered: tuple[float, ...] | None = (
        None  # a curve entered by hand, used if the fit is not supported
    )


@dataclass(frozen=True)
class RampFit:
    weights: tuple[float, ...] | None  # None when there is no honest curve
    ranges: tuple[tuple[float, float], ...]
    source: str  # fitted | entered | unavailable
    reps_observed: int
    reps_tenured: int
    reason: str = ""


class MaskedSourcing(ValueError):
    """`sourced_by_person` is masked for people who would be used."""


@dataclass(frozen=True, eq=False)
class SourcingTable:
    """Person-days and sourced counts by month and tenure class: classes 0..ref-1 are tenure
    months 1..ref (month 12, `ref`, is skipped), class `ref` is tenured (month 13 on)."""

    people: list
    window: list  # (month index, first day, last day) of the months ended by T
    days: np.ndarray  # (month, class)
    made: (
        np.ndarray
    )  # (month, class): a person's monthly count split by days in each class
    per_person: dict
    ref: int


def sourcing_table(
    snapshot: Snapshot,
    as_of,
    known_at,
    role: str,
    tenured_after: int = 12,
    segment=None,
):
    T = to_day(check_clocks(as_of, known_at)[0])
    ref = tenured_after - 1
    sourced = snapshot.sourced_by_person
    row_of = {p: i for i, p in enumerate(snapshot.persons)}
    people = [
        p for p in people_at(snapshot.roster, as_of, known_at)
        if p.role == role and p.person_id in row_of and segment in (None, p.segment)
    ]  # fmt: skip
    if any(sourced.missing[row_of[p.person_id]].any() for p in people):
        raise MaskedSourcing("sourced_by_person is masked")
    window = [
        (i, *month_bounds(m))
        for i, m in enumerate(snapshot.months)
        if month_bounds(m)[1] <= T
    ]
    days = np.zeros((len(snapshot.months), ref + 1))
    made = np.zeros_like(days)
    per_person: dict[str, dict[int, set]] = {}
    for p in people:
        bounds = [add_months_date(p.start, k) for k in range(tenured_after + 1)]
        for mi, first, last in window:
            a, b = max(first, p.start), last if p.end is None else min(last, p.end)
            if a > b:
                continue
            total = (b - a).days + 1
            per_person.setdefault(p.person_id, {})[mi] = set()
            runs = [(k, bounds[k], bounds[k + 1] - DAY) for k in range(ref)] + [
                (ref, bounds[-1], date.max)
            ]
            for cls, lo, hi in runs:
                n = (min(b, hi) - max(a, lo)).days + 1
                if n > 0:
                    days[mi, cls] += n
                    made[mi, cls] += sourced.values[row_of[p.person_id], mi] * n / total
                    per_person[p.person_id][mi].add(cls)
    return SourcingTable(people, window, days, made, per_person, ref)


def tenured_rate(table: SourcingTable, months: slice) -> tuple[float, float]:
    """(sourced, tenured person-months) over the table's months in `months`."""
    return float(table.made[months, table.ref].sum()), float(
        table.days[months, table.ref].sum()
    ) / DAYS_PER_MONTH


def fit_ramp(
    snapshot: Snapshot, as_of, known_at, options: RampOptions = RampOptions()
) -> RampFit:
    T = to_day(check_clocks(as_of, known_at)[0])
    try:
        table = sourcing_table(
            snapshot, as_of, known_at, options.role, options.tenured_after
        )
    except MaskedSourcing as masked:
        return RampFit(None, (), "unavailable", 0, 0, str(masked))
    people, window, days, made, per_person, ref = (
        table.people, table.window, table.days, table.made, table.per_person, table.ref,
    )  # fmt: skip
    first_month = window[0][1] if window else T
    tenured_months = {mi for mi in range(len(days)) if days[mi, ref] > 0}
    ramping = {mi for mi in range(len(days)) if days[mi, :ref].sum() > 0}
    tenured_ids = {
        pid
        for pid, ms in per_person.items()
        if any(ref in c and mi in ramping for mi, c in ms.items())
    }
    observed = 0
    for p in people:
        sixth = add_months_date(p.start, options.eligible_months) - DAY
        if p.start < first_month or sixth > T or (p.end is not None and p.end < sixth):
            continue
        touched = {
            mi
            for mi, f, _ in window
            if f <= sixth and mi in per_person.get(p.person_id, {})
        }
        if touched and touched <= tenured_months:
            observed += 1
    problems = []
    if observed < options.min_reps:
        problems.append(
            f"{observed} reps observed from hire through month {options.eligible_months}; {options.min_reps} are needed"
        )
    if len(tenured_ids) < options.min_tenured:
        problems.append(
            f"{len(tenured_ids)} tenured reps alongside; {options.min_tenured} are needed"
        )
    if problems:
        why = "; ".join(problems)
        if options.entered:
            return RampFit(
                tuple(options.entered), (), "entered", observed, len(tenured_ids), why
            )
        return RampFit(None, (), "unavailable", observed, len(tenured_ids), why)
    weights, ranges = [], []
    for k in range(ref):
        expected = var_ref = got = 0.0
        for mi in range(len(days)):
            x_ten, x_k = days[mi, ref], days[mi, k]
            if x_ten and x_k:
                expected += x_k * made[mi, ref] / x_ten
                var_ref += x_k * x_k * made[mi, ref] / (x_ten * x_ten)
                got += made[mi, k]
        if not expected:
            break
        w = got / expected
        if got:
            sd = math.sqrt(1 / got + var_ref / (expected * expected))
            low, high = w * math.exp(-Z95 * sd), w * math.exp(Z95 * sd)
        else:
            low, high = 0.0, 3 / expected
        weights.append(float(min(w, 1.0)))
        ranges.append((float(max(0.0, min(low, 1.0))), float(min(1.0, high))))
    return RampFit(tuple(weights), tuple(ranges), "fitted", observed, len(tenured_ids))
