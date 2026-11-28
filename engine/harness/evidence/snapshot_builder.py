"""`build_snapshot`: the planning model's typed monthly input, built from the evidence alone.

Every lane-by-month measure is a pass over events grouped by month (never one as-of call per
month). The governed metrics (leads, MQLs, opportunities created, bookings) come from `query()`,
so the catalog's mapping and attribute-time rules decide each lane; the workload stock and the
demand queue come from the opportunity flow and the demand episodes.

Conventions (design rules R1 to R8 and the contract rulings):
- wins, losses, reopenings and deletions are dated by the observed stage transition (a deletion
  by the first extract lacking the record); bookings by the effective CloseDate, as known by K;
- an admitted demand episode is counted in its opportunity's lane, otherwise the lead's;
- a lead that says Admitted whose opportunity no extract shows is a ghost: admitted, and
  deleted in the same month (it never held a slot);
- lane-level spend and anything that depends on a latent ramp or ceiling is masked, with a reason.
"""

from collections.abc import Mapping
from datetime import date, datetime
from itertools import chain

import numpy as np

from ..catalog import Catalog
from ..contract.snapshot import (
    Measure,
    OutstandingEpisode,
    RosterObservations,
    Snapshot,
)
from . import roster_builder as roster
from .asof import AsOf
from .lanes import (
    MetricNames,
    grid,
    hashed_once,
    lane_order,
    make_asof,
    month_index,
    month_labels,
    monthly_series,
    record_lanes,
)
from .spells import DELETED, LOST, WON, read_spells
from .store import Store

EXIT_REASONS = (
    "rejected_fit",
    "expired_no_capacity",
)  # the standard reasons, always present
_EXIT = {
    ("rejected", "fit"): "rejected_fit",
    ("expired", "capacity"): "expired_no_capacity",
}
MASK_REASONS = {
    "spend_cents": "lane spend is not recorded: the spend sheet has programs, not lanes, and the contract has no program-level spend",
    "bdr_exposure": "BDR ramp exposure depends on the latent individual ramp",
    "ramped_heads": "ramped heads depend on the latent carrying ramp",
    "ramp_exposure": "ramp exposure depends on the latent carrying ramp",
    "carrying_capacity": "carrying capacity depends on the latent ceiling and carrying ramp",
}
DEMAND_FIELDS = ("Sales_Offered_Date__c", "Disposition__c", "Disposition_Reason__c")
GOVERNED = {  # Snapshot measure -> the MetricNames attribute whose governed metric it is read from
    "leads": "leads",
    "mqls": "mqls",
    "opportunities_created": "opportunities",
    "bookings_cents": "bookings",
}
DEMAND_MEASURES = (
    "arrivals",
    "queue_start",
    "queue_end",
)  # masked when demand is unavailable
LEAD_DEPENDENT = (
    "admissions",
    "opportunities_created",
    "deleted",
)  # ghosts are known only from leads


def _masked(axes, shape, dtype=np.int64) -> Measure:
    return Measure(axes, np.zeros(shape, dtype=dtype), np.ones(shape, dtype=bool))


def _exit_reason(outcome: str, reason_class: str | None) -> str:
    return _EXIT.get(
        (outcome, reason_class), f"{outcome}_{reason_class or 'unclassified'}"
    )


class _Axes:
    """The snapshot's lane and month axes, and the arrays built on them."""

    def __init__(self, lanes: list[str], months: tuple[str, ...]):
        self.lanes, self.months = lanes, months
        self.lane_ix = {lane: i for i, lane in enumerate(lanes)}
        self.month_ix = {m: i for i, m in enumerate(months)}
        self.of_month = month_index(months[0])
        self.shape = (len(lanes), len(months))

    def zeros(self, *extra) -> np.ndarray:
        return np.zeros(self.shape + extra, dtype=np.int64)

    def add(self, array, lane: str, when, amount: int = 1, *extra) -> bool:
        """Add to the lane's cell of the month `when` falls in; False when it is outside the months."""
        m = self.of_month(when)
        if lane not in self.lane_ix or not 0 <= m < self.shape[1]:
            return False
        array[(self.lane_ix[lane], m, *extra)] += amount
        return True


def default_first_month(asof: AsOf) -> str:
    """The month of the earliest new-business opportunity creation known, else T's month."""
    first = asof._rows(
        "SELECT min(created_at) FROM asof_opportunity(?, ?) WHERE type = 'New Business'",
        asof.t,
        asof.k,
    )[0][0]
    return (first.date() if first else asof.t).isoformat()[:7]


def _demand_status(asof: AsOf, episodes) -> tuple[str, str | None]:
    """("exact" | "lower_bound", reason) for demand, or ("unavailable", reason) when it cannot be read.

    Demand reconciles when the lead objects were extracted and the offer and disposition fields have
    history from creation, and no episode ends before it was offered. Otherwise what is observed is a
    lower bound.
    """
    for obj in ("Lead", "LeadHistory"):
        got = asof.availability("salesforce", obj)
        if not got.available:
            return "unavailable", f"{obj}: {got.unavailable}"
    covered = asof.store.coverage.history_fields("Lead")
    if missing := [f for f in DEMAND_FIELDS if f not in covered]:
        return (
            "lower_bound",
            f"no history for {', '.join(missing)}: dispositions cannot be dated",
        )
    if any(
        at is not None and at.date() < offered
        for _, _, offered, _, at, _, _ in episodes
    ):
        return "lower_bound", "an episode has an outcome before its offer"
    return "exact", None


def _creations(asof: AsOf, ax: _Axes, lane_of_opp):
    """New-business deals by creation month (and those created before the first month, by lane)."""
    created, opening = ax.zeros(), dict.fromkeys(ax.lanes, 0)
    for opp, at in asof._rows(
        "SELECT opportunity_id, created_at FROM asof_opportunity(?, ?) WHERE type = 'New Business'",
        asof.t,
        asof.k,
    ):
        if opp in lane_of_opp and not ax.add(created, lane_of_opp[opp], at):
            opening[lane_of_opp[opp]] += 1
    return created, opening


class _Demand:
    """Demand episodes on the lane and month axes: arrivals, admissions, exits, the queue and its ghosts."""

    def __init__(self, asof: AsOf, ax: _Axes, lane_of_lead, lane_of_opp):
        episodes = asof._rows(
            """SELECT e.lead_id, e.offer_seq, e.offered_on, e.outcome, e.outcome_at, e.reason_class,
                      l.converted_opportunity_id
               FROM asof_demand_episode(?, ?) e LEFT JOIN asof_lead(?, ?) l ON l.lead_id = e.lead_id
               ORDER BY e.lead_id, e.offer_seq""",
            asof.t,
            asof.k,
            asof.t,
            asof.k,
        )
        self.bound, self.reason = _demand_status(asof, episodes)
        found = {
            _exit_reason(e[3], e[5])
            for e in episodes
            if e[3] not in ("open", "admitted")
        }
        self.reasons = (*EXIT_REASONS, *sorted(found - set(EXIT_REASONS)))
        self.arrivals, self.admissions = ax.zeros(), ax.zeros()
        self.exits = ax.zeros(len(self.reasons))
        self.ghosts = (
            ax.zeros()
        )  # admitted, and deleted in the same month: never held a slot
        self.outstanding: list[OutstandingEpisode] = []
        self.opening_queue = dict.fromkeys(ax.lanes, 0)
        self.opening_open = dict.fromkeys(ax.lanes, 0)
        created, opening = _creations(asof, ax, lane_of_opp)
        if (
            self.bound == "unavailable"
        ):  # no leads to read: the stock still follows the deals
            self.admissions, self.opening_open = created, opening
            return
        known = {
            r[0]
            for r in asof._rows(
                "SELECT opportunity_id FROM asof_opportunity(?, ?)", asof.t, asof.k
            )
        }
        converted = {r[0] for r in episodes if r[6] is not None}
        converted |= {
            r[0]
            for r in asof._rows(
                "SELECT converted_opportunity_id FROM asof_lead(?, ?) WHERE converted_opportunity_id IS NOT NULL",
                asof.t,
                asof.k,
            )
        }
        last = ax.shape[1] - 1
        # a deal no lead converted into was created straight into the pipeline: arrival and admission at once
        for opp, made in asof._rows(
            "SELECT opportunity_id, created_at FROM asof_opportunity(?, ?) WHERE type = 'New Business'",
            asof.t,
            asof.k,
        ):
            if opp in lane_of_opp and opp not in converted:
                lane = lane_of_opp[opp]
                ax.add(self.arrivals, lane, made)
                if not ax.add(self.admissions, lane, made):
                    self.opening_open[lane] += 1  # created before the first month
        for lead, seq, offered, outcome, at, reason_class, opp in episodes:
            lane = lane_of_lead.get(lead)
            if outcome == "admitted" and opp in lane_of_opp:
                lane = lane_of_opp[opp]
            if lane is None:
                continue
            if not ax.add(self.arrivals, lane, offered):
                self.opening_queue[lane] += 1  # offered before the first month
            if outcome == "open":
                age = last - ax.of_month(offered)
                self.outstanding.append(
                    OutstandingEpisode(lane, lead, seq, offered.isoformat(), age)
                )
            elif outcome == "admitted":
                if not ax.add(self.admissions, lane, at):
                    self.opening_queue[lane] -= 1
                    self.opening_open[lane] += 1
                if (
                    opp is not None
                    and opp not in known
                    and not ax.add(self.ghosts, lane, at)
                ):
                    self.opening_open[lane] -= (
                        1  # admitted and deleted before the first month
                    )
            else:
                column = self.reasons.index(_exit_reason(outcome, reason_class))
                if not ax.add(self.exits, lane, at, 1, column):
                    self.opening_queue[lane] -= 1
        if (
            self.bound == "lower_bound"
        ):  # outcomes are not dated: the stock follows the deals
            self.admissions, self.opening_open, self.ghosts = (
                created,
                opening,
                ax.zeros(),
            )


class _Stock:
    """The open stock's flows from the selling spells: wins, losses, reopenings, deletions."""

    def __init__(self, asof: AsOf, ax: _Axes, lane_of_opp, demand: _Demand):
        self.wins, self.losses, self.reopened = ax.zeros(), ax.zeros(), ax.zeros()
        self.deleted = demand.ghosts.copy()
        self.opening = dict(demand.opening_open)

        def put(array, lane, when, sign):
            if not ax.add(
                array, lane, when
            ):  # before the first month: it moves the opening stock
                self.opening[lane] += sign

        for sp in read_spells(asof):
            if sp.opp not in lane_of_opp:
                continue
            lane = lane_of_opp[sp.opp]
            if sp.no > 1:
                put(self.reopened, lane, sp.start, 1)
            if sp.outcome in (WON, LOST):
                put(self.wins if sp.outcome == WON else self.losses, lane, sp.end, -1)
            elif sp.outcome == DELETED:
                put(self.deleted, lane, sp.end, -1)


def _move_deals(asof: AsOf, series, moved: dict[str, tuple[str, str]]) -> None:
    """Re-lane the governed series (opportunities created, bookings) for the overridden deals."""
    if not moved:
        return
    for opp, created, stage, close, cents in asof._rows(
        "SELECT opportunity_id, created_at, stage, close_date, amount_cents FROM asof_opportunity(?, ?) WHERE list_contains(?, opportunity_id)",
        asof.t,
        asof.k,
        list(moved),
    ):
        old, new = moved[opp]
        legs = [("opportunities_created", created.isoformat()[:7], 1)]
        if stage == "Closed Won" and close is not None:
            legs.append(("bookings_cents", close.isoformat()[:7], cents or 0))
        for name, month, amount in legs:
            values = series[name].values
            values[old, month] = values.get((old, month), 0) - amount
            values[new, month] = values.get((new, month), 0) + amount


def build_snapshot(
    store: Store,
    catalog: Catalog,
    as_of: date,
    known_at: datetime | None = None,
    mode: str | None = None,
    months: tuple[str, ...] | None = None,
    metrics: MetricNames | None = None,
    lane_overrides: Mapping[str, str] | None = None,
) -> Snapshot:
    """The Snapshot at business date `as_of` as known at K (`known_at`, or a named `mode`).

    `months` are consecutive "YYYY-MM" labels ending in T's month; by default they start in the
    month of the earliest new-business opportunity. `lane_overrides` maps a lead or opportunity id
    to the lane key an analyst says it belongs in, replacing the catalog's attribution for it.
    """
    catalog, metrics = hashed_once(catalog), metrics or MetricNames()
    asof = make_asof(store, as_of, known_at, mode)
    last = as_of.isoformat()[:7]
    labels = tuple(months) if months else month_labels(default_first_month(asof), last)
    if labels[-1] != last:
        raise ValueError(f"months must end in T's month {last}, not {labels[-1]}")
    start = date.fromisoformat(labels[0] + "-01")

    opp_lane = record_lanes(store, catalog, asof, metrics.opportunities)
    lead_lane = record_lanes(store, catalog, asof, metrics.leads)
    series = {
        field: monthly_series(store, catalog, asof, getattr(metrics, attr), start)
        for field, attr in GOVERNED.items()
    }
    moved = {
        r: (opp_lane[r], lane)
        for r, lane in (lane_overrides or {}).items()
        if r in opp_lane and opp_lane[r] != lane
    }
    _move_deals(asof, series, moved)
    for lanes_of in (opp_lane, lead_lane):
        lanes_of.update(
            {r: lane for r, lane in (lane_overrides or {}).items() if r in lanes_of}
        )
    candidates = set(chain(opp_lane.values(), lead_lane.values()))
    for s in series.values():
        candidates |= {lane for (lane, _), v in s.values.items() if v}
    ax = _Axes(lane_order(catalog, candidates), labels)
    demand = _Demand(asof, ax, lead_lane, opp_lane)
    stock = _Stock(asof, ax, opp_lane, demand)
    flows = {n: (*grid(s, ax.lane_ix, ax.month_ix), s.bound) for n, s in series.items()}
    # ghosts existed (their lead says so) though no extract shows them: they count as created
    created, missing, bound = flows["opportunities_created"]
    flows["opportunities_created"] = (created + demand.ghosts, missing, bound)
    net_queue = demand.arrivals - demand.admissions - demand.exits.sum(axis=2)
    queue_end = np.cumsum(net_queue, axis=1) + _opening(demand.opening_queue, ax)
    net_open = (
        demand.admissions + stock.reopened - stock.wins - stock.losses - stock.deleted
    )
    open_end = np.cumsum(net_open, axis=1) + _opening(stock.opening, ax)
    flows |= {
        "queue_end": (queue_end, None, demand.bound),
        "queue_start": (queue_end - net_queue, None, demand.bound),
        "arrivals": (demand.arrivals, None, demand.bound),
        "admissions": (demand.admissions, None, "exact"),
        "open_end": (open_end, None, "exact"),
        "open_start": (open_end - net_open, None, "exact"),
        "reopened": (stock.reopened, None, "exact"),
        "wins": (stock.wins, None, "exact"),
        "losses": (stock.losses, None, "exact"),
        "deleted": (stock.deleted, None, "exact"),
    }
    return _assemble(asof, catalog, store, ax, flows, demand)


def _opening(opening: dict[str, int], ax: _Axes) -> np.ndarray:
    return np.array([opening[lane] for lane in ax.lanes])[:, None]


def _lane_teams(asof: AsOf, lanes: list[str]) -> tuple[list[str], tuple[str, ...]]:
    """The AE teams (those with an AE, or an AE requisition) and the team that sells each lane."""
    team_of_segment: dict[str, str] = {}
    for team, segment in asof._rows(
        "SELECT DISTINCT team, segment FROM asof_assignment(?, ?) WHERE role = 'AE' ORDER BY 1, 2",
        asof.t,
        asof.k,
    ):
        team_of_segment.setdefault(segment, team)
    wanted = {
        r[0]
        for r in asof._rows(
            "SELECT DISTINCT team FROM asof_requisition(?, ?) WHERE role = 'AE' AND team IS NOT NULL",
            asof.t,
            asof.k,
        )
    }
    teams = sorted(set(team_of_segment.values()) | wanted)
    if not teams:
        raise ValueError(
            "the evidence names no AE team: lanes have no team to be sold by"
        )
    segments = [
        dict(p.split("=", 1) for p in lane.split(";")).get("segment") for lane in lanes
    ]
    # a lane whose segment has no AE team is unrouted: it falls to the first team
    return teams, tuple(team_of_segment.get(sg, teams[0]) for sg in segments)


def _assemble(asof, catalog, store, ax, flows, demand: _Demand) -> Snapshot:
    L, M = ax.shape

    def measure(name):
        values, missing, bound = flows[name]
        if name in DEMAND_MEASURES and demand.bound == "unavailable":
            return _masked(("lane", "month"), (L, M))
        if name in LEAD_DEPENDENT and demand.bound != "exact":
            bound = "lower_bound"
        return Measure(("lane", "month"), values, missing, bound)

    teams, lane_team = _lane_teams(asof, ax.lanes)
    persons = roster.sourcing_persons(asof)
    heads = roster.heads_by_team(asof, tuple(teams), ax.months)
    exits = (
        _masked(("lane", "month", "reason"), demand.exits.shape)
        if demand.bound == "unavailable"
        else Measure(("lane", "month", "reason"), demand.exits, None, demand.bound)
    )
    return Snapshot(
        lanes=tuple(ax.lanes),
        teams=tuple(teams),
        months=ax.months,
        exit_reasons=demand.reasons,
        lane_team=lane_team,
        persons=persons,
        exits=exits,
        spend_cents=_masked(("lane", "month"), (L, M)),
        sourced_by_person=roster.sourced_by_person(
            store, catalog, asof, persons, ax.months
        ),
        bdr_exposure=_masked(("lane", "month"), (L, M), float),
        heads=Measure(("team", "month"), heads),
        ramped_heads=_masked(("team", "month"), heads.shape),
        ramp_exposure=_masked(("team", "month"), heads.shape, float),
        carrying_capacity=_masked(("team", "month"), heads.shape),
        roster=RosterObservations(roster.roster_rows(asof)),
        outstanding_episodes=tuple(demand.outstanding),
        pending_requisitions=roster.pending_requisitions(asof),
        **{n: measure(n) for n in flows},
    )
