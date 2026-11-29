"""The required-demand solve: how much top-of-funnel demand a fiscal-year bookings target needs.

One free variable, a scale factor `s >= 0` on future demand from the as-of date: every scaled lane's
arrivals (and MQLs) are multiplied by `s` in every forecast month, so the source mix and the month
shape stay the forecast's own and everything else is held. `scope` restricts the scaled lanes to a
segment, a team or named lanes; the others stay at the forecast. The quantity matched is the
expected fiscal-year bookings of the expectation run (closed actuals, open pipeline, future
production) against the target.

Each evaluation is one expectation run through the engine on a `Prepared` made once. The search
brackets the root (the floor at `s = 0`, the forecast at `s = 1`, doubling above), checks as it goes
that bookings do not fall as `s grows`, and refines with a safeguarded secant (Illinois, with a
bisection step whenever the secant leaves the bracket) to a tolerance in dollars.

Three outcomes, never confused:

* `feasible`: the required demand by lane and month, against the forecast's, with what it yields.
  A target at or below the forecast is reported as already met (`s <= 1`) with the surplus; a target
  at or below the floor (the closed months plus what the open deals are expected to yield with no
  new demand) gives `s = 0` and a surplus, not an error.
* `infeasible`: proven. Bookings stop growing with demand, capacity binds the scaled teams, and the
  target exceeds that ceiling: the ceiling, the shortfall, and the binding teams and months.
* `not_found`: the bracket was not established, bookings fell as demand grew, or the iteration cap
  was reached. It carries the evaluations made and says why. It is never an infeasibility.

Timing is part of the answer: demand added late in the year cannot close inside it, so the solve
reports, per month, the fiscal-year bookings one more arrival adds at the solution.
"""

import dataclasses
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from .engine import run
from .forecast import (
    Forecast,
    ForecastOptions,
    _known_at,
    assemble,
    default_horizon_months,
    fiscal_year_bookings,
)
from .inputs import prepare
from .manifest import MODEL_VERSION, RunManifest, fingerprint, options_fingerprint
from .projection import make_periods

__all__ = ["Binding", "Evaluation", "Scope", "Solve", "solve_required_demand"]

DOUBLINGS = 12  # the bracket grows to 4096 times the forecast before the search gives up
UNLIMITED = 1e6  # demand scale standing for unlimited demand in the infeasibility proof
FULL = 1e-6  # a team is full when its open stock is within this share of its capacity


@dataclass(frozen=True)
class Scope:
    """The lanes whose demand is scaled: those matching every field given (`segment` and `team` as the
    lane key and the snapshot name them; `lanes` by name). `Scope()` is every lane."""

    segment: str | None = None
    team: str | None = None
    lanes: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Evaluation:
    s: float
    bookings: float  # expected fiscal-year bookings, dollars


@dataclass(frozen=True)
class Binding:
    team: str
    months: tuple[str, ...]  # forecast months in which the team's room is fully used


@dataclass(frozen=True, eq=False)
class Solve:
    status: str  # feasible | infeasible | not_found
    reason: str
    fiscal_year: int
    target: float  # dollars
    tolerance: float  # dollars
    scaled_lanes: tuple[str, ...]
    evaluations: tuple[Evaluation, ...]
    base: Forecast  # the forecast as it stands (s = 1)
    floor: float  # fiscal-year bookings at s = 0
    forecast_bookings: float  # at s = 1
    s: float | None = None
    bookings: float | None = None  # at the solution
    solution: Forecast | None = None
    ceiling: float | None = None  # infeasible: bookings under unlimited demand
    ceiling_run: Forecast | None = None
    binding: tuple[Binding, ...] = ()  # infeasible: the scaled teams that are full, and when

    @property
    def shortfall(self) -> float | None:
        return None if self.ceiling is None else self.target - self.ceiling

    @property
    def already_met(self) -> bool:
        return self.status == "feasible" and self.s is not None and self.s <= 1.0

    @property
    def surplus(self) -> float | None:
        """What the current forecast books above the target, when the target is already met."""
        return self.forecast_bookings - self.target if self.already_met else None


def binding_teams(fc: Forecast, lanes: tuple[str, ...]) -> tuple[Binding, ...]:
    """The teams of `lanes` whose room is fully used (open stock at capacity), and the months."""
    teams = {fc.lane_team[fc.lanes.index(lane)] for lane in lanes}
    out = []
    for t, team in enumerate(fc.teams):
        full = np.isfinite(fc.capacity[t]) & (fc.utilization[t] >= 1 - FULL)
        if team in teams and full.any():
            out.append(Binding(team, tuple(m for m, x in zip(fc.months, full) if x)))
    return tuple(out)


def fiscal_year_of(as_of: date, start_month: int) -> int:
    return as_of.year if as_of.month >= start_month else as_of.year - 1


def in_scope(snapshot, scope: Scope) -> list[str]:
    def segment(lane):
        return dict(p.split("=", 1) for p in lane.split(";") if "=" in p).get(
            "segment", "*"
        )

    return [
        lane
        for lane, team in zip(snapshot.lanes, snapshot.lane_team, strict=True)
        if (scope.segment is None or segment(lane) == scope.segment)
        and (scope.team is None or team == scope.team)
        and (scope.lanes is None or lane in scope.lanes)
    ]


class _Search:
    """Evaluations of one prepared run, by scale: the evaluator and the record of what it returned."""

    def __init__(self, snapshot, prep, assumptions, options, manifest, fiscal_year):
        self.snapshot, self.prep, self.assumptions = snapshot, prep, assumptions
        self.options, self.manifest, self.fiscal_year = options, manifest, fiscal_year
        self.evaluations: list[Evaluation] = []

    def at(self, scale: dict | None) -> tuple[Forecast, object]:
        options = dataclasses.replace(self.options, demand_scale=scale)
        r = run(dataclasses.replace(self.prep, options=options), self.assumptions)
        manifest = dataclasses.replace(
            self.manifest,
            options=repr(options),
            options_fingerprint=options_fingerprint(options),
        )
        return assemble(self.prep, r, manifest, self.snapshot), r

    def bookings(self, fc: Forecast) -> float:
        return fiscal_year_bookings(
            fc, self.fiscal_year, self.options.fiscal_year_start_month
        ).total


def solve_required_demand(
    snapshot,
    deals,
    roster,
    assumptions,
    as_of,
    target_cents: int,
    options: ForecastOptions | None = None,
    scope: Scope | None = None,
    *,
    fiscal_year: int | None = None,
    horizon_months: int | None = None,
    tolerance: float = 1.0,
    max_iterations: int = 60,
) -> Solve:
    """The demand scale that makes expected bookings of `fiscal_year` (default: the year `as_of` falls
    in) equal `target_cents`; see the module docstring. `tolerance` is in dollars; `max_iterations`
    caps the evaluations the search makes after the floor and the forecast."""
    options = options or ForecastOptions()
    if options.demand_scale is not None:
        raise ValueError("the solve owns demand_scale: pass options without one")
    scope = scope or Scope()
    T = date.fromisoformat(str(as_of))
    fiscal_year = (
        fiscal_year_of(T, options.fiscal_year_start_month)
        if fiscal_year is None
        else fiscal_year
    )
    horizon = horizon_months or default_horizon_months(
        T, options.fiscal_year_start_month
    )
    known = _known_at(assumptions, T, options)
    prep = prepare(snapshot, deals, roster, T, known, make_periods(T, horizon), options)
    manifest = RunManifest(
        "forecast", str(T), known, MODEL_VERSION, fingerprint(assumptions), repr(options),
        options_fingerprint(options), options.seed, horizon,
    )  # fmt: skip
    search = _Search(snapshot, prep, assumptions, options, manifest, fiscal_year)
    target = target_cents / 100.0

    base, base_run = search.at(None)
    forecast_bookings = search.bookings(base)
    scaled = tuple(
        lane
        for lane in in_scope(snapshot, scope)
        if lane in snapshot.lanes
        and np.isfinite(base_run.demand[snapshot.lanes.index(lane)]).any()
    )

    def scale_of(s: float) -> dict:
        return {lane: s for lane in scaled}

    evaluations = search.evaluations
    evaluations.append(Evaluation(1.0, forecast_bookings))

    def result(status, reason, **kw) -> Solve:
        return Solve(
            status, reason, fiscal_year, target, tolerance, scaled, tuple(evaluations),
            base, floor, forecast_bookings, **kw,
        )  # fmt: skip

    zero, _ = search.at(scale_of(0.0))
    floor = search.bookings(zero)
    evaluations.append(Evaluation(0.0, floor))
    if target <= floor + tolerance:
        return result("feasible", "the target is at or below the floor", s=0.0, bookings=floor, solution=zero)
    if abs(forecast_bookings - target) <= tolerance:
        return result("feasible", "the forecast meets the target", s=1.0, bookings=forecast_bookings, solution=base)

    cache: dict[float, Forecast] = {0.0: zero, 1.0: base}
    value: dict[float, float] = {0.0: floor, 1.0: forecast_bookings}
    calls = 0

    def f(s: float) -> float:
        nonlocal calls
        calls += 1
        cache[s] = search.at(scale_of(s))[0]
        value[s] = search.bookings(cache[s])
        evaluations.append(Evaluation(s, value[s]))
        return value[s]

    def infeasible() -> Solve:
        """Unlimited demand twice over: if bookings stop growing, that is the ceiling under capacity."""
        big = f(UNLIMITED)
        top = f(10 * UNLIMITED)
        ceiling_fc = cache[10 * UNLIMITED]
        if top - big > max(tolerance, 1e-6 * abs(top)):
            return result("not_found", f"bookings still grow with demand at s = {UNLIMITED:g}: no ceiling proven")
        binding = binding_teams(ceiling_fc, scaled)
        if not binding:
            return result("not_found", "bookings stop growing with demand but no scaled team is full")
        if target <= top + max(tolerance, 1e-6 * abs(top)):
            return result("not_found", "the target sits at the ceiling: it needs unbounded demand")
        return result(
            "infeasible", "the target exceeds what unlimited demand yields under capacity",
            ceiling=top, ceiling_run=ceiling_fc, binding=binding,
        )  # fmt: skip

    def solved(s: float) -> Solve:
        return result("feasible", "solved", s=s, bookings=value[s], solution=cache[s])

    lo, hi = (0.0, 1.0) if target < forecast_bookings else (1.0, None)
    if hi is None:
        s = 1.0
        for _ in range(DOUBLINGS):
            if calls >= max_iterations:
                return result("not_found", "the iteration cap was reached while bracketing the target")
            s *= 2
            if f(s) >= target - tolerance:
                hi = s
                break
            if value[s] - value[lo] <= max(tolerance, 1e-6 * abs(value[s])):
                return infeasible()  # more demand added nothing: capacity has the bookings
            lo = s
        if hi is None:
            return infeasible()
    # Illinois on g(s) = bookings - target over [lo, hi]; the weights halve on a repeated side
    glo, ghi, side = value[lo] - target, value[hi] - target, 0
    while True:
        if abs(value[hi] - target) <= tolerance:
            return solved(hi)
        if abs(value[lo] - target) <= tolerance:
            return solved(lo)
        if calls >= max_iterations:
            return result("not_found", f"the iteration cap ({max_iterations}) was reached before the tolerance")
        c = (lo * ghi - hi * glo) / (ghi - glo)
        if not lo < c < hi:
            c = 0.5 * (lo + hi)
        gc = f(c) - target
        if gc < 0:
            lo, glo = c, gc
            if side == -1:
                ghi /= 2
            side = -1
        else:
            hi, ghi = c, gc
            if side == 1:
                glo /= 2
            side = 1
