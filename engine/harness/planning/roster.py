"""People and their capacity: assignments, exposure, sourcing ramp, attrition, start delay.

Everything is read off `RosterObservations` as known at K and as of T. A person is not
collapsed to their latest role: observations are turned into assignment intervals (a row
holds from its effective date until the next observation of that person), consecutive rows
with the same role, team and segment merge, and a departure ends the assignment held at the
time. Exposure, sourcing and attrition then intersect these intervals with each window, so a
BDR promoted to AE contributes BDR exposure and sourcing before the promotion and AE after.
Tenure for a ramp is measured from the start of the assignment.

Sourcing ramp (`fit_ramp`): person-month counts are fitted directly, not split by days. The
expected count of a person-month is the sum over tenure bins of (days in the bin that month) x
(rate of the bin), Poisson, with a segment effect on the level and a few declared tenure bins
plus the tenured rate; a weak ridge pulls each bin's log rate toward its neighbor. Ratios to
the tenured rate are not clipped. Months in which a person held two assignments are left out
and counted. Ranges come from a bootstrap of persons.
"""

import calendar
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from engine.harness.contract.snapshot import (
    PendingRequisition,
    RosterObservations,
    Snapshot,
)

from . import priors
from .assumptions import Replacement, RequisitionStart, StartDelay
from .clock import add_months_date, as_date, check_clocks, iso_instant

DAYS_PER_MONTH = 30.4375
Z95 = 1.959964
DAY = timedelta(days=1)


def to_day(x) -> date:
    return date.fromisoformat(str(as_date(x)))


def month_bounds(label: str) -> tuple[date, date]:
    y, m = int(label[:4]), int(label[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


# ---- assignments -------------------------------------------------------------------------


@dataclass(frozen=True)
class Assignment:
    """One person in one role and team over [start, end]; end None while it holds."""

    person_id: str
    role: str
    team: str
    segment: str | None
    start: date
    end: date | None
    employed_since: date
    departed: bool  # the end is a departure, not a move
    planned_start: (
        date | None
    )  # of the requisition behind the hire, on the first assignment


Person = Assignment  # the old name: an assignment is what a person is, at a time


def assignments_at(
    roster: RosterObservations, as_of, known_at
) -> tuple[Assignment, ...]:
    """Assignment intervals as the system knew them at K, up to T."""
    T, K = to_day(as_of), iso_instant(known_at)
    rows_of = defaultdict(list)
    for r in roster.rows:
        if r.recorded_at <= K and date.fromisoformat(r.effective_at[:10]) <= T:
            rows_of[r.person_id].append(r)
    out = []
    for pid, rows in rows_of.items():
        rows.sort(key=lambda r: (r.effective_at, r.recorded_at))
        latest = {}
        for r in rows:  # the later recording of the same effective date wins
            latest[r.effective_at] = r
        rows = list(latest.values())
        since = date.fromisoformat(rows[0].start_date)
        if since > T:
            continue
        runs = []  # merged (key, first row date, last row)
        for r in rows:
            key = (r.role, r.team, r.segment)
            begin = max(date.fromisoformat(r.effective_at[:10]), since)
            if runs and runs[-1][0] == key:
                runs[-1][2] = r
            else:
                runs.append([key, begin, r])
        for i, (key, begin, last) in enumerate(runs):
            if i + 1 < len(runs):
                end, departed = runs[i + 1][1] - DAY, False
            else:
                gone = date.fromisoformat(last.end_date) if last.end_date else None
                end, departed = (gone, True) if gone and gone <= T else (None, False)
            planned = (
                date.fromisoformat(rows[0].planned_start)
                if rows[0].planned_start and i == 0
                else None
            )
            out.append(
                Assignment(
                    pid, key[0], key[1], key[2], begin, end, since, departed, planned
                )
            )
    return tuple(out)


people_at = assignments_at


def tenure_month(start: date, on: date) -> int:
    """1 in the first anniversary month, 0 before the start."""
    if on < start:
        return 0
    k = (on.year - start.year) * 12 + on.month - start.month
    if add_months_date(start, k) > on:
        k -= 1
    return k + 1


# ---- exposure ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class RampCurve:
    """Share of a fully ramped person's output by tenure month 1, 2, ...; 1 after the last."""

    weights: tuple[float, ...]

    def weight(self, tenure: int) -> float:
        if tenure < 1:
            return 0.0
        return self.weights[tenure - 1] if tenure <= len(self.weights) else 1.0


@dataclass(frozen=True, eq=False)
class Exposure:
    teams: tuple[str, ...]
    months: tuple[str, ...]
    person_days: np.ndarray  # (team, month): days employed
    ramped_days: np.ndarray  # (team, month): days weighted by the ramp curve
    heads_at_month_end: np.ndarray
    ramped_at_month_end: (
        np.ndarray
    )  # ramp weight at the last day, summed: the month-end convention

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
    at_end = np.zeros(shape)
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
                at_end[t, mi] += ramp.weight(tenure_month(p.start, last))
    return Exposure(tuple(teams), tuple(months), person_days, ramped, heads, at_end)


# ---- attrition ---------------------------------------------------------------------------------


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


def departure_probability(hazard: float, exposure_months: float) -> float:
    """Chance of leaving over an exposure: 1 - exp(-hazard x exposure)."""
    return 1.0 - math.exp(-hazard * exposure_months)


def fit_attrition(
    roster, as_of, known_at, since, role: str = "AE", team: str | None = None
) -> AttritionFit:
    """Departures from `role` assignments dated within [since, T] over their person-months."""
    T, first = to_day(as_of), to_day(since)
    chosen = [
        a
        for a in assignments_at(roster, as_of, known_at)
        if a.role == role and team in (None, a.team)
    ]
    departures = sum(
        1 for a in chosen if a.departed and a.end is not None and first <= a.end <= T
    )
    days = 0
    for a in chosen:
        lo, hi = max(a.start, first), min(a.end or T, T)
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


# ---- replacement of departures ---------------------------------------------------------------------


def match_replacements(
    people: Sequence[Assignment], window_days: int
) -> tuple[list[tuple[Assignment, Assignment]], list[Assignment]]:
    """Departures paired with the start that backfilled them, and the departures left unpaired.

    A backfill is a hire (the first assignment of someone new) in the same team and role, with no
    requisition behind it (`planned_start` empty: a requisition's start is an expansion, whatever
    it follows), within `window_days` after a departure's last day. Starts are taken in order,
    each paired with the nearest earlier departure not yet paired, so a departure has at most one
    replacement and a start replaces at most one departure."""
    departures = defaultdict(list)
    for a in people:
        if a.departed and a.end is not None:
            departures[(a.team, a.role)].append(a)
    starts = sorted(
        (a for a in people if a.start == a.employed_since and a.planned_start is None),
        key=lambda a: a.start,
    )
    pairs, matched = [], set()
    for hire in starts:
        open_ = [
            d
            for d in departures[(hire.team, hire.role)]
            if id(d) not in matched
            and d.end < hire.start <= d.end + timedelta(days=window_days)
        ]
        if open_:
            nearest = max(open_, key=lambda d: d.end)
            matched.add(id(nearest))
            pairs.append((nearest, hire))
    unpaired = [d for ds in departures.values() for d in ds if id(d) not in matched]
    return pairs, unpaired


def fit_replacement(
    roster,
    as_of,
    known_at,
    since,
    role: str,
    window_days: int = priors.REPLACEMENT_WINDOW_DAYS,
    min_departures: int = priors.REPLACEMENT_MIN_DEPARTURES,
) -> Replacement:
    """Chance a departure is backfilled, and the days to the backfill, from departures in
    [since, T]. A departure still inside the window is censored at its follow-up (Kaplan-Meier), not
    counted as unreplaced. A role with fewer than `min_departures` departures pools both roles;
    fewer than that overall raises ValueError."""
    T, first = to_day(as_of), to_day(since)
    people = assignments_at(roster, as_of, known_at)
    pairs, unpaired = match_replacements(people, window_days)
    delay_of = {id(d): (h.start - d.end).days for d, h in pairs}
    everyone = [d for d, _ in pairs if first <= d.end <= T] + [
        d for d in unpaired if first <= d.end <= T
    ]
    for source, chosen in (
        (role, [d for d in everyone if d.role == role]),
        ("all roles", everyone),
    ):
        if len(chosen) >= min_departures:
            break
    else:
        raise ValueError(
            f"fewer than {min_departures} departures since {first}: no replacement can be estimated"
        )
    done = [delay_of[id(d)] for d in chosen if id(d) in delay_of]
    follow = [
        min((T - d.end).days, window_days) for d in chosen if id(d) not in delay_of
    ]
    days, surv, _ = _km(done, follow)
    survival = surv[-1] if surv else 1.0
    prev, weights = 1.0, []
    for s in surv:
        weights.append(prev - s)
        prev = s
    total = sum(weights)
    return Replacement(
        1.0 - survival,
        days,
        tuple(w / total for w in weights) if total > 0 else (),
        len(chosen),
        len(done),
        sum(1 for f in follow if f < window_days),
        source,
        window_days,
    )


@dataclass(frozen=True)
class Vacancy:
    """A departure not yet replaced as of T, still inside the replacement window."""

    role: str
    team: str
    segment: str | None
    last_day: date


def open_vacancies(
    people: Sequence[Assignment], as_of, replacement: Mapping[str, Replacement]
) -> tuple[Vacancy, ...]:
    T = to_day(as_of)
    out = []
    for d in match_replacements(
        people, max((r.window_days for r in replacement.values()), default=0)
    )[1]:
        rep = replacement.get(d.role)
        if rep is not None and d.end <= T and (T - d.end).days < rep.window_days:
            out.append(Vacancy(d.role, d.team, d.segment, d.end))
    return tuple(out)


# ---- time to start from the planned start -------------------------------------------------------


def _km(
    done: list[int], open_: list[int]
) -> tuple[tuple[int, ...], tuple[float, ...], int]:
    times = sorted(set(done))
    s, days, surv = 1.0, [], []
    for t in times:
        at_risk = sum(1 for d in done if d >= t) + sum(1 for e in open_ if e >= t)
        s *= 1.0 - sum(1 for d in done if d == t) / at_risk
        days.append(t)
        surv.append(s)
    return tuple(days), tuple(surv), max([*done, *open_], default=0)


def survival_median(days, survival) -> int | None:
    """The first day the survival is at or below one half; None when it never gets there (unidentified)."""
    return next((d for d, p in zip(days, survival, strict=True) if p <= 0.5), None)


def fit_start_delay(
    roster,
    pending: tuple[PendingRequisition, ...],
    as_of,
    known_at,
    role: str | None = None,
    min_completed: int = 5,
) -> StartDelay | None:
    """Kaplan-Meier of start minus planned start (completed hires), with requisitions still open
    censored at their wait so far. By role when the role has `min_completed` hires, else all roles;
    None when even all roles have fewer."""
    T = to_day(as_of)
    done_by: dict[str, list[int]] = defaultdict(list)
    for a in assignments_at(roster, as_of, known_at):
        if a.planned_start is not None and a.start == a.employed_since:
            done_by[a.role].append(max(0, (a.start - a.planned_start).days))
    open_by: dict[str, list[int]] = defaultdict(list)
    for r in pending:
        elapsed = (T - date.fromisoformat(r.planned_start)).days
        if elapsed >= 0:
            open_by[r.role].append(elapsed)
    pools = []
    if role is not None:
        pools.append((role, done_by[role], open_by[role]))
    pools.append(
        (
            "all roles",
            [d for v in done_by.values() for d in v],
            [e for v in open_by.values() for e in v],
        )
    )
    for name, done, open_ in pools:
        if len(done) >= min_completed:
            days, surv, follow = _km(done, open_)
            return StartDelay(days, surv, len(done), len(open_), name, follow)
    return None


def requisition_starts(
    reqs: tuple[PendingRequisition, ...],
    roster,
    as_of,
    known_at,
    min_completed: int = 5,
) -> tuple[RequisitionStart, ...] | None:
    """Each requisition with the delay distribution for its role; None below the minimum of completed hires."""
    T = to_day(as_of)
    out = []
    for r in reqs:
        delay = fit_start_delay(roster, reqs, as_of, known_at, r.role, min_completed)
        if delay is None:
            return None
        elapsed = max(0, (T - date.fromisoformat(r.planned_start)).days)
        out.append(
            RequisitionStart(r.req_id, r.team, r.role, r.planned_start, elapsed, delay)
        )
    return tuple(out)


def draw_starts(
    req: RequisitionStart, rng: np.random.Generator, n: int, as_of
) -> np.ndarray:
    """Start dates given the wait so far: the delay is drawn from its distribution conditioned on
    exceeding `elapsed_days`. A draw beyond the supported follow-up is NaT (not knowable)."""
    delay = req.delay
    s_now = delay.survival_at(req.elapsed_days) if req.elapsed_days > 0 else 1.0
    out = np.full(n, np.datetime64("NaT", "D"))
    if s_now <= 0:
        return out
    target = rng.random(n) * s_now
    days = np.array(delay.days)
    surv = np.array(delay.survival)
    for i, u in enumerate(target):
        ok = np.flatnonzero((surv <= u) & (days > req.elapsed_days))
        if len(ok):
            out[i] = np.datetime64(
                date.fromisoformat(req.planned_start)
                + timedelta(days=int(days[ok[0]])),
                "D",
            )
    return out


# ---- sourcing person-months and the ramp ----------------------------------------------------------


class MaskedSourcing(ValueError):
    """`sourced_by_person` is masked for people who would be used."""


DEFAULT_BINS = (
    (1, 1),
    (2, 3),
    (4, 6),
    (7, 12),
)  # tenure months; the tenured rate is month 13 on


@dataclass(frozen=True, eq=False)
class PersonMonths:
    """One row per person-month of one role: count, days in each tenure bin (last column: tenured)."""

    person: np.ndarray  # index of the person
    month: np.ndarray
    y: np.ndarray
    days: np.ndarray  # (rows, bins + 1)
    group: np.ndarray  # segment (or team) code
    groups: tuple[str, ...]
    bins: tuple[tuple[int, int], ...]
    mixed_months: int
    n_persons: int


def person_months(
    snapshot: Snapshot,
    as_of,
    known_at,
    role: str,
    bins=DEFAULT_BINS,
    segment: str | None = None,
) -> PersonMonths:
    T = to_day(check_clocks(as_of, known_at)[0])
    sourced = snapshot.sourced_by_person
    row_of = {p: i for i, p in enumerate(snapshot.persons)}
    mine = defaultdict(list)
    for a in assignments_at(snapshot.roster, as_of, known_at):
        if a.person_id in row_of:
            mine[a.person_id].append(a)
    window = [
        (i, *month_bounds(m))
        for i, m in enumerate(snapshot.months)
        if month_bounds(m)[1] <= T
    ]
    rows, groups, mixed = [], [], 0
    persons = sorted(
        pid for pid, asg in mine.items() if any(a.role == role for a in asg)
    )
    for pi, pid in enumerate(persons):
        if sourced.missing[row_of[pid]].any():
            raise MaskedSourcing("sourced_by_person is masked")
        for mi, first, last in window:
            held = [
                a
                for a in mine[pid]
                if a.start <= last and (a.end is None or a.end >= first)
            ]
            if not held:
                continue
            if len(held) > 1:
                mixed += any(a.role == role for a in held)
                continue
            a = held[0]
            if a.role != role or segment not in (None, a.segment):
                continue
            lo, hi = max(first, a.start), last if a.end is None else min(last, a.end)
            bounds = [add_months_date(a.start, k) for k in range(14)]
            d = [
                max(0, (min(hi, bounds[b1] - DAY) - max(lo, bounds[b0 - 1])).days + 1)
                for b0, b1 in bins
            ]
            d.append(max(0, (hi - max(lo, bounds[12])).days + 1))
            if sum(d) == 0:
                continue
            label = a.segment or a.team
            if label not in groups:
                groups.append(label)
            rows.append(
                (pi, mi, float(sourced.values[row_of[pid], mi]), d, groups.index(label))
            )
    if not rows:
        return PersonMonths(
            *(np.zeros(0) for _ in range(3)),
            np.zeros((0, len(bins) + 1)),
            np.zeros(0, int),
            (),
            tuple(bins),
            mixed,
            len(persons),
        )
    person, month, y, days, group = zip(*rows, strict=True)
    return PersonMonths(
        np.array(person), np.array(month), np.array(y), np.array(days, float), np.array(group),
        tuple(groups), tuple(bins), mixed, len(persons),
    )  # fmt: skip


def tenured_rate(
    pm: PersonMonths, months: list[int] | None = None
) -> tuple[float, float]:
    """(sourced, person-months) over rows lying wholly in the tenured state (every day tenured).
    `months` may repeat a month (a bootstrap resample): it then counts that many times."""
    if not len(pm.y):
        return 0.0, 0.0
    whole = (pm.days[:, :-1].sum(axis=1) == 0) & (pm.days[:, -1] > 0)
    w = np.ones(len(pm.y))
    if months is not None:
        w = np.bincount(
            np.asarray(months, dtype=int), minlength=int(pm.month.max()) + 1
        )[pm.month].astype(float)
    return float((pm.y * w)[whole].sum()), float(
        (pm.days[:, -1] * w)[whole].sum()
    ) / DAYS_PER_MONTH


def _profile(gamma, pm: PersonMonths, w: np.ndarray, lam: float) -> float:
    rho = np.append(np.exp(gamma), 1.0)
    base = pm.days @ rho
    num = np.bincount(pm.group, w * pm.y, minlength=len(pm.groups))
    den = np.bincount(pm.group, w * base, minlength=len(pm.groups))
    alpha = np.where(den > 0, num / np.where(den > 0, den, 1.0), 0.0)
    mu = alpha[pm.group] * base
    ll = float(
        np.sum(w * np.where(pm.y > 0, pm.y * np.log(np.where(mu > 0, mu, 1.0)), 0.0))
        - np.sum(w * mu)
    )
    return ll - 0.5 * lam * float(np.sum((gamma - np.append(gamma[1:], 0.0)) ** 2))


def _newton(f, x0: np.ndarray, lo=-10.0, hi=5.0, iters=60) -> np.ndarray:
    x, h = x0.copy(), 1e-4
    n = len(x)
    for _ in range(iters):
        fx = f(x)
        g = np.zeros(n)
        H = np.zeros((n, n))
        for i in range(n):
            e = np.zeros(n)
            e[i] = h
            g[i] = (f(x + e) - f(x - e)) / (2 * h)
            H[i, i] = (f(x + e) - 2 * fx + f(x - e)) / h**2
            for j in range(i):
                e2 = np.zeros(n)
                e2[j] = h
                H[i, j] = H[j, i] = (
                    f(x + e + e2) - f(x + e - e2) - f(x - e + e2) + f(x - e - e2)
                ) / (4 * h * h)
        step = (
            np.linalg.solve(H - 1e-6 * np.eye(n), -g) if np.all(np.isfinite(H)) else g
        )
        if not np.all(np.isfinite(step)) or g @ step < 0 and False:
            step = g
        t = 1.0
        while t > 1e-6 and f(np.clip(x + t * step, lo, hi)) < fx - 1e-12:
            t /= 2
        new = np.clip(x + t * step, lo, hi)
        if np.max(np.abs(new - x)) < 1e-7:
            return new
        x = new
    return x


def fit_ratios(
    pm: PersonMonths, weights: np.ndarray | None = None, ridge: float = 1.0
) -> np.ndarray:
    """Ratios of each bin's per-day rate to the tenured rate (Poisson, segment effect, ridge)."""
    w = np.ones(len(pm.y)) if weights is None else weights
    gamma = _newton(lambda g: _profile(g, pm, w, ridge), np.zeros(len(pm.bins)))
    return np.exp(gamma)


@dataclass(frozen=True)
class RampOptions:
    role: str = "AE"
    bins: tuple[tuple[int, int], ...] = DEFAULT_BINS
    min_person_months: float = 6.0  # of information needed in every bin
    min_tenured_person_months: float = 20.0
    ridge: float = 1.0
    boot: int = 100  # person-bootstrap replicates for the ranges (0: none)
    seed: int = 0
    entered: tuple[float, ...] | None = (
        None  # per-month weights entered by hand, if the fit is not supported
    )


@dataclass(frozen=True)
class RampFit:
    bins: tuple[tuple[int, int], ...]
    ratios: tuple[float, ...] | None  # None when there is no honest curve
    ranges: tuple[tuple[float, float], ...]
    weights: (
        tuple[float, ...] | None
    )  # each bin's ratio repeated over its tenure months 1..12
    source: str  # fitted | entered | unavailable
    person_months: tuple[float, ...] = ()
    tenured_person_months: float = 0.0
    reason: str = ""
    mixed_months: int = 0
    groups: tuple[str, ...] = field(default=())


def expand_weights(bins, ratios) -> tuple[float, ...]:
    out = [1.0] * 12
    for (lo, hi), r in zip(bins, ratios, strict=True):
        for m in range(lo, hi + 1):
            out[m - 1] = float(r)
    return tuple(out)


def fit_ramp(
    snapshot: Snapshot, as_of, known_at, options: RampOptions = RampOptions()
) -> RampFit:
    bins = options.bins
    try:
        pm = person_months(snapshot, as_of, known_at, options.role, bins)
    except MaskedSourcing as masked:
        return RampFit(bins, None, (), None, "unavailable", reason=str(masked))
    info = (
        pm.days.sum(axis=0) / DAYS_PER_MONTH if len(pm.y) else np.zeros(len(bins) + 1)
    )
    thin = [
        f"months {lo}-{hi}: {info[i]:.1f}"
        for i, (lo, hi) in enumerate(bins)
        if info[i] < options.min_person_months
    ]
    if info[-1] < options.min_tenured_person_months:
        thin.append(f"tenured: {info[-1]:.1f}")
    if thin:
        why = (
            f"too few person-months to fit the ramp ({'; '.join(thin)}; "
            f"{options.min_person_months:g} needed per bin, {options.min_tenured_person_months:g} tenured)"
        )
        if options.entered:
            return RampFit(
                bins,
                None,
                (),
                tuple(options.entered),
                "entered",
                tuple(info[:-1]),
                float(info[-1]),
                why,
                pm.mixed_months,
            )
        return RampFit(
            bins,
            None,
            (),
            None,
            "unavailable",
            tuple(info[:-1]),
            float(info[-1]),
            why,
            pm.mixed_months,
        )
    ratios = fit_ratios(pm, None, options.ridge)
    ranges: tuple = ()
    if options.boot:
        rng = np.random.default_rng(options.seed)
        draws = []
        for _ in range(options.boot):
            mult = rng.multinomial(
                pm.n_persons, np.full(pm.n_persons, 1 / pm.n_persons)
            )
            draws.append(fit_ratios(pm, mult[pm.person].astype(float), options.ridge))
        lo, hi = np.percentile(draws, [2.5, 97.5], axis=0)
        ranges = tuple((float(a), float(b)) for a, b in zip(lo, hi, strict=True))
    return RampFit(
        bins, tuple(float(r) for r in ratios), ranges, expand_weights(bins, ratios), "fitted",
        tuple(float(x) for x in info[:-1]), float(info[-1]), "", pm.mixed_months, pm.groups,
    )  # fmt: skip
