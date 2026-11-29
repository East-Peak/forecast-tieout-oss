"""The gap bridge: the target less the current forecast, reconciled as three named differences.

Four runs, all fiscal-year bookings in integer cents, in total and by the plan's own top lanes (the
coarsest target lines, as `tie_out` reports them):

* A, the target: the sum of the plan's bookings target lines.
* B, `tie_out` at the freeze date: the plan's inputs run from the freeze-date state.
* C, the plan's inputs run from today's state: actuals through T as recorded, the open pipeline and
  queue as they stand at T, and the plan's stated assumptions for everything after T (what the plan
  does not state is the evidence at T, so C and D share it).
* D, the current forecast: the evidence assumptions at T, from today's state.

The parts sum to A - D exactly, in cents, in total and for every top lane:

1. `plan_never_tied` = A - B: the plan's own inputs never delivered its target.
2. `state_against_phasing` = B - C: what has closed and what is open against the plan's phasing.
   Described, not further divided, by `phasing`: the closed bookings through T against the plan run's
   bookings for the same months, and the open pipeline's expected bookings in C.
3. `assumptions_not_holding` = C - D, itemized: for each plan input series (one metric on one plan
   lane, as `Derivation` groups them), the dollars from swapping only that series in C from the
   plan's value to the evidence value at T and running again (C less that run). The dollars are
   conditional what-ifs (`WhatIf`), each against C with every other plan assumption held, so they do
   not add up: `interaction_remainder` is (C - D) less their sum, its own line, never spread.

Runs are expectation runs of the forward model; the number of forward runs is B, C, D and one per
item. The runs at T share one `prepare` per distinct options. Nothing recorded after T is read, and
the plan's `target` and `check` lines never enter a run.
"""

import dataclasses
from dataclasses import dataclass, field
from datetime import date

from ..contract.keys import parse_lane_key
from ..contract.plan import PlanLines
from .assumptions import AssumptionSet
from .engine import run
from .forecast import (
    Forecast,
    ForecastOptions,
    _known_at,
    assemble,
    default_horizon_months,
)
from .inputs import prepare
from .manifest import MODEL_VERSION, RunManifest, fingerprint, options_fingerprint
from .plan_assumptions import model_shape, plan_assumptions
from .projection import make_periods
from .tieout import _by_lane, _cell_cents, _lanes_beneath, _months_after, tie_out

__all__ = ["GapBridge", "Identity", "LaneBridge", "State", "gap_bridge"]


@dataclass(frozen=True)
class State:
    """What a run as of one date reads: the snapshot, deals and roster built as of that date, and the
    evidence assumptions estimated as of it."""

    snapshot: object
    deals: object
    roster: object
    evidence: AssumptionSet


@dataclass(frozen=True)
class LaneBridge:
    """The four runs on one top lane (or in total), in cents, and the three parts."""

    lane: str
    target_cents: int  # A
    freeze_implied_cents: int  # B
    plan_from_today_cents: int  # C
    forecast_cents: int  # D

    @property
    def plan_never_tied(self) -> int:
        return self.target_cents - self.freeze_implied_cents

    @property
    def state_against_phasing(self) -> int:
        return self.freeze_implied_cents - self.plan_from_today_cents

    @property
    def assumptions_not_holding(self) -> int:
        return self.plan_from_today_cents - self.forecast_cents

    @property
    def gap_cents(self) -> int:
        return self.target_cents - self.forecast_cents


@dataclass(frozen=True)
class Phasing:
    """Part 2 described, not divided: for a lane, the months of the year closed by T."""

    lane: str
    closed_cents: int  # bookings of the closed months, as recorded
    plan_run_same_months_cents: int  # what the plan run B booked in those same months
    open_pipeline_cents: int  # the open pipeline's expected bookings in C, over the year's forecast months
    new_demand_cents: int  # the rest of C: demand yet to arrive (with the cells' cent rounding)


@dataclass(frozen=True)
class Identity:
    """One identity the bridge checks: `left` and `right` are equal in cents when it holds."""

    name: str
    lane: str
    left: int
    right: int

    @property
    def holds(self) -> bool:
        return self.left == self.right


@dataclass(frozen=True, eq=False)
class GapBridge:
    plan_version: str
    freeze: str
    as_of: str
    fiscal_year: int
    by_lane: tuple[LaneBridge, ...]
    runs: tuple[tuple[str, RunManifest], ...]
    unused: tuple = ()  # plan input series that could not be used at T, and why
    unused_at_freeze: tuple = ()
    phasing: tuple[Phasing, ...] = ()
    items: tuple = ()
    remainder: tuple[tuple[str, int], ...] = ()  # by lane

    @property
    def total(self) -> LaneBridge:
        rows = self.by_lane
        return LaneBridge(
            "*",
            sum(x.target_cents for x in rows),
            sum(x.freeze_implied_cents for x in rows),
            sum(x.plan_from_today_cents for x in rows),
            sum(x.forecast_cents for x in rows),
        )

    @property
    def target_cents(self) -> int:
        return self.total.target_cents

    @property
    def freeze_implied_cents(self) -> int:
        return self.total.freeze_implied_cents

    @property
    def plan_from_today_cents(self) -> int:
        return self.total.plan_from_today_cents

    @property
    def forecast_cents(self) -> int:
        return self.total.forecast_cents

    @property
    def phasing_total(self) -> Phasing:
        rows = self.phasing
        return Phasing(
            "*",
            sum(p.closed_cents for p in rows),
            sum(p.plan_run_same_months_cents for p in rows),
            sum(p.open_pipeline_cents for p in rows),
            sum(p.new_demand_cents for p in rows),
        )

    def reconciles(self) -> tuple[Identity, ...]:
        out = []
        for x in (*self.by_lane, self.total):
            out.append(
                Identity(
                    "three parts sum to target less forecast",
                    x.lane,
                    x.plan_never_tied + x.state_against_phasing + x.assumptions_not_holding,
                    x.target_cents - x.forecast_cents,
                )
            )
        return tuple(out)


class _Runs:
    """Expectation runs from one state at T: one `prepare` per distinct options."""

    def __init__(self, state: State, as_of: date, horizon: int, known: str):
        self.state, self.as_of, self.horizon, self.known = state, as_of, horizon, known
        self.periods = make_periods(as_of, horizon)
        self.preps: dict[str, object] = {}

    def forecast(self, assumptions: AssumptionSet, options: ForecastOptions) -> Forecast:
        s, key = self.state, options_fingerprint(options)
        if key not in self.preps:
            self.preps[key] = prepare(
                s.snapshot, s.deals, s.roster, self.as_of, self.known, self.periods, options
            )
        prep = self.preps[key]
        manifest = RunManifest(
            "forecast", str(self.as_of), self.known, MODEL_VERSION, fingerprint(assumptions),
            repr(options), key, options.seed, self.horizon,
        )  # fmt: skip
        return assemble(prep, run(prep, assumptions), manifest, s.snapshot)


def _targets(freeze_tie) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for m in freeze_tie.months:
        out.setdefault(m.lane, {})[m.month] = m.target_cents
    return out


def _phasing(fc_b: Forecast, fc_c: Forecast, targets, top, c_cents) -> tuple[Phasing, ...]:
    out = []
    for lane in top:
        in_b, in_c = _lanes_beneath(fc_b, lane), _lanes_beneath(fc_c, lane)
        closed_months = [m for m in targets[lane] if m in fc_c.actual_months]
        closed = sum(_cell_cents(fc_c, in_c, m) for m in closed_months)
        same = sum(_cell_cents(fc_b, in_b, m) for m in closed_months)
        open_pipeline = sum(
            round(float(fc_c.bookings_open[in_c, fc_c.months.index(m)].sum()) * 100)
            for m in targets[lane]
            if m in fc_c.months
        )
        out.append(
            Phasing(lane, closed, same, open_pipeline, c_cents[lane] - closed - open_pipeline)
        )
    return tuple(out)


def gap_bridge(
    freeze: State,
    today: State,
    plan_lines: PlanLines,
    as_of: date,
    options: ForecastOptions | None = None,
) -> GapBridge:
    """The gap bridge as of `as_of` (T): `freeze` is the state as of the plan's freeze date, `today`
    the state as of T; each carries the evidence set estimated as of its date."""
    options = options or ForecastOptions()
    frozen = plan_lines.frozen_on
    tie = tie_out(
        freeze.snapshot, freeze.deals, freeze.roster, plan_lines, freeze.evidence, frozen, options
    )  # fmt: skip
    targets = _targets(tie)
    top = tie.top_lanes
    end = f"{as_of}T23:59:59Z"
    shape = model_shape(today.snapshot, today.roster, as_of, end)
    pa = plan_assumptions(
        plan_lines, today.evidence, shape, as_of, options.fiscal_year_start_month
    )
    c_options = (
        dataclasses.replace(options, carry_ramp=pa.carry_ramp) if pa.carry_ramp else options
    )
    horizon = max(
        default_horizon_months(as_of, options.fiscal_year_start_month),
        *(_months_after(as_of, m) for v in targets.values() for m in v),
    )
    runs = _Runs(today, as_of, horizon, _known_at(pa.assumptions, as_of, options))
    fc_c = runs.forecast(pa.assumptions, c_options)
    fc_d = runs.forecast(today.evidence, options)
    c, d = _by_lane(fc_c, targets), _by_lane(fc_d, targets)
    b = {x.lane: x for x in tie.by_lane}
    rows = tuple(
        LaneBridge(
            lane, b[lane].target_cents, b[lane].implied_cents,
            sum(c[lane].values()), sum(d[lane].values()),
        )
        for lane in top
    )  # fmt: skip
    manifests = (("B", tie.manifest), ("C", fc_c.manifest), ("D", fc_d.manifest))
    return GapBridge(
        plan_lines.plan_version, str(frozen), str(as_of), tie.fiscal_year, rows, manifests,
        pa.unused, tie.unused,
        _phasing(tie.forecast, fc_c, targets, top, {lane: sum(c[lane].values()) for lane in top}),
    )  # fmt: skip
