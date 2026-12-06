"""The gap bridge: the target less the current forecast, reconciled as three named differences.

Five runs, all fiscal-year bookings in integer cents, in total and by the plan's own top lanes (the
coarsest target lines, as `tie_out` reports them):

* A, the target: the sum of the plan's bookings target lines.
* B, `tie_out` at the freeze date: the plan's inputs run from the freeze-date state.
* C0, the plan's inputs and the freeze-date evidence for everything the plan does not state (the set
  B used), run from today's state.
* C, the plan's inputs run from today's state: actuals through T as recorded, the open pipeline and
  queue as they stand at T, and the plan's stated assumptions for everything after T (what the plan
  does not state is the evidence at T, so C and D share it).
* D, the current forecast: the evidence assumptions at T, from today's state.

The parts sum to A - D exactly, in cents, in total and for every top lane:

1. `plan_never_tied` = A - B: the plan's own inputs never delivered its target.
2. B - C, in two sublines. `state_against_phasing` = B - C0: what has closed and what is open against
   the plan's phasing, the evidence held at the freeze date. Described, not further divided, by
   `phasing`: the closed bookings through T against the plan run's bookings for the same months, and
   the open pipeline's expected bookings in C. `evidence_refresh_of_unstated_inputs` = C0 - C: what
   re-estimating the evidence the plan does not state, from the freeze date to T, moved.
3. `assumptions_not_holding` = C - D, itemized: for each plan input series (one metric on one plan
   lane, as `Derivation` groups them), two conditional what-ifs (`WhatIf`), measured from the two
   sides and never added up:
   * `removal_dollars`, anchored on C, what exists now: C less the run with only that series swapped
     from the plan's value to the evidence value at T, every other plan assumption held;
   * `add_back_dollars`, anchored on D, the forecast: the evidence set at T with only that item set to
     the plan's value, run from today's state, less D.
   Neither is a share of C - D. `unattributed_remainder` is (C - D) less the sum of the removal
   dollars: interactions between items, plus items with no isolated swap. `add_back_remainder` is
   (C - D) less the sum of the add-back dollars. Each is its own line, never spread over the items;
   `items_without_dollars` lists the items with no figure on either side, and why.

A dollar total can hide an incomplete run, so each run carries, per top lane, which model lanes had no
future production, which rest on a fallback and the evidence-supported subtotal (`RunStatus`); a lane
whose runs differ in which model lanes have no future is `comparable=False`, its parts still reported,
marked with what differs. Runs that differ in which lanes rest on a fallback are still comparable, but
`fallback_fills_differ`, with the fiscal-year dollars each run carries on its fallback-filled lanes.

Runs are expectation runs of the forward model; the number of forward runs is B, C0, C, D and up to two
per item. The runs at T share one `prepare` per distinct options. Each run reads what its state's cutoff
(`State.known_at`) allows: B the freeze state's, the others today's; a state holding anything newer
than its own cutoff is an error. The plan's `target` and `check` lines never enter a run.
"""

import dataclasses
from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

import numpy as np

from ..contract.keys import parse_lane_key
from ..contract.plan import PlanLines
from .assumptions import (
    AeSelfSourcing,
    AssumptionSet,
    BdrOutput,
    CarryingCeiling,
    DealSize,
    Heads,
    OffersPerMql,
    Ramp,
    Unestimated,
    WinProbability,
)
from .clock import as_instant, check_clocks
from .engine import run
from .forecast import (
    Forecast,
    ForecastOptions,
    assemble,
    default_horizon_months,
)
from .inputs import prepare
from .manifest import MODEL_VERSION, RunManifest, fingerprint, options_fingerprint
from .plan_assumptions import (
    MONTH_DAYS,
    _median_day,
    _plan_year,
    model_shape,
    plan_assumptions,
)
from .projection import make_periods
from .roster import month_bounds, survival_median
from .tieout import (
    _arrange,
    _by_lane,
    _cell_cents,
    _forecast_cents,
    _lanes_beneath,
    _months_after,
    tie_out,
)

__all__ = [
    "FUNNEL_LINK",
    "CurveChange",
    "GapBridge",
    "Identity",
    "Item",
    "LaneBridge",
    "NoDollars",
    "Phasing",
    "RunStatus",
    "State",
    "WhatIf",
    "funnel_link",
    "gap_bridge",
]

# the funnel link of each plan metric: where in the funnel an assumption that is not holding bites
FUNNEL_LINK = {
    "mql_to_opportunity": "conversion",
    "provisional_bdr_opps_per_ramped_month": "demand",
    "provisional_ae_self_sourced_per_ramped_month": "demand",
    "provisional_carrying_capacity_per_ae": "capacity",
    "provisional_ramp_days": "capacity",
    "provisional_hire_slip_days": "capacity",
    "provisional_planned_heads": "capacity",
    "win_rate": "win rate",
    "average_deal": "deal size",
    "sales_cycle_median": "cycle",
}


_SAID = {"mql": "MQL", "mqls": "MQLs", "ae": "AE", "bdr": "BDR"}


def _say(token: str) -> str:
    """A field name as the reader says it: 'offers_per_mql' is 'offers per MQL'."""
    return " ".join(
        _SAID.get(w, w) for w in token.replace("provisional_", "").split("_")
    )


def funnel_link(metric: str) -> str:
    return FUNNEL_LINK.get(metric, "other")


WHAT_IF = "conditional what-if: C less the run with only this item swapped to the evidence at T"
ADD_BACK = "conditional what-if: the evidence at T with only this item set to the plan's value, less D"


@dataclass(frozen=True)
class State:
    """What a run as of one date reads: the snapshot, deals and roster built as of that date, and the
    evidence assumptions estimated as of it."""

    snapshot: object
    deals: object
    roster: object
    evidence: AssumptionSet
    as_of: date  # T of the state: nothing in it is about a later date
    known_at: str  # K of the state: nothing in it was recorded after this instant


@dataclass(frozen=True)
class LaneBridge:
    """The four runs on one top lane (or in total), in cents, and the three parts."""

    lane: str
    target_cents: int  # A
    freeze_implied_cents: int  # B
    plan_from_today_cents: int  # C
    forecast_cents: int  # D
    freeze_evidence_from_today_cents: int  # C0
    comparable: bool = (
        True  # False: the runs differ in which model lanes they could forecast
    )
    not_comparable: str = ""  # "not comparable: <what differs>", or empty
    fallback_fills_differ: bool = (
        False  # the runs differ in which lanes rest on a fallback
    )
    fallback_fill_cents: tuple[
        tuple[str, int], ...
    ] = ()  # (run, fiscal-year cents its fallback-filled lanes carry)

    @property
    def plan_never_tied(self) -> int:
        return self.target_cents - self.freeze_implied_cents

    @property
    def state_against_phasing(self) -> int:
        return self.freeze_implied_cents - self.freeze_evidence_from_today_cents

    @property
    def evidence_refresh_of_unstated_inputs(self) -> int:
        return self.freeze_evidence_from_today_cents - self.plan_from_today_cents

    @property
    def assumptions_not_holding(self) -> int:
        return self.plan_from_today_cents - self.forecast_cents

    @property
    def gap_cents(self) -> int:
        return self.target_cents - self.forecast_cents


@dataclass(frozen=True)
class RunStatus:
    """How complete one run was on one top lane: which model lanes beneath it had no future (a dollar
    total then holds their open pipeline alone), which rest on a fallback, the bookings that rest on
    evidence alone, and the run's flags on those lanes."""

    run: str
    lane: str
    unavailable: tuple[tuple[str, str], ...]  # (model lane, why)
    filled: tuple[
        str, ...
    ]  # model lanes whose production or open pipeline rests on a fallback
    fills: tuple[
        str, ...
    ]  # "kind lane (source)" of the fallbacks that name a model lane beneath
    flags: tuple[str, ...]  # codes of the run's flags scoped to a lane beneath
    supported_cents: (
        int  # actuals plus the evidence-supported forecast, over the target months
    )
    total_cents: int
    filled_cents: int = (
        0  # the target months' cents carried by the fallback-filled lanes
    )


@dataclass(frozen=True)
class Phasing:
    """Part 2 described, not divided: for a lane, the months of the year closed by T."""

    lane: str
    closed_cents: int  # bookings of the closed months, as recorded
    plan_run_same_months_cents: int  # what the plan run B booked in those same months
    open_pipeline_cents: int  # the open pipeline's expected bookings in C, over the year's forecast months
    new_demand_cents: (
        int  # the rest of C: demand yet to arrive (with the cells' cent rounding)
    )
    current_month_forecast_cents: int = 0  # the forecast of the rest of T's month, when T is mid-month (in the two lines above)


@dataclass(frozen=True)
class WhatIf:
    """Dollars of a conditional what-if, never a bare number; `kind` says which. `cents` is None, with
    the `reason`, when the run could not be built; its amount then stays in the remainder."""

    cents: int | None
    by_lane: tuple[tuple[str, int], ...] = ()
    reason: str = ""
    kind: str = WHAT_IF


@dataclass(frozen=True)
class CurveChange:
    """One curve an item changes: the plan's value, what replaces it in the swap, and from where."""

    curve: str
    plan: tuple[float, ...]  # weights by tenure month
    replacement: (
        tuple[float, ...] | None
    )  # None: nothing replaces it (`source` says why)
    source: str


@dataclass(frozen=True)
class Item:
    """One plan input series (a metric on a plan lane) that is not holding, or is."""

    metric: str
    plan_lane: str
    unit: str
    plan_value: float  # the stated value (for a series that steps, the last month's)
    evidence_value: (
        float | None
    )  # at T, over the model lanes the series reaches; None with `evidence_note`
    evidence_note: str
    evidence_count: (
        float | None
    )  # events behind the evidence value (provenance), summed over lanes
    evidence_exposure: float | None  # sample size or exposure behind it
    model_lanes: tuple[str, ...]
    removal_dollars: WhatIf  # anchored on C
    add_back_dollars: WhatIf  # anchored on D
    owner: str  # the author of the plan line
    funnel_link: str
    curves: tuple[CurveChange, ...] = ()  # a compound item lists each curve it changes


@dataclass(frozen=True)
class NoDollars:
    """An item's measure ("removal" or "add_back") that gave no figure, and why."""

    item: str
    measure: str
    reason: str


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
    items: tuple[Item, ...] = ()
    unattributed: tuple[
        tuple[str, int], ...
    ] = ()  # the unattributed remainder (C - D less the removal dollars), by top lane
    add_back_unattributed: tuple[
        tuple[str, int], ...
    ] = ()  # C - D less the add-back dollars, by top lane
    unstated_shared: int = (
        0  # assumptions the plan does not state that differ between C and D: zero
    )
    run_status: tuple[RunStatus, ...] = ()  # per run (B, C0, C, D) and top lane
    notes: tuple[
        str, ...
    ] = ()  # what the bridge did that a reader must know, never silently

    @property
    def total(self) -> LaneBridge:
        rows = self.by_lane
        bad = [x for x in rows if not x.comparable]
        why = (
            bad[0].not_comparable
            if len(bad) == 1
            else "; ".join(f"{x.lane}: {x.not_comparable}" for x in bad)
        )
        runs = dict.fromkeys(r for x in rows for r, _ in x.fallback_fill_cents)
        return LaneBridge(
            "*",
            sum(x.target_cents for x in rows),
            sum(x.freeze_implied_cents for x in rows),
            sum(x.plan_from_today_cents for x in rows),
            sum(x.forecast_cents for x in rows),
            sum(x.freeze_evidence_from_today_cents for x in rows),
            not bad,
            why,
            any(x.fallback_fills_differ for x in rows),
            tuple(
                (r, sum(dict(x.fallback_fill_cents).get(r, 0) for x in rows))
                for r in runs
            ),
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
    def unattributed_remainder(self) -> int:
        """(C - D) less the sum of the items' removal dollars: interactions between items, plus items
        with no isolated swap. Its own line, never spread over the items."""
        return sum(r for _, r in self.unattributed)

    @property
    def add_back_remainder(self) -> int:
        """(C - D) less the sum of the items' add-back dollars, the D-anchored figure beside
        `unattributed_remainder`: its own line, never spread over the items."""
        return sum(r for _, r in self.add_back_unattributed)

    @property
    def items_without_dollars(self) -> tuple[NoDollars, ...]:
        """Each item and measure that contributed no dollars, with why."""
        return tuple(
            NoDollars(f"{i.metric} on {i.plan_lane or '*'}", measure, what.reason)
            for i in self.items
            for measure, what in (
                ("removal", i.removal_dollars),
                ("add_back", i.add_back_dollars),
            )
            if what.cents is None
        )

    @property
    def phasing_total(self) -> Phasing:
        rows = self.phasing
        return Phasing(
            "*",
            sum(p.closed_cents for p in rows),
            sum(p.plan_run_same_months_cents for p in rows),
            sum(p.open_pipeline_cents for p in rows),
            sum(p.new_demand_cents for p in rows),
            sum(p.current_month_forecast_cents for p in rows),
        )

    def reconciles(self) -> tuple[Identity, ...]:
        out = []
        for x in (*self.by_lane, self.total):
            out.append(
                Identity(
                    "the parts sum to target less forecast",
                    x.lane,
                    x.plan_never_tied
                    + x.state_against_phasing
                    + x.evidence_refresh_of_unstated_inputs
                    + x.assumptions_not_holding,
                    x.target_cents - x.forecast_cents,
                )
            )
            out.append(
                Identity(
                    "state and evidence refresh sum to the freeze run less the plan run from today",
                    x.lane,
                    x.state_against_phasing + x.evidence_refresh_of_unstated_inputs,
                    x.freeze_implied_cents - x.plan_from_today_cents,
                )
            )
        for name, measure, rests in (
            ("items and the unattributed remainder sum to C less D", "removal_dollars", self.unattributed),
            ("items (add-back) and the add-back remainder sum to C less D", "add_back_dollars", self.add_back_unattributed),
        ):  # fmt: skip
            out.append(
                Identity(
                    name,
                    "*",
                    sum(getattr(i, measure).cents or 0 for i in self.items)
                    + sum(r for _, r in rests),
                    self.total.assumptions_not_holding,
                )
            )
            for lane, rest in rests:
                row = next(x for x in self.by_lane if x.lane == lane)
                got = sum(
                    dict(getattr(i, measure).by_lane).get(lane, 0) for i in self.items
                )
                out.append(
                    Identity(name, lane, got + rest, row.assumptions_not_holding)
                )
        out.append(
            Identity(
                "plan states nothing else: C and D share every other assumption",
                "*",
                self.unstated_shared,
                0,
            )
        )
        return tuple(out)


class _Runs:
    """Expectation runs from one state at T: one `prepare` per distinct options."""

    def __init__(self, state: State, as_of: date, horizon: int, known: str):
        self.state, self.as_of, self.horizon, self.known = state, as_of, horizon, known
        self.periods = make_periods(as_of, horizon)
        self.preps: dict[str, object] = {}

    def forecast(
        self, assumptions: AssumptionSet, options: ForecastOptions
    ) -> Forecast:
        s, key = self.state, options_fingerprint(options)
        if key not in self.preps:
            self.preps[key] = prepare(
                s.snapshot,
                s.deals,
                s.roster,
                self.as_of,
                self.known,
                self.periods,
                options,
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


def _check_state(label: str, state: State) -> None:
    """A state holds nothing newer than its own cutoff: its evidence (every estimate's provenance and
    recording time), and a snapshot of months that began by its date. The deals and the roster carry
    their own two clocks and are read only up to the cutoff (a run filters them at K), so a record
    entered later is never read; nothing in them is rejected."""
    check_clocks(state.as_of, state.known_at)
    cutoff = as_instant(state.known_at)
    for a in state.evidence.resolve().assumptions.values():
        p = a.provenance
        if (
            as_instant(p.known_at) > cutoff
            or as_instant(a.recorded_at) > cutoff
            or p.as_of > str(state.as_of)
        ):
            raise ValueError(
                f"the {label} state's evidence for {a.key} is later than its cutoff "
                f"(as of {p.as_of}, known at {p.known_at}; the state is as of {state.as_of}, "
                f"known at {state.known_at})"
            )
    ahead = [m for m in state.snapshot.months if month_bounds(m)[0] > state.as_of]
    if ahead:
        raise ValueError(
            f"the {label} state's snapshot holds {ahead[0]}, a month after its date {state.as_of}"
        )


def _resolve_top(targets, *lane_sets) -> list[str]:
    """The coarsest target lines, resolved against the union of the lanes of every state (and against
    each one's own) with the rule `tie_out` applies: two lines that share a lane-month must be nested,
    or the targets, and the runs and item dollars read through them, would count it twice."""
    top = None
    for lanes in (*lane_sets, tuple(dict.fromkeys(x for s in lane_sets for x in s))):
        top = _arrange(SimpleNamespace(lanes=tuple(lanes)), targets)[0]
    return top


UNIDENTIFIED_MEDIAN = "the evidence's start-delay median is not identified"


def _evidence_value(metric, plan_lane, derivs, evidence, shape):
    """(value, note, count, exposure): the evidence at T for one plan series, over the model lanes it
    reaches (an average weighted by each lane's exposure), in the plan's own unit."""
    values, weights, count, exposure, note = [], [], 0.0, 0.0, ""

    def add(a, v):
        prov = a.provenance
        values.append(v)
        weights.append(prov.exposure)

    def ev(kind, lane):
        found = evidence.resolve().assumptions.get((kind, lane))
        return found if found and not isinstance(found.payload, Unestimated) else None

    dims = parse_lane_key(plan_lane) if plan_lane else {}
    for d in derivs:
        a = ev(d.kind, d.lane)
        if a is None:
            note = f"no {_say(d.kind)} estimate for {' / '.join(parse_lane_key(d.lane).values())} as of the reporting date"
            continue
        p = a.payload
        v = None
        if (
            metric == "win_rate"
            and isinstance(p, WinProbability)
            and p.creation
            and p.creation.incidence
        ):
            inc = p.creation.incidence
            v = inc.win[-1] / (inc.win[-1] + inc.loss[-1])
        elif (
            metric == "sales_cycle_median"
            and isinstance(p, WinProbability)
            and p.creation
            and p.creation.incidence
        ):
            v = float(_median_day(p.creation.incidence))
        elif metric == "average_deal" and isinstance(p, DealSize):
            v = p.expected_dollars * 100.0
        elif (
            metric == "mql_to_opportunity"
            and isinstance(p, OffersPerMql)
            and shape.offer_ratio.get(d.lane)
        ):
            v = p.per_mql / shape.offer_ratio[d.lane]
        elif metric in (
            "provisional_bdr_opps_per_ramped_month",
            "provisional_ae_self_sourced_per_ramped_month",
        ) and isinstance(p, (BdrOutput, AeSelfSourcing)):
            v = p.aggregate_rate
        elif metric == "provisional_carrying_capacity_per_ae" and isinstance(
            p, CarryingCeiling
        ):
            v = p.ceiling
        elif metric == "provisional_ramp_days" and isinstance(p, Ramp):
            first = next((m for m, w in enumerate(p.weights, 1) if w >= 0.5), None)
            if first is not None:
                v = (first - 0.5) * MONTH_DAYS
                note = "the midpoint of the first tenure month at which the ramp weight reaches 0.5"
        elif metric == "provisional_hire_slip_days" and isinstance(p, Heads):
            mine = [r for r in p.requisitions if r.role == dims.get("role")]
            if mine:
                delay = mine[0].delay
                count += delay.n_completed
                exposure += delay.n_completed + delay.n_open
                median = survival_median(delay.days, delay.survival)
                if median is None:
                    note = (
                        f"{UNIDENTIFIED_MEDIAN}: survival stays above one half through the "
                        f"{delay.max_followup}-day follow-up"
                    )
                    continue
                v = float(median)
                note = (
                    "the median start delay of the evidence's requisitions of the role"
                )
                values.append(v)
                weights.append(1.0)
                continue
        elif metric == "provisional_planned_heads" and isinstance(p, Heads):
            n = sum(r.role == dims.get("role") for r in p.requisitions)
            note = f"the estimate has {n} requisitions of the role, so planned headcount by month is not one value to compare"
            count += n
            continue
        if v is None:
            note = (
                note
                or f"no {_say(metric)} estimate to set beside the plan's as of the reporting date"
            )
            continue
        add(a, v)
        count += a.provenance.count
        exposure += a.provenance.exposure
    if not values:
        return None, note, (count or None), (exposure or None)
    total = sum(weights)
    value = (
        sum(v * w for v, w in zip(values, weights, strict=True)) / total
        if total > 0
        else sum(values) / len(values)
    )
    return value, note, count, exposure


def _plan_series(plan_lines, metric, lane, as_of, start_month):
    year = set(_plan_year(as_of, start_month))
    lines = sorted(
        (
            x
            for x in plan_lines.by_role("input")
            if (x.metric, x.lane) == (metric, lane)
            and x.recorded_at <= f"{as_of}T23:59:59Z"
        ),
        key=lambda x: x.period,
    )
    return [x for x in lines if x.period in year] or lines


def _label(metric: str, plan_lane: str) -> str:
    return f"{metric} on {plan_lane or '*'}"


def _other_heads(heads, metric: str, plan_lane: str) -> set[str]:
    """The requisitions of a heads payload that the swapped series does not set: for a slip, all but
    the delay of its role's; for planned heads, all but its own requisitions and the evidence's of its role."""
    dims = parse_lane_key(plan_lane) if plan_lane else {}
    role, seg = dims.get("role"), dims.get("segment") or "all"
    out = set()
    for r in heads.requisitions:
        if metric == "provisional_hire_slip_days" and r.role == role:
            r = dataclasses.replace(r, delay=None)
        elif metric == "provisional_planned_heads":
            planned = r.req_id.startswith("PLAN-")
            if r.req_id.startswith(f"PLAN-{role}-{seg}-") or (
                not planned and r.role == role
            ):
                continue
        out.add(repr(r))
    return out


def _derived(d) -> tuple:
    """What one derivation says: this plan series set this assumption by this rule."""
    return (d.kind, d.lane, d.metric, d.plan_lane, d.rule)


class _Swaps:
    """Each plan series measured alone from both sides: swapped in C to the evidence at T and run
    again (removal), and laid over the evidence at T and run again (add-back)."""

    def __init__(
        self,
        plan_lines,
        today,
        runs,
        shape,
        options,
        as_of,
        fc_c,
        pa_c,
        fc_d,
        targets,
        top,
    ):
        self.plan, self.today, self.runs, self.shape = plan_lines, today, runs, shape
        self.options, self.as_of, self.fc_c, self.pa_c = options, as_of, fc_c, pa_c
        self.fc_d = fc_d
        self.targets, self.top = targets, top
        self.c, self.d = _by_lane(fc_c, targets), _by_lane(fc_d, targets)
        self.manifests: list[tuple[str, RunManifest]] = []

    def groups(self):
        out: dict[tuple[str, str], list] = {}
        for d in self.pa_c.derivations:
            out.setdefault((d.metric, d.plan_lane), []).append(d)
        return out

    def also_changed(self, metric, plan_lane, derivs, pa) -> list[str]:
        """The other plan series the swap changed besides the one removed: a derivation that went or
        arrived, an assumption it did not set that moved, or the part of the heads it does not set."""
        mine = (metric, plan_lane)
        c_derived = [
            d for d in self.pa_c.derivations if (d.metric, d.plan_lane) != mine
        ]
        now = {_derived(e) for e in pa.derivations}
        gone = {_derived(d) for d in c_derived} - now
        came = now - {_derived(d) for d in self.pa_c.derivations}
        out = {_label(d[2], d[3]) for d in (*gone, *came)}
        base, swapped = (
            self.pa_c.assumptions.resolve().assumptions,
            pa.assumptions.resolve().assumptions,
        )
        mine_keys = {(d.kind, d.lane) for d in derivs}
        for key in base.keys() | swapped.keys():
            if key in mine_keys and key != ("heads", "*"):
                continue  # the swap's own assumption; other series that share it are the derivations'
            same = key in base and key in swapped
            if key == ("heads", "*") and mine_keys & {key}:
                same = same and _other_heads(
                    base[key].payload, metric, plan_lane
                ) == _other_heads(swapped[key].payload, metric, plan_lane)
            else:
                same = same and repr(base[key].payload) == repr(swapped[key].payload)
            if not same:
                setters = {
                    _label(d.metric, d.plan_lane)
                    for d in c_derived
                    if (d.kind, d.lane) == key
                }
                out |= setters or {f"{key[0]} for {key[1]}"}
        if pa.carry_ramp != self.pa_c.carry_ramp and metric != "provisional_ramp_days":
            out.add("the capacity ramp")
        return sorted(out)

    def swap(self, metric, plan_lane, derivs) -> WhatIf:
        label = f"swap {_label(metric, plan_lane)}"
        rest = dataclasses.replace(
            self.plan,
            lines=tuple(
                x
                for x in self.plan.lines
                if not (x.role == "input" and (x.metric, x.lane) == (metric, plan_lane))
            ),
        )
        try:
            pa = plan_assumptions(
                rest,
                self.today.evidence,
                self.shape,
                self.as_of,
                self.options.fiscal_year_start_month,
            )
            have = {_derived(d) for d in self.pa_c.derivations}
            shadowed = [
                e.lane
                for e in pa.derivations
                if e.metric == metric and _derived(e) not in have
            ]  # a line of the metric C did not use, that takes over what this one derived
            if shadowed:
                return WhatIf(
                    None,
                    reason=f"a broader plan line of {metric} covers {', '.join(sorted(set(shadowed)))} once this one is out, so the swap would not reach the evidence",
                )
            if changed := self.also_changed(metric, plan_lane, derivs, pa):
                return WhatIf(
                    None,
                    reason=f"an isolated swap is not available: removing {_label(metric, plan_lane)} also changes {', '.join(changed)}",
                )
            options = (
                dataclasses.replace(self.options, carry_ramp=pa.carry_ramp)
                if pa.carry_ramp
                else self.options
            )
            fc = self.runs.forecast(pa.assumptions, options)
        except (ValueError, KeyError) as error:
            return WhatIf(None, reason=f"the swap did not run: {error}")
        lost = sorted(set(fc.unavailable) - set(self.fc_c.unavailable))
        if lost:
            return WhatIf(
                None, reason=f"the swap run has no forecast for {', '.join(lost)}"
            )
        self.manifests.append((label, fc.manifest))
        swapped = _by_lane(fc, self.targets)
        by_lane = tuple(
            (lane, sum(self.c[lane].values()) - sum(swapped[lane].values()))
            for lane in self.top
        )
        return WhatIf(sum(v for _, v in by_lane), by_lane)

    def add_back(self, metric, plan_lane, derivs) -> WhatIf:
        """The evidence set at T with only this item set to the plan's value, run from today's state,
        less D. The plan's value is built alone over the evidence (so a series that needs another plan
        line to apply cannot be added back alone), then laid only over the assumptions it sets in C."""
        label = f"add back {_label(metric, plan_lane)}"
        alone = dataclasses.replace(
            self.plan,
            lines=tuple(
                x
                for x in self.plan.lines
                if x.role != "input" or (x.metric, x.lane) == (metric, plan_lane)
            ),
        )
        keys = {(d.kind, d.lane) for d in derivs}
        try:
            pa = plan_assumptions(
                alone,
                self.today.evidence,
                self.shape,
                self.as_of,
                self.options.fiscal_year_start_month,
            )
            missing = {_derived(d) for d in derivs} - {
                _derived(e) for e in pa.derivations
            }
            if missing:
                why = next(
                    (
                        u.reason
                        for u in pa.unused
                        if (u.metric, u.lane) == (metric, plan_lane)
                    ),
                    "it was not derived without the plan's other lines",
                )
                return WhatIf(
                    None,
                    reason=f"the plan value cannot be imposed on the evidence set alone: {why}",
                    kind=ADD_BACK,
                )
            base = self.today.evidence.resolve().assumptions
            laid = AssumptionSet(
                "plan",
                tuple(
                    a
                    if a.key in keys or a.key not in base
                    else dataclasses.replace(base[a.key], basis="plan")
                    for a in pa.assumptions.assumptions
                ),
            )
            options = (
                dataclasses.replace(self.options, carry_ramp=pa.carry_ramp)
                if pa.carry_ramp
                else self.options
            )
            fc = self.runs.forecast(laid, options)
        except (ValueError, KeyError) as error:
            return WhatIf(
                None, reason=f"the add-back did not run: {error}", kind=ADD_BACK
            )
        lost = sorted(set(fc.unavailable) - set(self.fc_d.unavailable))
        if lost:
            return WhatIf(
                None,
                reason=f"the add-back run has no forecast for {', '.join(lost)}",
                kind=ADD_BACK,
            )
        self.manifests.append((label, fc.manifest))
        added = _by_lane(fc, self.targets)
        by_lane = tuple(
            (lane, sum(added[lane].values()) - sum(self.d[lane].values()))
            for lane in self.top
        )
        return WhatIf(sum(v for _, v in by_lane), by_lane, kind=ADD_BACK)

    def curves(self, metric, plan_lane) -> tuple[CurveChange, ...]:
        """The curves a ramp swap changes. The sourcing ramp goes back to the evidence's estimate;
        the AE ramp is also the one the capacity model counts ramped heads by (`carry_ramp`), which goes
        back to the option's default. Nothing else is a compound item."""
        if metric != "provisional_ramp_days":
            return ()
        role = parse_lane_key(plan_lane).get("role")
        have = self.pa_c.assumptions.resolve().assumptions.get(("ramp", f"role={role}"))
        found = self.today.evidence.resolve().assumptions.get(("ramp", f"role={role}"))
        evidence = found.payload if found and isinstance(found.payload, Ramp) else None
        out = [
            CurveChange(
                f"sourcing ramp ({role})",
                have.payload.weights if have else (),
                evidence.weights if evidence else None,
                "evidence estimate at T"
                if evidence
                else "none: the evidence has no ramp for the role",
            )
        ]
        if self.pa_c.carry_ramp:
            out.append(
                CurveChange(
                    "capacity ramp",
                    self.pa_c.carry_ramp.weights,
                    self.options.carry_ramp.weights,
                    "option default (options.carry_ramp)",
                )
            )
        return tuple(out)

    def items(self, evidence_shape) -> tuple[Item, ...]:
        out = []
        for (metric, plan_lane), derivs in self.groups().items():
            lines = _plan_series(
                self.plan,
                metric,
                plan_lane,
                self.as_of,
                self.options.fiscal_year_start_month,
            )
            value, note, count, exposure = _evidence_value(
                metric, plan_lane, derivs, self.today.evidence, evidence_shape
            )
            owners = sorted({x.author for x in lines})
            if note.startswith(UNIDENTIFIED_MEDIAN):
                swap = WhatIf(None, reason=note)
                add_back = WhatIf(None, reason=note, kind=ADD_BACK)
            else:
                swap = self.swap(metric, plan_lane, derivs)
                add_back = self.add_back(metric, plan_lane, derivs)
            out.append(
                Item(
                    metric, plan_lane, lines[0].unit, lines[-1].value, value, note, count, exposure,
                    tuple(sorted({d.lane for d in derivs})), swap,
                    add_back, ", ".join(owners), funnel_link(metric), self.curves(metric, plan_lane),
                )
            )  # fmt: skip
        out.sort(
            key=lambda i: (
                i.removal_dollars.cents is None,
                -abs(i.removal_dollars.cents or 0),
                i.metric,
                i.plan_lane,
            )
        )
        return tuple(out)


def _freeze_evidence(freeze: AssumptionSet, today: AssumptionSet):
    """The freeze-date evidence, completed by today's for every input it never estimated (a lane that
    exists today and did not at the freeze date): (the set, a note or "")."""
    have = freeze.resolve().assumptions
    added = [a for a in today.resolve().assumptions.values() if a.key not in have]
    merged = AssumptionSet("evidence", (*have.values(), *added))
    if not added:
        return merged, ""
    lanes = ", ".join(sorted({a.lane for a in added}))
    return merged, (
        f"no estimate at the freeze date for {len(added)} input(s) for {lanes}, "
        "so the freeze run uses today's estimates for them"
    )


def _status(run: str, fc: Forecast, lane: str, targets) -> RunStatus:
    """What one run's forecast says about the model lanes beneath one top lane."""
    beneath = _lanes_beneath(fc, lane)
    names = [fc.lanes[i] for i in beneath]
    unavailable = tuple((n, fc.unavailable[n]) for n in names if n in fc.unavailable)
    n_lanes = len(fc.lanes)
    filled_open = (
        fc.filled_open if fc.filled_open is not None else np.zeros(n_lanes, bool)
    )
    filled_new = (
        fc.filled_new if fc.filled_new is not None else np.zeros((n_lanes, 1), bool)
    )
    filled_at = [
        i
        for i in beneath
        if bool(filled_open[i]) or bool(np.asarray(filled_new[i]).any())
    ]
    filled = tuple(fc.lanes[i] for i in filled_at)
    fills = tuple(
        f"{f.kind} {f.lane} ({f.source})" for f in fc.fills if f.lane in names
    )
    flags = tuple(sorted({f.code for f in fc.flags if f.scope in names}))
    months = targets[lane]
    supported = sum(
        int(fc.actual_bookings_cents[beneath, fc.actual_months.index(m)].sum())
        for m in months
        if m in fc.actual_months
    ) + sum(
        _forecast_cents(fc.supported_bookings, beneath, fc.months.index(m))
        for m in months
        if m in fc.months
    )
    total = sum(_cell_cents(fc, beneath, m) for m in months)
    carried = sum(_cell_cents(fc, filled_at, m) for m in months) if filled_at else 0
    return RunStatus(
        run, lane, unavailable, filled, fills, flags, supported, total, carried
    )


def _not_comparable(statuses: list[RunStatus]) -> str:
    """Why the runs on one top lane are not comparable, or empty: they differ in which model lanes
    have no future production (a total then holds their open pipeline alone). Which lanes rest on a
    fallback is reported apart (`_fills_differ`): every run fills some thin lanes."""
    sets = {s.run: {n for n, _ in s.unavailable} for s in statuses}
    if len({frozenset(v) for v in sets.values()}) <= 1:
        return ""
    return "not comparable: future unavailable differs: " + ", ".join(
        f"{r} {'; '.join(sorted(v)) or 'none'}" for r, v in sets.items()
    )


def _fills_differ(statuses: list[RunStatus]) -> bool:
    """Whether the runs on one top lane differ in which model lanes rest on a fallback."""
    return len({frozenset(s.filled) for s in statuses}) > 1


def _unstated_differences(pa, evidence) -> int:
    """How many assumptions the plan does not state differ from the evidence at T: none, by construction."""
    stated = {(d.kind, d.lane) for d in pa.derivations}
    base = evidence.resolve().assumptions
    return sum(
        repr(a.payload) != repr(base[a.key].payload)
        for a in pa.assumptions.assumptions
        if a.key not in stated
    )


def _phasing(
    fc_b: Forecast, fc_c: Forecast, targets, top, c_cents
) -> tuple[Phasing, ...]:
    out = []
    for lane in top:
        in_b, in_c = _lanes_beneath(fc_b, lane), _lanes_beneath(fc_c, lane)
        closed_months = [m for m in targets[lane] if m in fc_c.actual_months]
        closed = sum(
            int(fc_c.actual_bookings_cents[in_c, fc_c.actual_months.index(m)].sum())
            for m in closed_months
        )  # as recorded: the rest of T's month, when T is mid-month, is not closed
        stub = sum(
            _forecast_cents(fc_c.bookings, in_c, fc_c.months.index(m))
            for m in closed_months
            if m in fc_c.months
        )
        same = sum(_cell_cents(fc_b, in_b, m) for m in closed_months)
        open_pipeline = sum(
            _forecast_cents(fc_c.bookings_open, in_c, fc_c.months.index(m))
            for m in targets[lane]
            if m in fc_c.months
        )
        out.append(
            Phasing(
                lane,
                closed,
                same,
                open_pipeline,
                c_cents[lane] - closed - open_pipeline,
                stub,
            )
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
    if options.known_at:
        raise ValueError(
            "the bridge takes each run's cutoff from its state, not from options"
        )
    frozen = plan_lines.frozen_on
    for label, state, when in (("freeze", freeze, frozen), ("today", today, as_of)):
        if state.as_of != when:
            raise ValueError(
                f"the {label} state is as_of {state.as_of}, but the bridge needs {when}"
            )
        _check_state(label, state)
    tie = tie_out(
        freeze.snapshot, freeze.deals, freeze.roster, plan_lines, freeze.evidence, frozen,
        dataclasses.replace(options, known_at=freeze.known_at),
    )  # fmt: skip
    targets = _targets(tie)
    top = _resolve_top(targets, freeze.snapshot.lanes, today.snapshot.lanes)
    end = f"{as_of}T23:59:59Z"
    shape = model_shape(today.snapshot, today.roster, as_of, end)
    pa = plan_assumptions(
        plan_lines, today.evidence, shape, as_of, options.fiscal_year_start_month
    )
    c_options = (
        dataclasses.replace(options, carry_ramp=pa.carry_ramp)
        if pa.carry_ramp
        else options
    )
    horizon = max(
        default_horizon_months(as_of, options.fiscal_year_start_month),
        *(_months_after(as_of, m) for v in targets.values() for m in v),
    )
    runs = _Runs(today, as_of, horizon, today.known_at)
    fc_c = runs.forecast(pa.assumptions, c_options)
    notes: list[str] = []
    ev0, note = _freeze_evidence(freeze.evidence, today.evidence)
    if note:
        notes.append(note)
    try:
        pa0 = plan_assumptions(
            plan_lines, ev0, shape, as_of, options.fiscal_year_start_month
        )
        fc_c0 = runs.forecast(
            pa0.assumptions,
            dataclasses.replace(options, carry_ramp=pa0.carry_ramp)
            if pa0.carry_ramp
            else options,
        )
    except (ValueError, KeyError) as error:
        fc_c0 = fc_c
        notes.append(
            f"the freeze-evidence run could not run from today's state ({error}): "
            "today's evidence stands in, so the refresh of unstated inputs is zero"
        )
    fc_d = runs.forecast(today.evidence, options)
    c, d = _by_lane(fc_c, targets), _by_lane(fc_d, targets)
    c0 = _by_lane(fc_c0, targets)
    b = {x.lane: x for x in tie.by_lane}
    status = tuple(
        _status(run, fc, lane, targets)
        for lane in top
        for run, fc in (("B", tie.forecast), ("C0", fc_c0), ("C", fc_c), ("D", fc_d))
    )
    why = {lane: _not_comparable([s for s in status if s.lane == lane]) for lane in top}
    rows = tuple(
        LaneBridge(
            lane, b[lane].target_cents, b[lane].implied_cents,
            sum(c[lane].values()), sum(d[lane].values()), sum(c0[lane].values()),
            not why[lane], why[lane],
            _fills_differ([s for s in status if s.lane == lane]),
            tuple((s.run, s.filled_cents) for s in status if s.lane == lane),
        )
        for lane in top
    )  # fmt: skip
    swaps = _Swaps(
        plan_lines, today, runs, shape, options, as_of, fc_c, pa, fc_d, targets, top
    )
    items = swaps.items(shape)
    manifests = (
        ("B", tie.manifest),
        ("C0", fc_c0.manifest),
        ("C", fc_c.manifest),
        ("D", fc_d.manifest),
        *swaps.manifests,
    )
    unattributed, add_back_unattributed = (
        tuple(
            (
                x.lane,
                x.assumptions_not_holding
                - sum(dict(getattr(i, measure).by_lane).get(x.lane, 0) for i in items),
            )
            for x in rows
        )
        for measure in ("removal_dollars", "add_back_dollars")
    )
    return GapBridge(
        plan_lines.plan_version, str(frozen), str(as_of), tie.fiscal_year, rows, manifests,
        pa.unused, tie.unused,
        _phasing(tie.forecast, fc_c, targets, top, {lane: sum(c[lane].values()) for lane in top}),
        items, unattributed, add_back_unattributed, _unstated_differences(pa, today.evidence),
        status, tuple(notes),
    )  # fmt: skip
