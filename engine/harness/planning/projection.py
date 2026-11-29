"""The projected roster: who is on each team over the horizon, and what they carry and source.

`positions_at` turns the people on the roster at T and the pending requisitions into positions.
A person already employed is one atom (their start, certain). A requisition is a start-date
distribution: planned start plus the delay, conditioned on the wait so far, each atom a possible
start with its probability (what remains is "no start within the follow-up", never a start).
Attrition is a constant monthly hazard per role, running from T for people already employed and
from the start for a hire. A departure is backfilled as the role's history shows (`Replacement`):
with its probability, after its delay, the new hire entering at tenure zero; departures already
open at T are given their expected backfill, and expansion requisitions are separate.

`project` evaluates the positions over the periods, day by day. Without an rng it is the
expectation (each atom weighted by its probability and its survival, backfills by renewal); with
one it draws a start for each requisition, a last day for each person and a backfill for each
departure. Heads and carrying-ramped heads are counted at the last day of the period (the
contract's month-end convention). Sourcing exposure integrates over the days employed in the
period: each day carries the ramp weight of its tenure month, and the sum is over the days in
the month, so a hire three days before month end contributes three days at the starting weight and
a rep leaving on the 30th contributes thirty. A role whose ramp is not estimated uses the stated
prior (`priors.RAMP_PRIOR_WEIGHTS`); the periods in which someone is still inside the unknown ramp
are marked in `Projection.filled`, and nothing else is affected.
"""

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from .assumptions import Replacement, RequisitionStart
from .clock import add_months_date
from .priors import RAMP_PRIOR_WEIGHTS
from .roster import DAYS_PER_MONTH, Assignment, RampCurve, Vacancy, month_bounds

RAMP_MONTHS = 12
TAIL_WINDOW_DAYS = 91
TAIL_STEP_DAYS = 7
TAIL_HORIZON_DAYS = 1100


@dataclass(frozen=True)
class Period:
    label: str  # YYYY-MM
    start: date  # first day of the period (after T for a stub)
    end: date  # last day of the period (a month end)
    days: int
    days_in_month: int

    @property
    def share(self) -> float:
        return self.days / self.days_in_month


def make_periods(as_of: date, horizon_months: int) -> tuple[Period, ...]:
    """The rest of T's month (if T is not a month end), then `horizon_months` whole months."""
    out = []
    y, m = as_of.year, as_of.month
    for k in range(
        -1 if as_of != month_bounds(f"{y:04d}-{m:02d}")[1] else 0, horizon_months
    ):
        yy, mm = divmod(y * 12 + m - 1 + k + 1, 12)
        label = f"{yy:04d}-{mm + 1:02d}"
        first, last = month_bounds(label)
        begin = max(first, as_of + timedelta(days=1))
        out.append(Period(label, begin, last, (last - begin).days + 1, last.day))
    return tuple(out)


@dataclass(frozen=True)
class Position:
    role: str
    team: str
    segment: str | None
    atoms: tuple[tuple[date, float], ...]  # (start, probability); the rest never starts
    origin: date | None  # attrition clock starts here; None: at each atom's start
    req_id: str | None = None


@dataclass(frozen=True)
class Projection:
    periods: tuple[Period, ...]
    ramped: dict[str, np.ndarray]  # team -> carrying-ramped heads at period end
    heads: dict[str, np.ndarray]  # team -> heads at period end
    sourcing: dict[
        tuple[str, str | None], np.ndarray
    ]  # (role, segment) -> ramp-weighted person-months
    filled: dict[tuple[str, str | None], np.ndarray] = field(
        default_factory=dict
    )  # (role, segment) -> period used the prior ramp (a person still inside the unknown ramp)
    flags: tuple[str, ...] = field(default=())


def requisition_atoms(
    req: RequisitionStart, as_of: date
) -> tuple[tuple[tuple[date, float], ...], str | None]:
    """Possible start dates and their probabilities given the wait so far, and a note if it cannot say."""
    planned = date.fromisoformat(req.planned_start)
    elapsed = max(0, (as_of - planned).days)
    delay = req.delay
    s_now = delay.survival_at(elapsed) if elapsed > 0 else 1.0
    if s_now <= 1e-12:
        return (), (
            f"requisition {req.req_id} has waited {elapsed} days, beyond every observed delay "
            f"({delay.max_followup}): no start is assumed within the horizon"
        )
    atoms, before = [], s_now
    for day, surv in zip(delay.days, delay.survival, strict=True):
        if day < elapsed or (elapsed > 0 and day == elapsed):
            continue
        mass = before - surv
        if mass > 0:
            atoms.append((planned + timedelta(days=int(day)), mass / s_now))
        before = surv
    # Unresolved mass is not "never starts": past the observed delays it continues at the constant
    # hazard of the last supported quarter, in weekly steps to the end of the projection.
    end_day = max(int(delay.max_followup), elapsed)
    window_start = max(0, int(delay.max_followup) - TAIL_WINDOW_DAYS)
    s_a, s_end = (
        delay.survival_at(window_start),
        delay.survival_at(int(delay.max_followup)),
    )
    note = None
    if before > 1e-9:
        h = (
            float(np.log(s_a / s_end) / (delay.max_followup - window_start))
            if s_end > 1e-12 and s_a > s_end and delay.max_followup > window_start
            else 0.0
        )
        if h > 0:
            day = end_day
            while day + TAIL_STEP_DAYS <= TAIL_HORIZON_DAYS:
                mass = before * (1 - np.exp(-h * TAIL_STEP_DAYS))
                day += TAIL_STEP_DAYS
                atoms.append((planned + timedelta(days=day), mass / s_now))
                before -= mass
            note = (
                f"requisition {req.req_id}: {before / s_now:.0%} of the start mass lies past the observed "
                f"delays ({delay.max_followup} days); it continues at a constant hazard of {h:.4f} a day, "
                "the rate over the last supported quarter (assumed)"
            )
        else:
            note = f"requisition {req.req_id}: no start hazard is observed in the last supported quarter; the unresolved mass never starts"
    return tuple(atoms), note


def positions_at(
    people: Sequence[Assignment],
    requisitions: Sequence[RequisitionStart],
    as_of: date,
    team_segment: Mapping[str, str | None] | None = None,
) -> tuple[tuple[Position, ...], tuple[str, ...]]:
    team_segment = dict(team_segment or {})
    for a in people:
        if a.role == "AE" and a.segment and a.end is None:
            team_segment.setdefault(a.team, a.segment)
    out = [
        Position(
            a.role,
            a.team,
            a.segment or team_segment.get(a.team),
            ((a.start, 1.0),),
            as_of,
        )
        for a in people
        if a.end is None and a.start <= as_of
    ]
    flags = []
    for r in requisitions:
        atoms, note = requisition_atoms(r, as_of)
        if note:
            flags.append(note)
        out.append(
            Position(
                r.role,
                r.team,
                r.segment or team_segment.get(r.team),
                atoms,
                None,
                r.req_id,
            )
        )
    return tuple(out), tuple(flags)


class _Grid:
    """The projection's days, T + 1 through the last period's end, and what accumulates on them."""

    def __init__(self, periods, carry_ramp, source_ramps):
        self.periods = periods
        self.first = periods[0].start
        self.n = (periods[-1].end - self.first).days + 1
        self.ords = self.first.toordinal() + np.arange(self.n)
        self.period_of = np.empty(self.n, dtype=int)
        for p, per in enumerate(periods):
            lo = (per.start - self.first).days
            self.period_of[lo : (per.end - self.first).days + 1] = p
        self.ends = np.array([(per.end - self.first).days for per in periods])
        self.month_days = np.array([per.days_in_month for per in periods], dtype=float)
        curves = [
            carry_ramp,
            RampCurve(RAMP_PRIOR_WEIGHTS),
            *(c for c in source_ramps.values() if c),
        ]
        self.kmax = max(RAMP_MONTHS, *(len(c.weights) for c in curves)) + 1
        self.carry = carry_ramp
        self.source_ramps = source_ramps
        self.prior = RampCurve(RAMP_PRIOR_WEIGHTS)
        self.ramped: dict[str, np.ndarray] = {}
        self.heads: dict[str, np.ndarray] = {}
        self.sourcing: dict[tuple[str, str | None], np.ndarray] = {}
        self.filled: dict[tuple[str, str | None], np.ndarray] = {}

    def index(self, day: date) -> int:
        return (day - self.first).days

    def _weights(self, curve: RampCurve) -> np.ndarray:
        return np.array([curve.weight(k) for k in range(self.kmax + 2)])

    def add(self, team, role, segment, start: date, alive: np.ndarray):
        """One person's presence (probability, by day) from `start`, with their tenure and ramps."""
        if not alive.any():
            return
        bounds = np.array(
            [add_months_date(start, k).toordinal() for k in range(self.kmax + 1)]
        )
        tenure = np.searchsorted(bounds, self.ords, side="right")
        P = len(self.periods)
        at_end = alive[self.ends]
        end_tenure = tenure[self.ends]
        self.heads.setdefault(team, np.zeros(P))[:] += at_end
        self.ramped.setdefault(team, np.zeros(P))[:] += (
            at_end * self._weights(self.carry)[end_tenure]
        )
        key = (role, segment)
        curve = self.source_ramps.get(role)
        if curve is None:  # the ramp is not estimated: the stated prior, marked
            self.filled.setdefault(key, np.zeros(P, dtype=bool))[:] |= (at_end > 0) & (
                end_tenure <= RAMP_MONTHS
            )
            curve = self.prior
        daily = alive * self._weights(curve)[tenure]
        arr = self.sourcing.setdefault(key, np.zeros(P))
        arr += np.bincount(self.period_of, weights=daily, minlength=P) / self.month_days


def _backfill_density(h: float, rep: Replacement, n: int) -> np.ndarray:
    """Expected backfill starts j days after a person's origin, per person: the chance of the last
    day falling a days out (`exp(-h a) - exp(-h (a + 1))`) convolved with the delay distribution,
    times the probability of a backfill. Index j >= 1; a backfill starts after the last day."""
    pmf = np.zeros(max(rep.days, default=0) + 1)
    for d, w in zip(rep.days, rep.weights, strict=True):
        pmf[d] += w
    a = np.arange(n + len(pmf))
    dep = np.exp(-h * a) - np.exp(-h * (a + 1))
    return rep.probability * np.convolve(dep, pmf)[:n]


def _sample_delay(rep: Replacement, rng, after: int = 0) -> int | None:
    """A delay in days beyond `after` already waited, given the replacement has not come yet (None: never)."""
    p = rep.probability
    mass = [(d, p * w) for d, w in zip(rep.days, rep.weights, strict=True) if d > after]
    if not mass:
        return None
    waited = p * sum(
        w for d, w in zip(rep.days, rep.weights, strict=True) if d <= after
    )
    u = rng.random() * (1.0 - waited)
    for d, m in mass:
        if u < m:
            return d
        u -= m
    return None


def project(
    positions: Sequence[Position],
    periods: Sequence[Period],
    attrition: Mapping[str, float],
    carry_ramp: RampCurve,
    source_ramps: Mapping[str, RampCurve | None],
    rng: np.random.Generator | None = None,
    replacement: Mapping[str, Replacement] | None = None,
    vacancies: Sequence[Vacancy] = (),
) -> Projection:
    """Each position's presence day by day: heads and carrying-ramped heads at each period's end,
    sourcing as ramp-weighted days over the days in the month.

    A person leaves on the last day they work (an exponential time at the role's hazard); with
    `replacement`, a departure is backfilled with the role's probability after the role's delay,
    the new hire entering at tenure zero and subject to the same hazard. Without an rng the
    expectation is taken: starts are spread by their probability, replacement starts follow from
    the departure density convolved with the delay (a renewal, solved day by day)."""
    replacement = replacement or {}
    grid = _Grid(periods, carry_ramp, source_ramps)
    H = grid.n
    days = np.arange(H)
    pending: dict[
        tuple, np.ndarray
    ] = {}  # (team, role, segment) -> expected hires by start day
    for pos in positions:
        h = attrition[pos.role] / DAYS_PER_MONTH
        rep = replacement.get(pos.role)
        atoms = pos.atoms
        if (
            rng is not None
        ):  # one start (or none) per requisition, one departure per position
            u, chosen = rng.random(), ()
            for atom in atoms:
                if u < atom[1]:
                    chosen = ((atom[0], 1.0),)
                    break
                u -= atom[1]
            atoms = chosen
        for start, prob in atoms:
            origin = pos.origin or start
            if rng is None:
                since = grid.index(origin)
                alive = (
                    prob
                    * np.exp(-h * np.maximum(days - since, 0))
                    * (days >= grid.index(start))
                )
                grid.add(pos.team, pos.role, pos.segment, start, alive)
                if rep is not None and rep.probability > 0:
                    _spawn(pending, pos, grid, h, rep, since, prob)
            else:
                last = (
                    origin + timedelta(days=int(rng.exponential(1.0 / h)))
                    if h > 0
                    else None
                )
                grid.add(
                    pos.team, pos.role, pos.segment, start, _interval(grid, start, last)
                )
                if rep is not None and last is not None:
                    _chain(grid, pos, last, h, rep, rng)
    for v in vacancies:
        rep = replacement.get(v.role)
        if rep is None or rep.probability <= 0:
            continue
        elapsed = (periods[0].start - timedelta(days=1) - v.last_day).days
        pos = Position(v.role, v.team, v.segment, (), None)
        if rng is None:
            waited = rep.probability * sum(
                w for d, w in zip(rep.days, rep.weights, strict=True) if d <= elapsed
            )
            mass = np.zeros(H)
            for d, w in zip(rep.days, rep.weights, strict=True):
                at = grid.index(v.last_day) + d
                if d > elapsed and 0 <= at < H:
                    mass[at] += rep.probability * w / (1.0 - waited)
            pending.setdefault((v.team, v.role, v.segment), np.zeros(H))[:] += mass
        elif (k := _sample_delay(rep, rng, elapsed)) is not None:
            _hire(
                grid,
                pos,
                v.last_day + timedelta(days=k),
                attrition[v.role] / DAYS_PER_MONTH,
                rep,
                rng,
            )
    if rng is None:
        for (team, role, segment), expected in pending.items():
            _renew(
                grid,
                team,
                role,
                segment,
                expected,
                attrition[role] / DAYS_PER_MONTH,
                replacement.get(role),
            )
    return Projection(
        tuple(periods), grid.ramped, grid.heads, grid.sourcing, grid.filled
    )


def _interval(grid: _Grid, start: date, last: date | None) -> np.ndarray:
    """1 on each grid day from `start` through `last` (None: through the end), else 0."""
    out = np.zeros(grid.n)
    lo = max(0, grid.index(start))
    hi = grid.n - 1 if last is None else min(grid.n - 1, grid.index(last))
    if lo <= hi:
        out[lo : hi + 1] = 1.0
    return out


def _chain(grid, pos, last, h, rep, rng):
    """After a departure on `last`: maybe a backfill, who may leave and be backfilled in turn."""
    if (
        rng.random() < rep.probability
        and (k := _sample_delay(replace_p(rep), rng)) is not None
    ):
        _hire(grid, pos, last + timedelta(days=k), h, rep, rng)


def replace_p(rep: Replacement) -> Replacement:
    """The delay distribution given a replacement happens: probability 1."""
    return dataclasses.replace(rep, probability=1.0)


def _hire(grid, pos, start, h, rep, rng):
    while start <= grid.first + timedelta(days=grid.n - 1):
        last = start + timedelta(days=int(rng.exponential(1.0 / h))) if h > 0 else None
        grid.add(pos.team, pos.role, pos.segment, start, _interval(grid, start, last))
        if last is None or rng.random() >= rep.probability:
            return
        k = _sample_delay(replace_p(rep), rng)
        if k is None:
            return
        start = last + timedelta(days=k)


def _spawn(pending, pos, grid, h, rep, since, prob):
    """Expected backfill starts of one position's departure, by start day, into `pending`."""
    spawn = prob * _backfill_density(h, rep, grid.n + since + 1)
    at = since + np.arange(len(spawn))
    ok = (at >= 0) & (at < grid.n)
    key = (pos.team, pos.role, pos.segment)
    pending.setdefault(key, np.zeros(grid.n))[at[ok]] += spawn[ok]


def _renew(grid, team, role, segment, expected, h, rep):
    """Cohorts of hires by start day, each presence-weighted and spawning the backfills of its own
    departures, forward in time (a renewal equation)."""
    H = grid.n
    expected = expected.copy()
    spawn = _backfill_density(h, rep, H) if rep and rep.probability > 0 else None
    days = np.arange(H)
    for d in range(H):
        m = expected[d]
        if m < 1e-12:
            continue
        start = grid.first + timedelta(days=d)
        grid.add(
            team,
            role,
            segment,
            start,
            m * np.exp(-h * np.maximum(days - d, 0)) * (days >= d),
        )
        if spawn is not None:
            expected[d + 1 :] += m * spawn[1 : H - d]
