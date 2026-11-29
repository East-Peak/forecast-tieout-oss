"""The required-demand solve: how much top-of-funnel demand a fiscal-year bookings target needs.

One free variable, a scale factor `s >= 0` on future demand from the as-of date: every scaled lane's
arrivals (and MQLs) are multiplied by `s` in every forecast month, so the source mix and the month
shape stay the forecast's own and everything else is held. `scope` restricts the scaled lanes to a
segment, a team or named lanes; the others stay at the forecast. The quantity matched is the
expected fiscal-year bookings of the expectation run (closed actuals, open pipeline, future
production) against the target.

Each evaluation is one expectation run through the engine on a `Prepared` made once. The search
brackets the root (the floor at `s = 0`, the forecast at `s = 1`, growing by half again above),
and refines with a safeguarded secant (Illinois, with a bisection step whenever the secant leaves
the bracket) to a tolerance in dollars. Bookings are non-decreasing in demand until a team fills;
beyond that they can fall (more demand slows cycle times under load and crowds out dearer deals), so
the evaluations up to the bracket's upper end are checked after every step and a fall there is
`not_found` with the evidence, never a root claimed across it.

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
import itertools
from dataclasses import dataclass
from datetime import date

import numpy as np

from .assumptions import SpendResponse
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

__all__ = [
    "Binding",
    "Evaluation",
    "Pair",
    "Requirement",
    "Scope",
    "Solve",
    "solve_required_demand",
]

GROWTH = 1.5  # the scale grows by this factor from the forecast while bracketing a higher target
GROWTH_STEPS = 20  # to about 3,300 times the forecast before the search gives up
UNLIMITED = 1e6  # demand scale standing for unlimited demand in the infeasibility proof
MARGINAL_STEP = (
    0.01  # share of a month's forecast demand added for the marginal finite difference
)
MONOTONE_SLACK = 1e-3  # a fall in bookings smaller than this share is the engine's own unevenness near a plateau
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
class Pair:
    """A quantity by (lane, month) as the solution requires it and as the forecast has it."""

    required: np.ndarray
    forecast: np.ndarray

    @property
    def delta(self) -> np.ndarray:
        return self.required - self.forecast


@dataclass(frozen=True, eq=False)
class Requirement:
    """What the solution asks of the top of the funnel, by lane and forecast month. NaN is "not
    available", never zero: a lane with no future, an MQL figure for a lane no MQLs drive, a spend
    that no estimated response supports (`spend_unavailable` says why, by lane)."""

    lanes: tuple[str, ...]
    months: tuple[str, ...]
    arrivals: Pair  # demand offered to sales before screening and capacity
    mqls: Pair  # for the MQL-fed lanes, through their offers-per-MQL assumption
    spend: Pair  # dollars, through the lane's estimated spend response
    spend_unavailable: dict[str, str]
    marginal: (
        np.ndarray | None
    )  # by month: fiscal-year bookings (dollars) one more arrival adds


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
    binding: tuple[
        Binding, ...
    ] = ()  # the scaled teams that are full, and when (at the ceiling or the solution)
    required: Requirement | None = None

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


def implied_spend(assumptions, lane: str, mqls: np.ndarray, shares: np.ndarray):
    """(spend by period, why some is missing): the dollars that buy `mqls` through the lane's
    estimated spend response (a period's MQLs taken to a month and back), NaN where no estimated
    response supports it. The response's curve is (monthly spend, monthly MQLs) points, read by
    linear interpolation and never extrapolated."""
    nothing = np.full(len(mqls), np.nan)
    if not np.isfinite(mqls).any():
        return nothing, "no MQLs drive the lane: demand is not bought"
    found = assumptions.resolve().assumptions.get(("spend_response", lane))
    resp = found.payload if found else None
    if not isinstance(resp, SpendResponse):
        return nothing, "no spend_response assumption for the lane"
    if resp.status == "not_estimated" or len(resp.curve) < 2:
        return nothing, f"spend_response is not estimated (status {resp.status})"
    spend, got = (np.array(c, dtype=float) for c in zip(*resp.curve, strict=True))
    if (np.diff(spend) <= 0).any() or (np.diff(got) <= 0).any():
        return nothing, "the spend_response curve does not increase"
    monthly = mqls / shares
    inside = (monthly >= got[0]) & (monthly <= got[-1])
    out = np.where(inside, np.interp(monthly, got, spend) * shares, np.nan)
    if not inside.all():
        return (
            out,
            f"beyond the fitted spend_response curve ({got[0]:g} to {got[-1]:g} MQLs a month)",
        )
    return out, None


def falls(evaluations, tolerance: float) -> tuple[Evaluation, Evaluation] | None:
    """Two neighboring evaluations where more demand booked less, by more than the tolerance and
    the model's own unevenness (`MONOTONE_SLACK` of the bookings), if there are any."""
    ordered = sorted(evaluations, key=lambda e: e.s)
    for a, b in itertools.pairwise(ordered):
        if b.bookings < a.bookings - max(tolerance, MONOTONE_SLACK * abs(a.bookings)):
            return a, b
    return None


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


class _Solver:
    """One solve: the prepared run, every evaluation made at a scale, and the search over them."""

    def __init__(
        self, snapshot, prep, assumptions, options, scope, manifest, fiscal_year, target, tolerance, max_iterations, marginal,
    ):  # fmt: skip
        self.scope, self.marginal_on = scope, marginal
        self.snapshot, self.prep, self.assumptions = snapshot, prep, assumptions
        self.options, self.manifest, self.fiscal_year = options, manifest, fiscal_year
        self.target, self.tolerance, self.max_iterations = (
            target,
            tolerance,
            max_iterations,
        )
        self.evaluations: list[Evaluation] = []
        self.forecasts: dict[float, Forecast] = {}
        self.value: dict[float, float] = {}
        self.steps = 0  # evaluations of the search proper (not the floor, the forecast or the proof)
        self.scaled: tuple[str, ...] = ()
        self.base: Forecast | None = None
        self.base_run = None

    def run_at(self, scale: dict | None) -> tuple[Forecast, object]:
        options = dataclasses.replace(self.options, demand_scale=scale)
        r = run(dataclasses.replace(self.prep, options=options), self.assumptions)
        manifest = dataclasses.replace(
            self.manifest, options=repr(options), options_fingerprint=options_fingerprint(options)
        )  # fmt: skip
        return assemble(self.prep, r, manifest, self.snapshot), r

    def bookings(self, fc: Forecast) -> float:
        return fiscal_year_bookings(
            fc, self.fiscal_year, self.options.fiscal_year_start_month
        ).total

    def at(self, s: float, fc: Forecast | None = None, step: bool = True) -> float:
        """Expected fiscal-year bookings with the scaled lanes' demand at `s` times the forecast's
        (`fc`: the run, when it is already in hand). `step` counts it against the iteration cap."""
        if fc is None:
            fc = self.run_at({lane: s for lane in self.scaled})[0]
            self.steps += step
        self.forecasts[s], self.value[s] = fc, self.bookings(fc)
        self.evaluations.append(Evaluation(s, self.value[s]))
        return self.value[s]

    def result(self, status: str, reason: str, **kw) -> Solve:
        return Solve(
            status, reason, self.fiscal_year, self.target, self.tolerance, self.scaled,
            tuple(self.evaluations), self.base, self.value[0.0], self.value[1.0], **kw,
        )  # fmt: skip

    def solved(self, s: float, why: str = "solved") -> Solve:
        fc = self.forecasts[s]
        return self.result(
            "feasible", why, s=s, bookings=self.value[s], solution=fc,
            binding=binding_teams(fc, self.scaled), required=self.requirement(s, self.marginal_on),
        )  # fmt: skip

    def fell(self, upto: float = np.inf) -> Solve | None:
        """Not found, with the evidence, if bookings fell as demand grew among the evaluations up to
        scale `upto` (a root needs bookings to rise to the target; what happens beyond it is not its concern)."""
        pair = falls([e for e in self.evaluations if e.s <= upto], self.tolerance)
        if pair is None:
            return None
        a, b = pair
        peak = max(self.evaluations, key=lambda e: e.bookings)
        return self.result(
            "not_found",
            f"bookings fell as demand grew (${a.bookings:,.0f} at s = {a.s:g}, ${b.bookings:,.0f} at s = {b.s:g}): "
            f"no root is claimed; the most bookings seen is ${peak.bookings:,.0f} at s = {peak.s:g}",
        )  # fmt: skip

    def capped(self) -> bool:
        return self.steps >= self.max_iterations

    def prove_infeasible(self) -> Solve:
        """Unlimited demand twice over: if bookings stop growing, that is the ceiling under capacity."""
        big, top = self.at(UNLIMITED, step=False), self.at(10 * UNLIMITED, step=False)
        if bad := self.fell():
            return bad
        slack = max(self.tolerance, 1e-6 * abs(top))
        ceiling_fc = self.forecasts[10 * UNLIMITED]
        if top - big > slack:
            return self.result("not_found", f"bookings still grow with demand at s = {UNLIMITED:g}: no ceiling is proven")  # fmt: skip
        binding = binding_teams(ceiling_fc, self.scaled)
        if not binding:
            return self.result(
                "not_found",
                "bookings stop growing with demand but no scaled team is full",
            )
        if self.target <= top + slack:
            return self.result(
                "not_found", "the target sits at the ceiling: it needs unbounded demand"
            )
        return self.result(
            "infeasible", "the target exceeds what unlimited demand yields under capacity",
            ceiling=top, ceiling_run=ceiling_fc, binding=binding,
        )  # fmt: skip

    def bracket_above(self) -> Solve | tuple[float, float]:
        """Grow the scale from 1 until the target is reached: the bracket (lo, hi), or an outcome.
        Small steps, not doublings: where bookings rise and then fall as demand grows, a large step
        can jump over the whole rise."""
        lo = 1.0
        for _ in range(GROWTH_STEPS):
            if self.capped():
                return self.result("not_found", f"the iteration cap ({self.max_iterations}) was reached while bracketing the target")  # fmt: skip
            s = lo * GROWTH
            self.at(s)
            if bad := self.fell():
                return bad
            if self.value[s] >= self.target - self.tolerance:
                return lo, s
            if self.value[s] - self.value[lo] <= max(
                self.tolerance, 1e-6 * abs(self.value[s])
            ):
                return (
                    self.prove_infeasible()
                )  # more demand added nothing: capacity has the bookings
            lo = s
        return self.prove_infeasible()

    def refine(self, lo: float, hi: float) -> Solve:
        """Illinois on g(s) = bookings - target over [lo, hi]: a secant whose weight halves on a
        repeated side, and a bisection whenever the secant leaves the bracket."""
        g = lambda s: self.value[s] - self.target
        glo, ghi, side = g(lo), g(hi), 0
        while True:
            for s in (hi, lo):
                if abs(g(s)) <= self.tolerance:
                    return self.solved(s)
            if self.capped():
                return self.result("not_found", f"the iteration cap ({self.max_iterations}) was reached before the tolerance")  # fmt: skip
            c = (lo * ghi - hi * glo) / (ghi - glo)
            if not lo < c < hi:
                c = 0.5 * (lo + hi)
            self.at(c)
            if g(c) < 0:
                lo, glo = c, g(c)
                ghi = ghi / 2 if side == -1 else ghi
                side = -1
            else:
                hi, ghi = c, g(c)
                glo = glo / 2 if side == 1 else glo
                side = 1
            if bad := self.fell(hi):
                return bad

    def requirement(self, s: float, marginal: bool) -> Requirement:
        fc, lanes = self.forecasts[s], self.snapshot.lanes
        factor = np.array([s if lane in self.scaled else 1.0 for lane in lanes])[
            :, None
        ]
        arrivals = Pair(self.base_run.demand * factor, self.base_run.demand)
        mqls = Pair(fc.mqls, self.base.mqls)
        shares = np.array([p.share for p in self.prep.periods])
        spend, why = np.full(mqls.required.shape, np.nan), {}
        forecast_spend = spend.copy()
        for i, lane in enumerate(lanes):
            spend[i], why[lane] = implied_spend(
                self.assumptions, lane, mqls.required[i], shares
            )
            forecast_spend[i], more = implied_spend(
                self.assumptions, lane, mqls.forecast[i], shares
            )
            why[lane] = why[lane] or more
        return Requirement(
            lanes, fc.months, arrivals, mqls, Pair(spend, forecast_spend),
            {lane: reason for lane, reason in why.items() if reason},
            self.marginal(s) if marginal else None,
        )  # fmt: skip

    def marginal(self, s: float) -> np.ndarray:
        """Fiscal-year bookings per added arrival, by month: add MARGINAL_STEP of each scaled lane's
        forecast demand to one month at the solution and rerun. Months after the year's end cannot
        count, so they are zero without a run."""
        k = self.options.fiscal_year_start_month
        first = self.fiscal_year * 12 + k - 1
        end = f"{(first + 11) // 12:04d}-{(first + 11) % 12 + 1:02d}"
        months = self.base.months
        out = np.zeros(len(months))
        demand = self.base_run.demand[
            [self.snapshot.lanes.index(x) for x in self.scaled]
        ]
        for p, month in enumerate(months):
            if month > end:
                break
            added = MARGINAL_STEP * np.nansum(demand[:, p])
            if added <= 0:
                out[p] = np.nan
                continue
            bump = np.full(len(months), s)
            bump[p] += MARGINAL_STEP
            fc = self.run_at({lane: bump for lane in self.scaled})[0]
            out[p] = (self.bookings(fc) - self.value[s]) / added
        return out

    def solve(self) -> Solve:
        base, base_run = self.run_at(None)
        self.base, self.base_run = base, base_run
        self.scaled = tuple(
            lane
            for lane in in_scope(self.snapshot, self.scope)
            if np.isfinite(base_run.demand[self.snapshot.lanes.index(lane)]).any()
        )
        self.at(1.0, fc=base)
        self.at(0.0, step=False)
        if not self.scaled:
            return self.result(
                "not_found", "no lane in scope has future demand to scale"
            )
        if bad := self.fell():
            return bad
        if self.target <= self.value[0.0] + self.tolerance:
            return self.solved(
                0.0, "the target is at or below the floor: no new demand is needed"
            )
        if abs(self.value[1.0] - self.target) <= self.tolerance:
            return self.solved(1.0, "the forecast meets the target")
        if self.target < self.value[1.0]:
            return self.refine(0.0, 1.0)
        bracket = self.bracket_above()
        return bracket if isinstance(bracket, Solve) else self.refine(*bracket)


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
    marginal: bool = True,
) -> Solve:
    """The demand scale that makes expected bookings of `fiscal_year` (default: the year `as_of` falls
    in) equal `target_cents`; see the module docstring. `tolerance` is in dollars; `max_iterations`
    caps the evaluations the search makes after the floor and the forecast; `marginal=False` skips
    the per-month finite differences (one run each)."""
    options = options or ForecastOptions()
    if options.demand_scale is not None:
        raise ValueError("the solve owns demand_scale: pass options without one")
    T = date.fromisoformat(str(as_of))
    if fiscal_year is None:
        fiscal_year = fiscal_year_of(T, options.fiscal_year_start_month)
    horizon = horizon_months or default_horizon_months(
        T, options.fiscal_year_start_month
    )
    known = _known_at(assumptions, T, options)
    prep = prepare(snapshot, deals, roster, T, known, make_periods(T, horizon), options)
    manifest = RunManifest(
        "forecast", str(T), known, MODEL_VERSION, fingerprint(assumptions), repr(options),
        options_fingerprint(options), options.seed, horizon,
    )  # fmt: skip
    solver = _Solver(
        snapshot, prep, assumptions, options, scope or Scope(), manifest, fiscal_year,
        target_cents / 100.0, tolerance, max_iterations, marginal,
    )  # fmt: skip
    return solver.solve()
