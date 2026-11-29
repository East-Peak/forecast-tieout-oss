"""A plan's stated inputs as an assumption set at the model's grain.

The plan is a table of stated lines (`contract/plan.py`). Its `input` lines are read here; `target` and
`check` lines never are (they are compared in `tieout.py`). Lines recorded after the as-of day are not
read. The result is the set the forward model runs on to say what the plan's own inputs imply.

The inheritance rule (declared, applied to every mapped line)
-------------------------------------------------------------
A plan line sits on a lane of coarser dimensions than the model's lanes (a model lane is a segment by
source; a plan lane may be a segment by source group, a segment, a source, or all). A line applies to
every model lane beneath its plan lane, and where several lines cover one model lane the most specific
(most dimensions) applies.

* Rates, sizes and durations (win rate, cycle days, deal size, MQL-to-opportunity, carrying capacity,
  ramp days, hire slip) apply unchanged to each lane beneath.
* Volumes and dollars stated for a segment (sourced opportunities per ramped person-month, planned heads)
  are split across the lanes beneath in proportion to the evidence set's own split at the freeze date
  (the lanes' `share` of the segment's sourced opportunities), so the lanes sum back to the stated
  total. Planned heads are counted per role and segment, which is a team: nothing is split.

How a stated value enters the model's payloads
* win rate: the share of resolved deals that win. The evidence's win and loss incidence curves are each
  scaled so the resolved mass is unchanged and the win share at the end of support is the stated rate.
* cycle days: the median day of a win. The same curves are stretched in time so that median is the
  stated day.
* deal size: the expected dollars of a win; the evidence's ordinary and large means are scaled alike.
* MQL-to-opportunity: opportunities per MQL, raised to offers per MQL by the evidence's offers per
  admission (the engine's own convention for a rate measured on created opportunities).
* ramp days: a person counts as ramped, fully, from the tenure month whose midpoint is past the stated
  days, and not before (the plan's own arithmetic counts ramped heads by a step); the same curve counts
  ramped heads for capacity (`carry_ramp`).
* planned heads: each month's increase over the month before (the first over the heads employed at the
  freeze date) becomes a requisition planned to start on that month's first day; the plan's heads
  replace the evidence's requisitions of the same role and segment.
* hire slip: a point mass at the stated days after the planned start.

Nothing is guessed. Everything the plan does not state and the model needs is carried from the evidence
set unchanged and listed in `not_stated`; every input series is used (`used`) or listed with its reason
(`unused`). The returned set is labeled `plan`: it is the plan as run, the stated inputs completed by the
evidence, and each assumption's provenance says which it is.
"""

import calendar
import dataclasses
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from ..contract.keys import parse_lane_key
from ..contract.plan import PlanLines
from .assumptions import (
    AeSelfSourcing,
    Assumption,
    AssumptionSet,
    BdrOutput,
    CarryingCeiling,
    CumulativeIncidence,
    DealSize,
    Heads,
    OffersPerMql,
    Provenance,
    Ramp,
    RequisitionStart,
    StartDelay,
    WinCell,
    WinProbability,
)
from .roster import RampCurve

MONTH_DAYS = 30.4375

# the catalog's source.group level over the model's sources
SOURCE_GROUP = {
    "Paid": "Marketing",
    "Events": "Marketing",
    "Inbound": "Marketing",
    "ABM": "Marketing",
    "BDR Outbound": "Sales",
    "AE Self-Sourced": "Sales",
    "Partner": "Partner",
}

# plan metric id -> (assumption kind, how the line inherits down)
MAPPING = {
    "win_rate": ("win_probability", "rate"),
    "sales_cycle_median": ("win_probability", "rate"),
    "average_deal": ("deal_size", "rate"),
    "mql_to_opportunity": ("offers_per_mql", "rate"),
    "provisional_bdr_opps_per_ramped_month": ("bdr_output", "volume"),
    "provisional_ae_self_sourced_per_ramped_month": ("ae_self_sourcing", "volume"),
    "provisional_carrying_capacity_per_ae": ("carrying_ceiling", "rate"),
    "provisional_ramp_days": ("ramp", "rate"),
    "provisional_hire_slip_days": ("heads", "rate"),
    "provisional_planned_heads": ("heads", "volume"),
}
# the parts of a compound assumption a metric states (a metric not here is the whole assumption)
COMPONENT = {"win_rate": "win rate", "sales_cycle_median": "sales cycle median"}
COMPOUND = {"win_probability": ("win_rate", "sales_cycle_median")}
# stated inputs the forward model has no place for, and why
NOT_MODELED = {
    "provisional_spend": "spend: the model has no spend response (it is not estimated), so MQLs follow the trailing level",
    "provisional_cost_per_mql": "cost per MQL: the model has no spend response, so spend and cost per MQL drive nothing",
    "provisional_source_mix": "source mix: the forward model derives the mix from each lane's own demand; a stated mix is not an input",
    "mql_to_opportunity_lag": "MQL-to-opportunity lag: no forward-model input reads a delay between an MQL and its offer",
}
LANE_DIMS = {"segment", "source.group", "source"}
# the dimensions a plan lane may name, per metric (every named dimension must be one of these)
GRAIN = {
    "win_rate": LANE_DIMS,
    "sales_cycle_median": LANE_DIMS,
    "average_deal": LANE_DIMS,
    "mql_to_opportunity": LANE_DIMS,
    "provisional_bdr_opps_per_ramped_month": {"segment"},
    "provisional_ae_self_sourced_per_ramped_month": {"segment"},
    "provisional_carrying_capacity_per_ae": {"segment"},
    "provisional_ramp_days": {"role"},
    "provisional_hire_slip_days": {"role"},
    "provisional_planned_heads": {"role", "segment"},
}
SNAPSHOT_INPUTS = (
    (
        "mql_level",
        "MQLs follow the trailing seasonal level: the plan's MQLs are checks and its spend has no response model",
    ),
    (
        "screening",
        "the share of offers rejected as not a fit is the measured recent share",
    ),
    (
        "open_pipeline",
        "the open deals, their stages, amounts and the demand queue are the evidence at the freeze date",
    ),
)


@dataclass(frozen=True)
class ModelShape:
    """What the model's grain looks like, read from the snapshot and the roster."""

    lanes: tuple[str, ...]
    lane_team: tuple[str, ...]
    offer_ratio: dict  # lane -> offers per admission, or None
    employed: dict  # (role, segment or None) -> heads employed at the freeze date
    teams: dict  # (role, segment or None) -> the team they sit in
    bdr_by_segment: dict = field(default_factory=dict)  # segment -> BDRs employed there

    def segments_of_team(self) -> dict[str, set[str]]:
        out = defaultdict(set)
        for lane, team in zip(self.lanes, self.lane_team, strict=True):
            seg = parse_lane_key(lane).get("segment")
            if seg:
                out[team].add(seg)
        return out


def model_shape(snapshot, roster, as_of, known_at) -> ModelShape:
    """The shape of the model at the freeze date: lanes, offer ratios, employed heads, teams."""
    from .inputs import _ended, _offer_ratio  # the engine's own offers-per-admission
    from .roster import assignments_at

    ratios = _offer_ratio(snapshot, _ended(snapshot, as_of), 12)
    employed, teams, bdr_by_segment = defaultdict(int), {}, defaultdict(int)
    for a in assignments_at(roster, as_of, known_at):
        if a.end is None and a.role in ("AE", "BDR"):
            key = (a.role, a.segment if a.role == "AE" else None)
            employed[key] += 1
            teams.setdefault(key, a.team)
            if a.role == "BDR" and a.segment:
                bdr_by_segment[a.segment] += 1
    return ModelShape(
        tuple(snapshot.lanes),
        tuple(snapshot.lane_team),
        {lane: ratios[i][0] for i, lane in enumerate(snapshot.lanes)},
        dict(employed),
        teams,
        dict(bdr_by_segment),
    )


@dataclass(frozen=True)
class Derivation:
    kind: str
    lane: str  # the model's lane (or team, role, "*")
    metric: str
    plan_lane: str
    rule: str  # rate | volume
    how: str


@dataclass(frozen=True)
class NotStated:
    """What the plan does not state and the evidence supplies. With no `component`, the whole assumption
    of each lane; with one, only that part of an assumption the plan does state in part (the win rate of
    a win probability whose cycle it states), or a stated line that did not reach the lane."""

    kind: str
    lanes: tuple[str, ...]
    reason: str
    component: str = ""

    @property
    def label(self) -> str:
        return f"{self.kind}: {self.component}" if self.component else self.kind


@dataclass(frozen=True)
class Unused:
    metric: str
    lane: str
    lines: int
    reason: str


@dataclass(frozen=True)
class PlanAssumptions:
    plan_version: str
    as_of: str
    assumptions: AssumptionSet
    derivations: tuple[Derivation, ...]
    not_stated: tuple[
        NotStated, ...
    ]  # every kind's lanes the plan does not state, evidence used
    snapshot_inputs: tuple[
        tuple[str, str], ...
    ]  # inputs read from the evidence outside the set
    used: tuple[
        tuple[str, str], ...
    ]  # input series (metric, plan lane) that drove an assumption
    unused: tuple[Unused, ...]
    carry_ramp: RampCurve | None = None
    unmapped_metrics: tuple[str, ...] = field(default=())


@dataclass
class _Series:
    metric: str
    lane: str
    dims: dict
    lines: list  # PlanLine, by period

    @property
    def values(self):
        return [x.value for x in self.lines]

    @property
    def constant(self) -> bool:
        v = self.values
        return max(v) - min(v) <= 1e-9 * max(1.0, abs(v[0]))

    @property
    def value(self) -> float:
        return self.lines[0].value


def _month_end(first: str) -> str:
    d = date.fromisoformat(first)
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1]).isoformat()


def _plan_year(as_of: date, start_month: int) -> tuple[str, ...]:
    """The months (YYYY-MM-01) of the fiscal year the month after `as_of` falls in: the run's year."""
    y, m0 = divmod(as_of.year * 12 + as_of.month, 12)  # the month after as_of's month
    m = m0 + 1
    fy = y if m >= start_month else y - 1
    first = fy * 12 + start_month - 1
    return tuple(
        f"{(first + k) // 12}-{(first + k) % 12 + 1:02d}-01" for k in range(12)
    )


class _Split:
    """Whole hires over segments in proportion to the BDRs employed in each at the freeze date. Each
    hire goes to the segment whose entitlement most exceeds the hires it has been given (largest
    remainder, ties by name), so every step gives exactly its count and the running totals stay within
    one hire of the proportional split."""

    def __init__(self, employed: dict):
        total = sum(employed.values())
        self.weights = {k: v / total for k, v in sorted(employed.items()) if v}
        self.employed = employed
        self.owed = dict.fromkeys(self.weights, 0.0)
        self.given = dict.fromkeys(self.weights, 0)

    def allocate(self, count: int) -> list[str]:
        for k, w in self.weights.items():
            self.owed[k] += max(count, 0) * w
        out = []
        for _ in range(max(count, 0)):
            k = max(self.weights, key=lambda k: round(self.owed[k] - self.given[k], 9))
            self.given[k] += 1
            out.append(k)
        return out

    def note(self, s: _Series) -> str:
        have = ", ".join(f"{k} {v}" for k, v in sorted(self.employed.items()) if v)
        got = ", ".join(f"{k} {v}" for k, v in self.given.items() if v)
        return (
            f"{s.metric} on {s.lane or '*'} states BDR heads above the segment level: its {sum(self.given.values())} "
            f"hires are allocated across segments in proportion to the BDRs employed at the freeze date ({have}): {got or 'none'}"
        )


def _beneath(plan_dims: dict, model_dims: dict) -> bool:
    return all(model_dims.get(k) == v for k, v in plan_dims.items())


def _model_dims(lane: str) -> dict:
    dims = parse_lane_key(lane) if "=" in lane or lane == "*" else {}
    if dims.get("source") in SOURCE_GROUP:
        dims["source.group"] = SOURCE_GROUP[dims["source"]]
    return dims


def _rescale(inc: CumulativeIncidence, k_win: float, k_loss: float, tau: float):
    n = inc.support_end + 1
    new_n = max(2, round(inc.support_end * tau) + 1)
    src = np.minimum(np.arange(new_n) / tau, inc.support_end)
    days = np.arange(n)
    win = k_win * np.interp(src, days, inc.win)
    loss = k_loss * np.interp(src, days, inc.loss)
    top = float((win + loss).max())
    if top > 1.0:
        win, loss = win / top, loss / top
    surv = np.maximum(0.0, 1.0 - win - loss)
    return CumulativeIncidence(
        tuple(win), tuple(loss), tuple(surv), new_n - 1, inc.horizon_days
    )


def _rescale_cell(cell: WinCell, k_win, k_loss, tau) -> WinCell:
    if cell.incidence is None:
        return cell
    inc = _rescale(cell.incidence, k_win, k_loss, tau)
    horizon = cell.horizon_days
    return dataclasses.replace(
        cell,
        incidence=inc,
        ancestors=tuple(_rescale(a, k_win, k_loss, tau) for a in cell.ancestors),
        p_win=None if cell.p_win is None else inc.win[-1],
        p_loss=None if cell.p_loss is None else inc.loss[-1],
        survival_at_support=None
        if cell.survival_at_support is None
        else inc.survival[-1],
        p_win_horizon=None
        if cell.p_win_horizon is None or horizon > inc.support_end
        else inc.win[horizon],
        support_end=inc.support_end,
    )


def _median_day(inc: CumulativeIncidence) -> int:
    win = np.array(inc.win)
    return int(np.argmax(win >= 0.5 * win[-1] - 1e-12))


class _Builder:
    def __init__(
        self,
        plan: PlanLines,
        evidence: AssumptionSet,
        shape: ModelShape,
        as_of: date,
        fiscal_year_start_month: int = 2,
    ):
        self.plan, self.ev, self.shape, self.as_of = plan, evidence, shape, as_of
        self.year = _plan_year(as_of, fiscal_year_start_month)
        self.known = f"{as_of}T23:59:59Z"
        self.out: dict[tuple[str, str], Assumption] = {}
        self.derivations: list[Derivation] = []
        self.used: set[tuple[str, str]] = set()
        self.why: dict[tuple[str, str], str] = {}
        self.skipped: list[
            tuple[_Series, str, str, str]
        ] = []  # (line, kind, lane, why)
        self.kept: dict[
            tuple[str, str], list[str]
        ] = {}  # (kind, lane) -> components from evidence
        self.carry_ramp: RampCurve | None = None
        self.series: dict[str, list[_Series]] = defaultdict(list)
        self.unmapped: list[_Series] = []
        self.evidence_lanes = {
            k: [a.lane for a in evidence.assumptions if a.kind == k]
            for k in evidence.kinds()
        }

    # -- reading the plan -------------------------------------------------------
    def read(self):
        end = f"{self.as_of}T23:59:59Z"
        grouped = defaultdict(list)
        for x in self.plan.by_role("input"):
            if x.recorded_at <= end:
                grouped[x.metric, x.lane].append(x)
        for (metric, lane), lines in sorted(grouped.items()):
            lines.sort(key=lambda x: x.period)
            s = _Series(metric, lane, {}, lines)
            try:
                s.dims = parse_lane_key(lane)
            except ValueError:
                self.unmapped.append(s)
                self.why[metric, lane] = f"the lane {lane!r} is not a lane key"
                continue
            if metric in NOT_MODELED:
                self.why[metric, lane] = NOT_MODELED[metric]
                self.unmapped.append(s)
            elif metric not in MAPPING:
                self.why[metric, lane] = (
                    f"{metric} is not a mapped metric (not in the mapping table)"
                )
                self.unmapped.append(s)
            elif not set(s.dims) <= GRAIN[metric]:
                self.why[metric, lane] = (
                    f"its grain ({', '.join(sorted(s.dims))}) is not one the model can map for {metric}"
                )
                self.unmapped.append(s)
            elif metric != "provisional_planned_heads" and (why := self._not_a_year(s)):
                self.why[metric, lane] = why
                self.unmapped.append(s)
            else:
                self.series[metric].append(s)

    def _not_a_year(self, s: _Series) -> str | None:
        """Why a rate series cannot be one value over the plan year, or None (and keep its in-year lines).
        The model holds one value per lane and does not read valid dates, so a series is used only if it
        states every month of the year with one value."""
        s.lines = [x for x in s.lines if x.period in self.year]
        missing = [m for m in self.year if m not in {x.period for x in s.lines}]
        if missing:
            return (
                f"its periods cover {12 - len(missing)} of the 12 months of the plan year "
                f"({self.year[0][:7]} to {self.year[-1][:7]}); the model holds one value per lane over the year"
            )
        if not s.constant:
            return "its value varies by month and the model holds one value per lane over the plan year"
        return None

    def _reduction(self, s: _Series, employed: int) -> str | None:
        """Why a planned-heads series cannot be applied: it falls below the heads employed at the freeze
        date or below an earlier month. The engine adds people only; it never removes anyone."""
        before = employed
        for x in s.lines:
            if round(x.value) < before:
                return (
                    f"planned reductions are not modeled (heads fall from {before} to {round(x.value)} "
                    f"in {x.period[:7]}); the evidence's requisitions stand"
                )
            before = round(x.value)
        return None

    def best(self, metric: str, model_dims: dict) -> _Series | None:
        found = [s for s in self.series.get(metric, ()) if _beneath(s.dims, model_dims)]
        return max(found, key=lambda s: len(s.dims), default=None)

    def refuse(self, s: _Series, reason: str, kind: str = "", lane: str = ""):
        self.why.setdefault((s.metric, s.lane), reason)
        if lane:
            self.skipped.append((s, kind, lane, reason))

    def lanes_of(self, kind: str):
        return self.evidence_lanes.get(kind, [])

    # -- making assumptions ----------------------------------------------------
    def put(self, kind, lane, payload, parts: list[tuple[_Series, str]], how: str):
        lines = [x for s, _ in parts for x in s.lines]
        first, last = min(x.period for x in lines), max(x.period for x in lines)
        text = "; ".join(
            f"{s.metric} on {s.lane or '*'} ({s.lines[0].period[:7]} to {s.lines[-1].period[:7]}"
            + (f", {s.value:g} {s.lines[0].unit})" if s.constant else ")")
            for s, _ in parts
        )
        prov = Provenance(
            len(lines), len(lines), None, None, str(self.as_of), self.known, "complete",
            method=f"plan {self.plan.plan_version} input lines",
            note=f"from plan {self.plan.plan_version}: {text}; {how}",
        )  # fmt: skip
        self.out[kind, lane] = Assumption(
            kind, lane, payload, first, _month_end(last), "plan", parts[0][0].lines[0].author,
            max(x.recorded_at for x in lines), prov,
        )  # fmt: skip
        for s, rule in parts:
            self.used.add((s.metric, s.lane))
            self.derivations.append(Derivation(kind, lane, s.metric, s.lane, rule, how))

    # -- per kind ---------------------------------------------------------------
    def win_probability(self):
        for lane in self.lanes_of("win_probability"):
            dims = _model_dims(lane)
            rate, cycle = (
                self.best("win_rate", dims),
                self.best("sales_cycle_median", dims),
            )
            if not (rate or cycle):
                continue
            payload = self.ev.get("win_probability", lane).payload
            rate0, cycle0 = (
                rate,
                cycle,
            )  # what the plan states here, before any cannot be applied
            stated = [s for s in (rate, cycle) if s]
            if not (
                isinstance(payload, WinProbability)
                and payload.creation
                and payload.creation.incidence
            ):
                for s in stated:
                    self.refuse(
                        s,
                        f"the evidence has no creation curve for {lane}",
                        "win_probability",
                        lane,
                    )
                continue
            inc = payload.creation.incidence
            win_end, loss_end = inc.win[-1], inc.loss[-1]
            resolved = win_end + loss_end
            k_win = k_loss = tau = 1.0
            if rate:
                if resolved <= 0 or win_end <= 0 or loss_end <= 0:
                    self.refuse(
                        rate,
                        f"the evidence curve of {lane} has no wins or no losses to rescale",
                        "win_probability",
                        lane,
                    )
                    rate = None
                else:
                    stated_rate = min(max(rate.value, 1e-6), 1 - 1e-6)
                    k_win, k_loss = (
                        stated_rate * resolved / win_end,
                        (1 - stated_rate) * resolved / loss_end,
                    )
            if cycle:
                median = _median_day(inc)
                if median < 1 or cycle.value <= 0:
                    self.refuse(
                        cycle,
                        f"the evidence median day of a win in {lane} is {median}: no time scale",
                        "win_probability",
                        lane,
                    )
                    cycle = None
                else:
                    tau = cycle.value / median
            if not (rate or cycle):
                continue
            self.kept[("win_probability", lane)] = [
                COMPONENT[m]
                for m, s in (("win_rate", rate0), ("sales_cycle_median", cycle0))
                if not s
            ]
            new = WinProbability(
                tuple(_rescale_cell(c, k_win, k_loss, tau) for c in payload.cells),
                _rescale_cell(payload.creation, k_win, k_loss, tau),
            )
            how = (
                "inherited unchanged to "
                + lane
                + "; curves rescaled, resolved mass and timing shape kept from the evidence"
            )
            self.put(
                "win_probability",
                lane,
                new,
                [(s, "rate") for s in (rate, cycle) if s],
                how,
            )

    def deal_size(self):
        for lane in self.lanes_of("deal_size"):
            s = self.best("average_deal", _model_dims(lane))
            if not s:
                continue
            plan_dollars = s.value / 100.0
            d = self.ev.get("deal_size", lane).payload
            if isinstance(d, DealSize) and d.expected_dollars > 0:
                f = plan_dollars / d.expected_dollars
                new = dataclasses.replace(
                    d, expected_dollars=plan_dollars, ordinary_mean_dollars=d.ordinary_mean_dollars * f,
                    ordinary_sd_dollars=d.ordinary_sd_dollars * f, ordinary_se_dollars=d.ordinary_se_dollars * f,
                    large_mean_dollars=None if d.large_mean_dollars is None else d.large_mean_dollars * f,
                )  # fmt: skip
                how = f"inherited unchanged to {lane}; the evidence's ordinary and large means scaled alike, booked-to-recorded ratio kept from the evidence"
            else:
                from .assumptions import LargeDeals

                new = DealSize(
                    plan_dollars,
                    plan_dollars,
                    0.0,
                    0.0,
                    0.0,
                    None,
                    LargeDeals(None, 0, 0.0),
                    0,
                )
                how = f"inherited unchanged to {lane}; the evidence has no deal size here, so the stated size is the only figure (no spread)"
            self.put("deal_size", lane, new, [(s, "rate")], how)

    def offers_per_mql(self):
        for lane in self.lanes_of("offers_per_mql"):
            s = self.best("mql_to_opportunity", _model_dims(lane))
            if not s:
                continue
            ratio = self.shape.offer_ratio.get(lane)
            if ratio is None:
                self.refuse(
                    s,
                    f"no offers per admission in the evidence for {lane} to raise opportunities to offers",
                    "offers_per_mql",
                    lane,
                )
                continue
            self.put(
                "offers_per_mql", lane, OffersPerMql(s.value * ratio), [(s, "rate")],
                f"inherited unchanged to {lane}; opportunities per MQL times the evidence's {ratio:.3f} offers per admission",
            )  # fmt: skip

    def sourcing(self, metric: str, kind: str, payload_type):
        for s in self.series.get(metric, ()):
            lanes = [x for x in self.lanes_of(kind) if _beneath(s.dims, _model_dims(x))]
            if not lanes:
                self.refuse(s, f"no {kind} lane in segment {s.dims.get('segment')}")
                continue
            weights = {}
            for lane in lanes:
                p = self.ev.get(kind, lane).payload
                if isinstance(p, payload_type):
                    weights[lane] = p.share
            if not weights:
                if len(lanes) > 1:
                    self.refuse(
                        s,
                        "the evidence has no split of the segment's sourced opportunities over its lanes",
                    )
                    continue
                weights = {lanes[0]: 1.0}
            total = sum(weights.values())
            for lane, w in weights.items():
                p = self.ev.get(kind, lane).payload
                share = w / total
                rate = s.value * share
                if isinstance(p, payload_type) and p.aggregate_rate > 0:
                    f = s.value / p.aggregate_rate
                    low, high = (
                        p.low95 * f * share / max(p.share, 1e-12),
                        p.high95 * f * share / max(p.share, 1e-12),
                    )
                else:
                    low = high = rate
                new = payload_type(
                    rate, low, high, s.value, share, s.dims.get("segment")
                )
                self.put(
                    kind, lane, new, [(s, "volume")],
                    f"segment total {s.value:g} split to {lane} in proportion {share:.4f} (the evidence's split)",
                )  # fmt: skip

    def carrying_ceiling(self):
        by_team = self.shape.segments_of_team()
        for s in self.series.get("provisional_carrying_capacity_per_ae", ()):
            teams = [
                t
                for t in self.lanes_of("carrying_ceiling")
                if by_team.get(t) == {s.dims.get("segment")}
            ]
            if not teams:
                self.refuse(s, f"no team works only segment {s.dims.get('segment')}")
            for team in teams:
                new = CarryingCeiling(s.value, "estimated", "stated by the plan")
                self.put(
                    "carrying_ceiling",
                    team,
                    new,
                    [(s, "rate")],
                    f"inherited unchanged to team {team}",
                )

    def ramp(self):
        for s in self.series.get("provisional_ramp_days", ()):
            role = s.dims.get("role")
            if role not in ("AE", "BDR"):
                self.refuse(s, f"no ramp for role {role}")
                continue
            w = tuple(
                1.0 if (m - 0.5) * MONTH_DAYS >= s.value else 0.0 for m in range(1, 13)
            )
            new = Ramp(
                role,
                tuple((m, m) for m in range(1, 13)),
                w,
                tuple((x, x) for x in w),
                w,
                (0.0,) * 12,
                0.0,
                "entered",
                f"stated by the plan: ramped after {s.value:g} days",
            )
            self.put(
                "ramp",
                f"role={role}",
                new,
                [(s, "rate")],
                "ramped weight 1 from the first tenure month whose midpoint is past the stated days, 0 before",
            )
            if role == "AE":
                self.carry_ramp = RampCurve(w)

    def heads(self):
        slips = {
            s.dims["role"]: s for s in self.series.get("provisional_hire_slip_days", ())
        }
        planned = self.series.get("provisional_planned_heads", ())
        old = (
            self.ev.get("heads", "*").payload
            if ("heads", "*") in {a.key for a in self.ev.assumptions}
            else None
        )
        old_reqs = old.requisitions if isinstance(old, Heads) else ()
        if not (slips or planned):
            return

        def point(role):
            s = slips[role]
            days = round(s.value)
            return StartDelay((days,), (0.0,), 0, 0, "plan", days)

        def evidence_delay(role):
            same = [r.delay for r in old_reqs if r.role == role]
            return (same or [r.delay for r in old_reqs] or [None])[0]

        parts, reqs, applied, notes = [], [], set(), []
        accepted = []
        for s in planned:
            role, seg = s.dims["role"], s.dims.get("segment")
            employed_key = (role, seg if role == "AE" else None)
            if (
                role == "BDR"
                and not seg
                and not any(self.shape.bdr_by_segment.values())
            ):
                self.refuse(
                    s,
                    "no BDR is employed in any segment at the freeze date to allocate the planned hires across",
                )
                continue
            team = self.shape.teams.get(employed_key)
            delay = point(role) if role in slips else evidence_delay(role)
            if role not in ("AE", "BDR") or team is None or delay is None:
                self.refuse(
                    s,
                    f"no team for {role} {seg or ''}".strip()
                    if team is None
                    else f"no start delay for {role}: neither the plan nor the evidence has one",
                )
                continue
            on_hand = self.shape.employed.get(employed_key, 0)
            if role == "BDR" and seg:
                on_hand = self.shape.bdr_by_segment.get(seg, 0)
            if why := self._reduction(s, on_hand):
                self.refuse(s, why)
                continue
            accepted.append((s, role, seg, team, delay))
        stated = {(role, seg) for _, role, seg, _, _ in accepted}
        team_segment = self.shape.segments_of_team()
        for r in old_reqs:
            seg = next(iter(team_segment.get(r.team, ())), None)
            if (r.role, seg if r.role == "AE" else None) in stated:
                continue  # the plan's heads stand for this role and segment
            if r.role in slips:
                r = dataclasses.replace(r, delay=point(r.role))
                applied.add(r.role)
            reqs.append(r)
        for s, role, seg, team, delay in accepted:
            before = self.shape.employed.get((role, seg if role == "AE" else None), 0)
            if role == "BDR" and seg:
                before = self.shape.bdr_by_segment.get(seg, 0)
            split = (
                _Split(self.shape.bdr_by_segment) if role == "BDR" and not seg else None
            )
            for x in s.lines:
                step = round(x.value) - before
                before = round(x.value)
                places = split.allocate(step) if split else [seg] * step
                for i, place in enumerate(places):
                    elapsed = max(0, (self.as_of - date.fromisoformat(x.period)).days)
                    reqs.append(
                        RequisitionStart(
                            f"PLAN-{role}-{seg or 'all'}-{x.period[:7]}-{i + 1}",
                            team,
                            role,
                            x.period,
                            elapsed,
                            delay,
                            place if role == "BDR" else None,
                        )
                    )
            if split:
                notes.append(split.note(s))
            parts.append((s, "volume"))
            if role in slips:
                applied.add(role)
        for role, s in slips.items():
            if role in applied:
                parts.append((s, "rate"))
            else:
                self.refuse(s, f"no requisition of role {role} to apply it to")
        if parts:
            self.kept["heads", "*"] = [
                *(f"hire slip ({r})" for r in ("AE", "BDR") if r not in slips and any(q.role == r for q in reqs)),
                *(
                    f"planned heads ({role} {seg})" if seg else f"planned heads ({role})"
                    for role, seg in sorted(self.shape.employed, key=lambda k: (k[0], k[1] or ""))
                    if role in ("AE", "BDR") and (role, seg) not in stated
                ),
            ]  # fmt: skip
            self.put(
                "heads",
                "*",
                Heads(tuple(reqs)),
                parts,
                "planned heads become requisitions; stated slip applied as a point mass after the planned start"
                + "".join(f"; {n}" for n in notes),
            )

    # -- the result -------------------------------------------------------------
    def components(self) -> list[NotStated]:
        """The parts of a derived assumption the evidence supplies, and the lanes a used line did not reach."""
        out = []
        by_part = defaultdict(list)
        for (kind, lane), names in self.kept.items():
            if (kind, lane) in self.out:
                for name in names:
                    by_part[kind, name].append(lane)
        for (kind, name), lanes in sorted(by_part.items()):
            out.append(
                NotStated(
                    kind,
                    tuple(lanes),
                    f"{name} not stated by the plan, evidence used",
                    name,
                )
            )
        missed = defaultdict(list)
        for s, kind, lane, why in self.skipped:
            if (kind, lane) in self.out or (s.metric, s.lane) in self.used:
                missed[kind, COMPONENT.get(s.metric, s.metric), s.lane, why].append(
                    lane
                )
        for (kind, name, plan_lane, why), lanes in sorted(missed.items()):
            out.append(
                NotStated(
                    kind,
                    tuple(lanes),
                    f"the plan's line on {plan_lane or '*'} did not reach these lanes: {why}",
                    name,
                )
            )
        return out

    def run(self) -> PlanAssumptions:
        self.read()
        self.win_probability()
        self.deal_size()
        self.offers_per_mql()
        self.sourcing("provisional_bdr_opps_per_ramped_month", "bdr_output", BdrOutput)
        self.sourcing(
            "provisional_ae_self_sourced_per_ramped_month",
            "ae_self_sourcing",
            AeSelfSourcing,
        )
        self.carrying_ceiling()
        self.ramp()
        self.heads()
        kept, listed = [], []
        for kind in self.ev.kinds():
            lanes = []
            for a in self.ev.assumptions:
                if a.kind != kind or a.key in self.out:
                    continue
                lanes.append(a.lane)
                kept.append(dataclasses.replace(a, basis="plan"))
            if lanes:
                listed.append(
                    NotStated(
                        kind, tuple(lanes), "not stated by the plan, evidence used"
                    )
                )
        listed.extend(self.components())
        unused = []
        every = [s for ss in self.series.values() for s in ss] + self.unmapped
        for s in every:
            key = (s.metric, s.lane)
            if key in self.used:
                continue
            unused.append(
                Unused(
                    s.metric,
                    s.lane,
                    len(s.lines),
                    self.why.get(key, "no model lane beneath it takes this metric"),
                )
            )
        unused.sort(key=lambda u: (u.metric, u.lane))
        stated = sorted(self.out.values(), key=lambda a: a.key)
        order = {a.key: i for i, a in enumerate(self.ev.assumptions)}
        merged = sorted([*kept, *stated], key=lambda a: order.get(a.key, len(order)))
        return PlanAssumptions(
            self.plan.plan_version, str(self.as_of), AssumptionSet("plan", tuple(merged)),
            tuple(self.derivations), tuple(listed), SNAPSHOT_INPUTS, tuple(sorted(self.used)),
            tuple(unused), self.carry_ramp,
            tuple(sorted({s.metric for s in self.unmapped})),
        )  # fmt: skip


def plan_assumptions(
    plan: PlanLines,
    evidence: AssumptionSet,
    shape: ModelShape,
    as_of: date | None = None,
    fiscal_year_start_month: int = 2,
) -> PlanAssumptions:
    """The plan's input lines (recorded by the end of `as_of`, default the plan's freeze date) as the
    assumption set the forward model runs on, with what was derived, carried and left unused."""
    as_of = as_of or plan.frozen_on
    return _Builder(plan, evidence, shape, as_of, fiscal_year_start_month).run()
