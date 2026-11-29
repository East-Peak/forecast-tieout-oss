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
the bracket) to a tolerance in dollars. Bookings are not monotone in demand, and not only once a
team is full: the load stretch slows closes as soon as a team's load passes its knot, which is below
its capacity, and a full team crowds dearer deals out with cheaper ones. Samples of the curve
therefore never prove that a target is out of reach.

The answer leans on the engine's load response, which is fitted to the loads history showed. A
solution that asks a team to carry more than the forecast run does (`Solve.load`) rests on that
response beyond the evidence: the stretch of cycle times there is an extrapolation.

Three outcomes, never confused:

* `feasible`: the required demand by lane and month, against the forecast's, with what it yields.
  A target at or below the forecast is reported as already met (`s <= 1`) with the surplus; a target
  at or below the floor (the closed months plus what the open deals are expected to yield with no
  new demand) gives `s = 0` and a surplus, not an error.
* `infeasible`: proven, and only against `upper_bound`, a figure that holds for every `s` and is
  computed apart from the search (see `_Solver.bound`): the bound, the shortfall, and the teams and
  months whose capacity makes it.
* `not_found`: the target is within the bound but the search did not reach it (no bracket, the
  iteration cap, a fall in bookings, a hump the samples missed). It carries the evaluations made and
  the highest bookings seen, and is never an infeasibility.

The upper bound on fiscal-year bookings, whatever the demand: closed actuals, plus the most the open
pipeline and reopening lost deals can book (a run with no new demand and no load stretch, counted
over the whole horizon so that faster closes cannot move a win into the year from outside the count),
plus, for each team and month up to the year's end, the most that month's capacity can admit (the
ceiling's room, at most `capacity / (1 - h)` once the admitted deals' own in-month resolution `h` is
counted) at the best expected dollars one admission books by the year's end (dollars per win times
the cumulative win incidence from admission, with no queue expiry and cycles at their fastest
possible speed). It is deliberately loose: it ignores the queue, demand limits, and the
scaled lanes' share, and takes the best lane the team serves.

Timing is part of the answer: demand added late in the year cannot close inside it, so the solve
reports, per month, the fiscal-year bookings one more arrival adds at the solution.
"""

import dataclasses
import itertools
import math
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from .assumptions import (
    AssumptionSet,
    DealSize,
    LoadStretch,
    SpendResponse,
    WinProbability,
)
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
from .pipeline import creation_curves
from .projection import make_periods

__all__ = [
    "Binding",
    "Evaluation",
    "Pair",
    "Requirement",
    "Scope",
    "Solve",
    "TeamLoad",
    "solve_required_demand",
]

GROWTH = 1.5  # the scale grows by this factor from the forecast while bracketing a higher target
GROWTH_STEPS = 20  # to about 3,300 times the forecast before the search gives up
MARGINAL_STEP = (
    0.01  # share of a month's forecast demand added for the marginal finite difference
)
MONOTONE_SLACK = 1e-3  # a fall in bookings smaller than this share is the engine's own unevenness near a plateau
BEYOND_LOAD = 0.10  # a solution load this share above the forecast's highest is flagged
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


@dataclass(frozen=True)
class TeamLoad:
    """A team's highest load (open deals at the start of a month per ramped head, as the engine's load
    stretch reads it) in the solution run and in the forecast run."""

    team: str
    base_peak: float
    solution_peak: float
    beyond_base_load: (
        bool  # the solution's peak exceeds the forecast's by more than BEYOND_LOAD
    )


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
    upper_bound: float | None = (
        None  # bookings of the year cannot exceed this at any s (inf: none)
    )
    ceiling: float | None = None  # infeasible: the upper bound the target exceeds
    binding: tuple[
        Binding, ...
    ] = ()  # the scaled teams that are full, and when (at the solution), or that make the bound
    required: Requirement | None = None
    load: tuple[TeamLoad, ...] = ()
    """By team, at the solution: its highest load against the forecast run's. Cycle-time stretch is
    fitted on history (and the forecast run stays near it); where `beyond_base_load` is set the
    solution runs a team harder than the forecast does, so the stretch there, and the bookings that
    rest on it, are an extrapolation of the fitted response beyond the evidence."""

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


def peak_loads(fc: Forecast) -> dict[str, float]:
    """Each team's highest monthly load: open deals at the start of the month over its ramped heads
    (at least one), the figure the engine's load stretch reads."""
    out = {}
    for t, team in enumerate(fc.teams):
        mine = [i for i, x in enumerate(fc.lane_team) if x == team]
        load = fc.open_start[mine].sum(axis=0) / np.maximum(fc.ramped_heads[t], 1.0)
        out[team] = float(load.max()) if load.size else 0.0
    return out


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


def _month_end(index: int) -> date:
    """The last day of the month with index `year * 12 + month - 1`."""
    year, month = divmod(index + 1, 12)
    return date(year, month + 1, 1) - timedelta(days=1)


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
        self.upper_bound: float | None = None
        self.bound_binding: tuple[Binding, ...] = ()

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
            tuple(self.evaluations), self.base, self.value[0.0], self.value[1.0],
            **{"upper_bound": self.upper_bound, **kw},
        )  # fmt: skip

    def solved(self, s: float, why: str = "solved") -> Solve:
        fc = self.forecasts[s]
        return self.result(
            "feasible", why, s=s, bookings=self.value[s], solution=fc,
            binding=binding_teams(fc, self.scaled), required=self.requirement(s, self.marginal_on),
            load=self.loads(fc),
        )  # fmt: skip

    def loads(self, fc: Forecast) -> tuple[TeamLoad, ...]:
        base, solution = peak_loads(self.base), peak_loads(fc)
        return tuple(
            TeamLoad(team, base[team], solution[team], solution[team] > (1 + BEYOND_LOAD) * base[team])
            for team in self.base.teams
        )  # fmt: skip

    def matched(self) -> float | None:
        """The smallest evaluated scale whose bookings are within the tolerance of the target."""
        near = [
            e.s
            for e in self.evaluations
            if abs(e.bookings - self.target) <= self.tolerance
        ]
        return min(near) if near else None

    def first_bracket(self) -> tuple[float, float] | None:
        """The lowest pair of neighboring evaluations the target lies strictly between: a root
        lies inside it whether or not the whole curve is monotone."""
        ordered = sorted(self.evaluations, key=lambda e: e.s)
        for a, b in itertools.pairwise(ordered):
            if (a.bookings - self.target) * (b.bookings - self.target) < 0:
                return a.s, b.s
        return None

    def capped(self) -> bool:
        return self.steps >= self.max_iterations

    def peak(self) -> str:
        best = max(self.evaluations, key=lambda e: e.bookings)
        return f"the highest bookings seen is ${best.bookings:,.0f} at s = {best.s:g}"

    def bound(self) -> None:
        """Set `upper_bound` and `bound_binding`: what fiscal-year bookings cannot exceed at any s.

        bookings(s) <= actual + open + sum over teams t and forecast months p up to the year's end of
        A[t,p] * v[t,p], where
          actual     the year's closed months as measured;
          open       bookings of a run with every lane's new demand at zero and the load stretch
                     flattened (slope 0), summed over the whole horizon: the open pipeline and
                     the reopening of lost deals, at their own pace;
          A[t,p]     the most the team can admit in the month: room never exceeds the capacity, and
                     the deals admitted in the month resolve in it at a share h at most (the largest
                     incidence of any lane's creation curve over half the month at the fastest
                     speed), which frees room for `1 / (1 - h)` times as many; capacity does not
                     depend on demand;
          v[t,p]     the largest, over the team's lanes with a future, of the lane's dollars per win
                     times its cumulative win incidence (positive increments only, as the engine
                     reads it) by the year's end for a deal admitted at the month's start.
        Speeds are bounded by `exp(slope * reference excess)`, the stretch factor at no excess load;
        a lane lacking its own curve or size is valued at the best of any lane (the engine's
        fallbacks are means or one peer's curve). A team with no finite capacity, or a faster speed
        that cannot be bounded, makes the bound infinite: nothing is proven."""
        snap, prep, base_run = self.snapshot, self.prep, self.base_run
        k = self.options.fiscal_year_start_month
        first = self.fiscal_year * 12 + k - 1
        year_end = _month_end(first + 11)
        res = self.assumptions.resolve()
        has_future = [
            bool(np.isfinite(base_run.demand[i]).any()) for i in range(len(snap.lanes))
        ]
        flat = {
            key: dataclasses.replace(
                a, payload=dataclasses.replace(a.payload, slope=0.0)
            )
            if key == ("load_stretch", "*") and isinstance(a.payload, LoadStretch)
            else a
            for key, a in res.assumptions.items()
        }
        zero = {
            lane: 0.0 for lane, ok in zip(snap.lanes, has_future, strict=True) if ok
        }
        r0 = run(
            dataclasses.replace(
                prep, options=dataclasses.replace(self.options, demand_scale=zero)
            ),
            AssumptionSet("evidence", tuple(flat.values())),
        )
        fixed = (
            fiscal_year_bookings(self.base, self.fiscal_year, k).actual
            + float(r0.bookings_open.sum())
            + float(np.nansum(r0.bookings_new))
        )

        ls = res.assumptions.get(("load_stretch", "*"))
        ls = ls.payload if ls else None
        fastest = {}
        for team in snap.teams:
            knot = (
                {t: kn for t, kn, _ in ls.knots}.get(team)
                if isinstance(ls, LoadStretch)
                else None
            )
            hist = prep.hist_load.get(team)
            if knot is None or hist is None or len(hist) == 0:
                fastest[team] = 1.0
            elif ls.slope < 0:
                fastest[team] = math.inf
            else:
                ref = float(np.mean(np.maximum(0.0, hist - knot)))
                fastest[team] = math.exp(ls.slope * ref)

        win = {}
        size = {}
        for lane in snap.lanes:
            w = res.assumptions.get(("win_probability", lane))
            d = res.assumptions.get(("deal_size", lane))
            win[lane] = (
                w.payload if w and isinstance(w.payload, WinProbability) else None
            )
            size[lane] = (
                d.payload.expected_dollars
                if d and isinstance(d.payload, DealSize)
                else None
            )
        curves = creation_curves(win, snap.lanes)
        horizon_days = (year_end - prep.periods[0].start).days + 1
        top = max(fastest.values(), default=1.0)
        days = (
            int(min(math.ceil(top * horizon_days), 40_000)) if math.isfinite(top) else 0
        )
        tau = np.arange(days + 1, dtype=float)
        cum_win, cum_loss = {}, {}
        for i, lane in enumerate(snap.lanes):
            if curves.support[i] < 0 or not days:
                continue
            w, lo = curves.at(np.full(len(tau), i), tau)
            for store, v in ((cum_win, w), (cum_loss, lo)):
                store[lane] = np.minimum(
                    1.0,
                    v[0]
                    + np.concatenate([[0.0], np.cumsum(np.maximum(np.diff(v), 0.0))]),
                )
        best_size = max((v for v in size.values() if v is not None), default=0.0)
        env_win = (
            np.max(list(cum_win.values()), axis=0) if cum_win else np.zeros(days + 1)
        )
        env_loss = (
            np.max(list(cum_loss.values()), axis=0) if cum_loss else np.zeros(days + 1)
        )

        total, binding = fixed, []
        for t, team in enumerate(snap.teams):
            mine = [
                lane
                for lane, ok, tm in zip(
                    snap.lanes, has_future, snap.lane_team, strict=True
                )
                if ok and tm == team
            ]
            months, spent = [], 0.0
            for p, per in enumerate(prep.periods):
                if per.start > year_end or not mine:
                    continue
                speed = fastest[team]
                if not math.isfinite(speed) or not np.isfinite(
                    self.base.capacity[t, p]
                ):
                    total, months = math.inf, []
                    break
                late = min(days, math.ceil(speed * ((year_end - per.start).days + 1)))
                half = min(days, math.ceil(speed * 0.5 * per.days))
                value = max(
                    (best_size if size[lane] is None else size[lane])
                    * cum_win.get(lane, env_win)[late]
                    for lane in mine
                )
                h = max(
                    (
                        cum_win.get(lane, env_win)[half]
                        + cum_loss.get(lane, env_loss)[half]
                    )
                    for lane in mine
                )
                if h >= 1 - 1e-9:
                    total, months = math.inf, []
                    break
                got = float(self.base.capacity[t, p]) / (1.0 - h) * value
                if got > 0:
                    months.append(per.label)
                    spent += got
            if not math.isfinite(total):
                break
            total += spent
            if months and team in {
                tm
                for lane, tm in zip(snap.lanes, snap.lane_team, strict=True)
                if lane in self.scaled
            }:
                binding.append(Binding(team, tuple(months)))
        self.upper_bound, self.bound_binding = total, tuple(binding)

    def bracket_above(self) -> Solve | tuple[float, float]:
        """Grow the scale from 1 until the target is reached: the bracket (lo, hi), or an outcome.
        Small steps, not doublings: where bookings rise and then fall as demand grows, a large step
        can jump over the whole rise. A plateau or a fall is no reason to stop: bookings can rise again."""
        lo = 1.0
        for _ in range(GROWTH_STEPS):
            if self.capped():
                return self.result("not_found", f"the iteration cap ({self.max_iterations}) was reached while bracketing the target; {self.peak()}")  # fmt: skip
            s = lo * GROWTH
            self.at(s)
            if self.value[s] >= self.target - self.tolerance:
                return lo, s
            lo = s
        reason = f"the target was not reached by s = {lo:g} (it is within the capacity bound, which proves nothing); {self.peak()}"
        if pair := falls(self.evaluations, self.tolerance):
            reason = f"bookings fell as demand grew (${pair[0].bookings:,.0f} at s = {pair[0].s:g}, ${pair[1].bookings:,.0f} at s = {pair[1].s:g}): {reason}"  # fmt: skip
        return self.result("not_found", reason)

    def refine(self, lo: float, hi: float) -> Solve:
        """Illinois on g(s) = bookings - target over [lo, hi], where g changes sign (either way): a
        secant whose weight halves on a repeated side, and a bisection whenever the secant leaves the
        bracket. A root found while the evaluations establish a bracket further down is not the
        smallest: the search goes on there."""
        sign = 1.0 if self.value[hi] > self.target else -1.0
        g = lambda s: sign * (self.value[s] - self.target)
        glo, ghi, side = g(lo), g(hi), 0
        while True:
            for s in (hi, lo):
                if abs(g(s)) <= self.tolerance:
                    lower = self.first_bracket()
                    if lower is not None and lower[1] < s:
                        return self.refine(*lower)
                    return self.solved(s)
            if self.capped():
                return self.result("not_found", f"the iteration cap ({self.max_iterations}) was reached before the tolerance; {self.peak()}")  # fmt: skip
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
        self.bound()
        if not self.scaled:
            return self.result(
                "not_found", "no lane in scope has future demand to scale"
            )
        if (
            hit := self.matched()
        ) is not None:  # before any other rule: a point already evaluated
            return self.solved(hit, "the forecast meets the target" if hit == 1.0 else "an evaluated scale meets the target")  # fmt: skip
        if self.target <= self.value[0.0] + self.tolerance:
            return self.solved(
                0.0, "the target is at or below the floor: no new demand is needed"
            )
        if self.target > self.upper_bound:
            return self.result(
                "infeasible",
                "the target exceeds the most that capacity lets the year book, whatever the demand",
                ceiling=self.upper_bound, binding=self.bound_binding,
            )  # fmt: skip
        if (bracket := self.first_bracket()) is None:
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
    caps the evaluations the search makes after the floor and the forecast; `horizon_months`
    defaults to what the fiscal year needs, and a horizon (or a year) the run does not cover raises
    `ValueError` rather than solving a partial year; `marginal=False` skips
    the per-month finite differences (one run each)."""
    options = options or ForecastOptions()
    if options.demand_scale is not None:
        raise ValueError("the solve owns demand_scale: pass options without one")
    T = date.fromisoformat(str(as_of))
    if fiscal_year is None:
        fiscal_year = fiscal_year_of(T, options.fiscal_year_start_month)
    k = options.fiscal_year_start_month
    if (
        horizon_months is None
    ):  # through the year's end, and the year past it the forecast looks to
        ahead = fiscal_year * 12 + k + 10 - (T.year * 12 + T.month - 1)
        horizon = max(default_horizon_months(T, k), ahead + 12)
    else:
        horizon = horizon_months
    year = {f"{(fiscal_year * 12 + k - 1 + j) // 12:04d}-{(fiscal_year * 12 + k - 1 + j) % 12 + 1:02d}" for j in range(12)}  # fmt: skip
    seen = set(snapshot.months) | {p.label for p in make_periods(T, horizon)}
    if missing := sorted(year - seen):
        raise ValueError(
            f"the run does not cover fiscal year {fiscal_year}: {', '.join(missing)} is neither measured "
            f"nor within a horizon of {horizon} months from {T}"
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
