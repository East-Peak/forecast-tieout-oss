"""The projected roster: who is on each team over the horizon, and what they carry and source.

`positions_at` turns the people on the roster at T and the pending requisitions into positions.
A person already employed is one atom (their start, certain). A requisition is a start-date
distribution: planned start plus the delay, conditioned on the wait so far, each atom a possible
start with its probability (what remains is "no start within the follow-up", never a start).
Attrition is a constant monthly hazard per role, running from T for people already employed and
from the start for a hire.

`project` evaluates the positions over the periods. Without an rng it is the expectation (each
atom weighted by its probability and its survival); with one it draws a start for each
requisition and a departure for each position. Both use the month-end convention of the
contract: heads and carrying-ramped heads are counted at the last day of the period, and sourcing
exposure is the ramp weight at that day times the period's share of a month. A role whose ramp is
not estimated uses the stated prior (`priors.RAMP_PRIOR_WEIGHTS`); the periods in which someone is
still inside the unknown ramp are marked in `Projection.filled`, and nothing else is affected.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from .assumptions import RequisitionStart
from .priors import RAMP_PRIOR_WEIGHTS
from .roster import DAYS_PER_MONTH, Assignment, RampCurve, month_bounds, tenure_month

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
            Position(r.role, r.team, team_segment.get(r.team), atoms, None, r.req_id)
        )
    return tuple(out), tuple(flags)


def _months(a: date, b: date) -> float:
    return max(0.0, (b - a).days / DAYS_PER_MONTH)


def project(
    positions: Sequence[Position],
    periods: Sequence[Period],
    attrition: Mapping[str, float],
    carry_ramp: RampCurve,
    source_ramps: Mapping[str, RampCurve | None],
    rng: np.random.Generator | None = None,
) -> Projection:
    P = len(periods)
    ramped: dict[str, np.ndarray] = {}
    heads: dict[str, np.ndarray] = {}
    sourcing: dict[tuple[str, str | None], np.ndarray] = {}
    filled: dict[tuple[str, str | None], np.ndarray] = {}
    prior = RampCurve(RAMP_PRIOR_WEIGHTS)
    for pos in positions:
        h = attrition[pos.role] / DAYS_PER_MONTH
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
            gone = None
            if rng is not None:
                gone = (
                    origin + timedelta(days=int(rng.exponential(1.0 / h)))
                    if h > 0
                    else None
                )
            for p, per in enumerate(periods):
                if per.end < start or (gone is not None and per.end >= gone):
                    continue
                alive = (
                    prob
                    if rng is not None
                    else prob * float(np.exp(-h * max(0, (per.end - origin).days)))
                )
                tenure = tenure_month(start, per.end)
                heads.setdefault(pos.team, np.zeros(P))[p] += alive
                ramped.setdefault(pos.team, np.zeros(P))[p] += (
                    alive * carry_ramp.weight(tenure)
                )
                key = (pos.role, pos.segment)
                arr = sourcing.setdefault(key, np.zeros(P))
                curve = source_ramps.get(pos.role)
                if curve is None:  # the ramp is not estimated: the stated prior, marked
                    if tenure <= RAMP_MONTHS:
                        filled.setdefault(key, np.zeros(P, dtype=bool))[p] = True
                    weight = prior.weight(tenure)
                else:
                    weight = curve.weight(tenure)
                arr[p] += alive * weight * per.share
    return Projection(tuple(periods), ramped, heads, sourcing, filled)
