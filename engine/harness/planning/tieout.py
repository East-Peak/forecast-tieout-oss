"""The plan tie-out: the top-down against the bottom-up gap before the year starts.

`tie_out` runs the forward model on the plan's own inputs at the freeze date (`plan_assumptions.py`:
the stated inputs, completed by the evidence for what the plan does not state, and listed) and reports
the plan's `target` against what those inputs imply, by the plan's own lanes and in total, and every
`check` line against its implied value. The `target` and `check` lines are never read by the run.

Conventions. Money is integer cents; the forecast's dollars are rounded to cents per lane and month, so
the implied totals sum exactly. A gap is the target minus the implied: positive when the plan promised
more than its own inputs deliver. A forecast month is compared with a plan month by its label; the
stub month (the rest of the freeze month, when the freeze is not a month end) is partial, so a count
stated for it is not compared. The plan counts heads and ramped heads at the first of a month, which
is the end of the month before.
"""

import dataclasses
import itertools
import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from ..contract.keys import parse_lane_key
from ..contract.plan import PlanLine, PlanLines
from .assumptions import AssumptionSet, BdrOutput, CarryingCeiling
from .forecast import Forecast, ForecastOptions, default_horizon_months, forecast
from .manifest import RunManifest
from .plan_assumptions import (
    SOURCE_GROUP,
    Derivation,
    NotStated,
    Unused,
    _beneath,
    _model_dims,
    model_shape,
    plan_assumptions,
)

TARGET_METRIC = "bookings"
PROGRAMS_LANE = "* (summed over programs)"


@dataclass(frozen=True)
class BookingsTie:
    lane: str  # the plan's own lane
    target_cents: int
    implied_cents: int

    @property
    def gap_cents(self) -> int:
        return self.target_cents - self.implied_cents


@dataclass(frozen=True)
class TargetParts:
    """A target line that contains others (a total) and the lines reported beneath it (its parts)."""

    lane: str
    target_cents: int
    implied_cents: int
    parts: tuple[BookingsTie, ...]

    @property
    def difference_cents(self) -> int:
        """The total's target less the sum of its parts' targets: reported, never added twice."""
        return self.target_cents - sum(b.target_cents for b in self.parts)

    @property
    def implied_difference_cents(self) -> int:
        return self.implied_cents - sum(b.implied_cents for b in self.parts)


@dataclass(frozen=True)
class MonthTie:
    lane: str
    month: str  # YYYY-MM
    target_cents: int
    implied_cents: int


@dataclass(frozen=True)
class CheckTie:
    metric: str
    lane: str
    period: str
    stated: float
    implied: float | None
    note: str  # how the implied value is read, or why there is none

    @property
    def difference(self) -> float | None:
        return None if self.implied is None else self.stated - self.implied


@dataclass(frozen=True, eq=False)
class TieOut:
    plan_version: str
    as_of: str
    fiscal_year: int
    by_lane: tuple[BookingsTie, ...]
    months: tuple[MonthTie, ...]
    checks: tuple[CheckTie, ...]
    not_stated: tuple[
        NotStated, ...
    ]  # inputs taken from the evidence: the plan did not state them
    snapshot_inputs: tuple[tuple[str, str], ...]
    unused: tuple[Unused, ...]  # plan input series that could not be used, and why
    used: tuple[tuple[str, str], ...]
    derivations: tuple[Derivation, ...]
    forecast: Forecast
    manifest: RunManifest
    unmatched_targets: tuple[str, ...] = ()
    evidence_implied_cents: dict | None = (
        None  # the evidence's own run, by the plan's lanes
    )
    options: ForecastOptions = field(default_factory=ForecastOptions)
    top_lanes: tuple[
        str, ...
    ] = ()  # the coarsest target lines: the ones the totals add up
    beneath: tuple[TargetParts, ...] = ()  # each total's parts, reported beneath it
    plan_win_curves: dict = field(
        default_factory=dict
    )  # model lane -> the creation-cohort win/loss incidence the plan run itself uses

    @property
    def target_cents(self) -> int:
        return sum(b.target_cents for b in self._top())

    @property
    def implied_cents(self) -> int:
        return sum(b.implied_cents for b in self._top())

    @property
    def gap_cents(self) -> int:
        return self.target_cents - self.implied_cents

    def _top(self) -> tuple[BookingsTie, ...]:
        """The coarsest target lines (the plan may state a total and its parts): no cell twice."""
        return tuple(b for b in self.by_lane if b.lane in self.top_lanes)


def _months_after(as_of: date, label: str) -> int:
    """Whole months from `as_of`'s month to the month `label` (YYYY-MM), negative before it."""
    return (int(label[:4]) - as_of.year) * 12 + int(label[5:7]) - as_of.month


def _forecast_cents(dollars: np.ndarray, lanes: list[int], column: int) -> int:
    """Forecast dollars in cents: each lane-month is rounded once, a total is the sum of those."""
    return sum(round(float(d) * 100) for d in dollars[lanes, column])


def _cell_cents(fc: Forecast, lanes: list[int], label: str) -> int:
    """Measured cents of closed months, plus the forecast's dollars of the months ahead."""
    cents = 0
    if label in fc.actual_months:
        cents += int(
            fc.actual_bookings_cents[lanes, fc.actual_months.index(label)].sum()
        )
    if label in fc.months:
        cents += _forecast_cents(fc.bookings, lanes, fc.months.index(label))
    return cents


def _lanes_beneath(fc: Forecast, plan_lane: str) -> list[int]:
    dims = parse_lane_key(plan_lane)
    return [i for i, lane in enumerate(fc.lanes) if _beneath(dims, _model_dims(lane))]


def _arrange(fc: Forecast, targets) -> tuple[list[str], dict[str, list[str]]]:
    """The coarsest target lanes and, for each, the lanes reported beneath it. Every target line is
    resolved to the model lane-by-month cells it covers; two lines that share a cell must be nested
    (the finer is a part of the coarser), or the targets would count a cell twice."""
    cells = {
        lane: {(i, m) for i in _lanes_beneath(fc, lane) for m in months}
        for lane, months in targets.items()
    }
    depth = {lane: len(parse_lane_key(lane)) for lane in targets}

    def inside(a: str, b: str) -> bool:  # a is a part of b
        if not cells[a] <= cells[b]:
            return False
        return cells[a] < cells[b] or depth[a] > depth[b]

    for a, b in itertools.combinations(sorted(targets), 2):
        if cells[a] & cells[b] and not (inside(a, b) or inside(b, a)):
            raise ValueError(
                f"target lines overlap: {a} and {b} cover some of the same lane-months and neither "
                "contains the other, so their targets would count them twice"
            )
    top = [a for a in sorted(targets) if not any(inside(a, b) for b in targets)]
    beneath = {}
    for t in top:
        inner = [a for a in sorted(targets) if inside(a, t)]
        beneath[t] = [a for a in inner if not any(inside(a, b) for b in inner)]
    return top, beneath


def _by_lane(fc: Forecast, targets) -> dict[str, dict[str, int]]:
    out = {}
    for lane, months in targets.items():
        lanes = _lanes_beneath(fc, lane)
        out[lane] = {m: _cell_cents(fc, lanes, m) for m in months}
    return out


class _Checks:
    """Implied values of the plan's check lines from one run."""

    def __init__(self, fc: Forecast, assumptions: AssumptionSet, as_of: date):
        self.fc, self.res = fc, assumptions.resolve()
        last = date(as_of.year + (as_of.month == 12), as_of.month % 12 + 1, 1)
        self.stub = fc.months[0] if (last - as_of).days > 1 else None
        self.index = {m: i for i, m in enumerate(fc.months)}

    def period(self, label: str, shift: int = 0):
        """The forecast period index of a month label (shifted back by `shift` months), or why not."""
        y, m = int(label[:4]), int(label[5:7])
        y, m = divmod(y * 12 + m - 1 - shift, 12)
        label = f"{y:04d}-{m + 1:02d}"
        if label not in self.index:
            return None, f"{label} is not a forecast month (measured or beyond the run)"
        if label == self.stub:
            return None, f"{label} is the stub month: only the rest of it is forecast"
        return self.index[label], ""

    def _sum(self, array, lanes, p):
        values = array[lanes, p]
        if np.isnan(values).any():
            return None, "a lane beneath has no forecast future"
        return float(values.sum()), ""

    def won_deals(self, lane, label):
        p, why = self.period(label)
        if p is None:
            return None, why
        v, why = self._sum(self.fc.wins, _lanes_beneath(self.fc, lane), p)
        return (
            v,
            why
            or "forecast wins (open pipeline and new demand) of the lanes beneath, in the month",
        )

    def opportunities_created(self, lane, label):
        p, why = self.period(label)
        if p is None:
            return None, why
        v, why = self._sum(self.fc.admissions, _lanes_beneath(self.fc, lane), p)
        return (
            v,
            why
            or "forecast admissions (opportunities created) of the lanes beneath, in the month",
        )

    def mqls(self, lane, label):
        """A check at a lane of the model, compared with the MQL-driven lanes beneath it only."""
        if "program" in parse_lane_key(lane):
            return (
                None,
                "the model has no program grain: a program is not a lane of the model",
            )
        lanes = _lanes_beneath(self.fc, lane)
        if not lanes:
            return None, f"no lane of the model lies beneath {lane}"
        p, why = self.period(label)
        if p is None:
            return None, why
        col = self.fc.mqls[lanes, p]
        if np.isnan(col).all():
            return None, f"no lane beneath {lane} is driven by MQLs"
        return float(
            np.nansum(col)
        ), "forecast MQLs of the MQL-driven lanes beneath, in the month"

    def mql_sources(self, label) -> set[str]:
        """The sources of the lanes the model drives by MQLs in the month."""
        p, _ = self.period(label)
        if p is None:
            return set()
        return {
            _model_dims(lane).get("source", "")
            for i, lane in enumerate(self.fc.lanes)
            if not np.isnan(self.fc.mqls[i, p])
        }

    def programs_total(self, label, programs: list[PlanLine], totals: list[PlanLine]):
        """The programs' summed MQLs against every MQL lane, only when the program lines are
        verifiably a complete partition of the model's MQL lanes."""
        p, why = self.period(label)
        if p is None:
            return None, why
        stated = sum(x.value for x in programs)
        grand = [x for x in totals if x.lane == "*"]
        if grand and math.isclose(grand[0].value, stated, rel_tol=1e-9, abs_tol=1e-3):
            how = "the plan states a total equal to the sum of the program lines"
        else:
            fed = self.mql_sources(label)
            named = set()
            for x in programs:
                dims = parse_lane_key(x.lane)
                named |= {dims["source"]} if "source" in dims else set()
                if "source.group" in dims:
                    named |= {
                        s for s in fed if SOURCE_GROUP.get(s) == dims["source.group"]
                    }
            if fed and fed <= named:
                how = "the program lines name every MQL-driven source"
            else:
                reason = (
                    f"the plan states a total of {grand[0].value:g}, not the program sum {stated:g}"
                    if grand
                    else "the plan states no total line (lane *) equal to their sum"
                )
                missing = sorted(fed - named)
                return None, (
                    "program lines are not verifiably a complete partition of the model's MQL lanes: "
                    f"{reason}; MQL-driven sources no program line names: {', '.join(missing) or 'none'}"
                )
        v, why = self.mqls_total(label)
        return v, f"{why}; {how}"

    def mqls_total(self, label):
        p, why = self.period(label)
        if p is None:
            return None, why
        col = self.fc.mqls[:, p]
        if np.isnan(col).all():
            return None, "no lane is driven by MQLs"
        return float(
            np.nansum(col)
        ), "forecast MQLs of every MQL-driven lane, in the month"

    def planned_ramped_heads(self, lane, label):
        dims = parse_lane_key(lane)
        team = self._team(dims)
        if team is None:
            return None, "the forecast tracks ramped heads of AE teams only"
        p, why = self.period(
            label, shift=1
        )  # counted at the first of the month: the end of the month before
        if p is None:
            return None, why
        return float(
            self.fc.ramped_heads[self.fc.teams.index(team), p]
        ), "ramped heads at the month's start (the end of the month before)"

    def _team(self, dims):
        if dims.get("role") != "AE":
            return None
        teams = {
            self.fc.lane_team[i]
            for i, lane in enumerate(self.fc.lanes)
            if _model_dims(lane).get("segment") == dims.get("segment")
        }
        return next(iter(teams)) if len(teams) == 1 else None

    def required_heads(self, lane, label):
        dims = parse_lane_key(lane)
        p, why = self.period(label)
        if p is None:
            return None, why
        fc = self.fc
        if dims.get("role") == "AE":
            team = self._team(dims)
            c = self.res.assumptions.get(("carrying_ceiling", team or ""))
            ceiling = (
                getattr(c.payload, "ceiling", None)
                if c and isinstance(c.payload, CarryingCeiling)
                else None
            )
            if not ceiling:
                return None, "no carrying ceiling to turn open deals into heads"
            lanes = [i for i in range(len(fc.lanes)) if fc.lane_team[i] == team]
            stock = (fc.open_start[lanes, p] + fc.open_end[lanes, p]) / 2
            return (
                float(stock.sum()) / ceiling,
                "mean open deals in the month over the plan's deals per ramped AE",
            )
        need = 0.0
        for i, name in enumerate(fc.lanes):
            a = self.res.assumptions.get(("bdr_output", name))
            if a is None or not isinstance(a.payload, BdrOutput) or a.basis != "plan":
                continue
            if np.isnan(fc.admissions[i, p]):
                return None, "a BDR lane has no forecast future"
            need += (
                fc.admissions[i, p] / a.payload.aggregate_rate
                if a.payload.aggregate_rate
                else 0.0
            )
        return (
            (need if need else None),
            "forecast opportunities from BDR lanes over the plan's rate per ramped BDR"
            if need
            else "no plan-stated BDR rate",
        )


CHECKS = {
    "won_deals": "won_deals",
    "opportunities_created": "opportunities_created",
    "mqls": "mqls",
    "provisional_planned_ramped_heads": "planned_ramped_heads",
    "provisional_required_heads": "required_heads",
}


def _check_ties(
    plan: PlanLines, fc: Forecast, assumptions, as_of: date, end: str
) -> tuple[CheckTie, ...]:
    c = _Checks(fc, assumptions, as_of)
    out, programs, totals = [], {}, {}
    for x in sorted(
        (x for x in plan.by_role("check") if x.recorded_at <= end),
        key=lambda x: (x.metric, x.lane, x.period),
    ):
        name = CHECKS.get(x.metric)
        if name is None:
            implied, note = (
                None,
                f"{x.metric} has no implied value in the forward model",
            )
        else:
            implied, note = getattr(c, name)(x.lane, x.period[:7])
        out.append(CheckTie(x.metric, x.lane, x.period, x.value, implied, note))
        if x.metric == "mqls":
            by = programs if "program" in parse_lane_key(x.lane) else totals
            by.setdefault(x.period, []).append(x)
    for period, lines in sorted(programs.items()):
        implied, note = c.programs_total(period[:7], lines, totals.get(period, []))
        stated = sum(
            x.value for x in lines
        )  # the program lines only, never plus a total line
        out.append(CheckTie("mqls", PROGRAMS_LANE, period, stated, implied, note))
    return tuple(out)


def creation_win_curves(assumptions) -> dict:
    """Each model lane's creation-cohort incidence curves in an assumption set: the curves a run draws new opportunities' wins from."""
    out = {}
    for a in assumptions.assumptions:
        if a.kind != "win_probability":
            continue
        inc = getattr(getattr(a.payload, "creation", None), "incidence", None)
        if inc is not None:
            out[a.lane] = inc
    return out


def tie_out(
    snapshot,
    deals,
    roster,
    plan_lines: PlanLines,
    evidence_assumptions: AssumptionSet,
    as_of: date | None = None,
    options: ForecastOptions | None = None,
    evidence_run: bool = False,
    horizon: int | None = None,
) -> TieOut:
    """Run the forward model on the plan's inputs at `as_of` (default the plan's freeze date) and tie
    the plan's target and checks out against it. With `evidence_run`, also report what the evidence's
    own assumptions imply on the plan's lanes. The run reaches the latest target or check month of the
    plan (at least the default horizon); a `horizon` that does not cover a target month is an error."""
    as_of = as_of or plan_lines.frozen_on
    options = options or ForecastOptions()
    end = f"{as_of}T23:59:59Z"
    shape = model_shape(snapshot, roster, as_of, end)
    pa = plan_assumptions(
        plan_lines, evidence_assumptions, shape, as_of, options.fiscal_year_start_month
    )
    run_options = (
        dataclasses.replace(options, carry_ramp=pa.carry_ramp)
        if pa.carry_ramp
        else options
    )
    targets: dict[str, dict[str, int]] = {}
    other = []
    for x in plan_lines.by_role("target"):
        if x.recorded_at > end:
            continue
        if x.metric != TARGET_METRIC:
            other.append(f"{x.metric} on {x.lane}")
            continue
        targets.setdefault(x.lane, {})[x.period[:7]] = round(x.value)
    if not targets:
        raise ValueError("the plan states no bookings target")
    target_months = {m for v in targets.values() for m in v}
    if horizon is None:
        stated_months = target_months | {
            x.period[:7] for x in plan_lines.by_role("check") if x.recorded_at <= end
        }
        horizon = max(
            default_horizon_months(as_of, options.fiscal_year_start_month),
            *(_months_after(as_of, m) for m in stated_months),
        )
    else:
        late = sorted(m for m in target_months if _months_after(as_of, m) > horizon)
        if late:
            raise ValueError(
                f"horizon of {horizon} months after {as_of:%Y-%m} does not cover the target "
                f"month {late[-1]} ({_months_after(as_of, late[-1])} months after)"
            )
    fc = forecast(snapshot, deals, roster, pa.assumptions, as_of, horizon, run_options)
    uncovered = sorted(
        m for m in target_months if m not in fc.months and m not in fc.actual_months
    )
    if uncovered:
        raise ValueError(
            f"the run covers neither measured nor forecast months for target month {uncovered[0]}"
        )
    months = sorted({m for v in targets.values() for m in v})
    year, month = int(months[0][:4]), int(months[0][5:7])
    fiscal_year = year if month >= options.fiscal_year_start_month else year - 1
    top, beneath = _arrange(fc, targets)
    implied = _by_lane(fc, targets)
    by_lane = tuple(
        BookingsTie(lane, sum(t.values()), sum(implied[lane].values()))
        for lane, t in sorted(targets.items())
    )
    month_ties = tuple(
        MonthTie(lane, m, t, implied[lane][m])
        for lane, ms in sorted(targets.items())
        for m, t in sorted(ms.items())
    )
    tie = {b.lane: b for b in by_lane}
    parts = tuple(
        TargetParts(
            t, tie[t].target_cents, tie[t].implied_cents, tuple(tie[a] for a in inner)
        )
        for t, inner in beneath.items()
        if inner
    )
    evidence_implied = None
    if evidence_run:
        ev = forecast(
            snapshot, deals, roster, evidence_assumptions, as_of, horizon, options
        )
        evidence_implied = {
            lane: sum(v.values()) for lane, v in _by_lane(ev, targets).items()
        }
    return TieOut(
        plan_lines.plan_version, str(as_of), fiscal_year, by_lane, month_ties,
        _check_ties(plan_lines, fc, pa.assumptions, as_of, end), pa.not_stated, pa.snapshot_inputs,
        pa.unused, pa.used, pa.derivations, fc, fc.manifest, tuple(sorted(set(other))),
        evidence_implied, run_options, tuple(top), parts, creation_win_curves(pa.assumptions),
    )  # fmt: skip
