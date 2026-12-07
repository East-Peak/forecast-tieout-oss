"""The deal registry: every deal of the as-of state once, with what a deal drawer and a lane's deal list need.

Per deal, in columns named once at the top of the block:
  the lane at creation (the record names one lane per deal, so it is not a current attribute), and current attributes
    (the record at the as-of date: commercial status, CRM stage, amount, created, the
    CloseDate field as recorded and, for a closed deal, the day the closing counts);
  cohort fields, apart from the current ones, read from the very observations the funnel's lane counts come from
    (`incidence.observe`: first spells created in the window, lane as of creation, outcome lag-censored);
  the recorded history (`OpportunityHistory`: each row's full recorded timestamp, its row id and its image);
  the canonical events (closings, reopenings, deletions, restorations) of the evidence layer's own flow.
Reads only: nothing here writes or generates (not a script to run itself)."""

import itertools
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import numpy as np

from engine.harness.evidence import derive
from engine.harness.planning.clock import add_months
from engine.harness.planning.incidence import CREATION, LOSS, WIN
from engine.harness.scripts import funnel_data, overview_data
from engine.harness.scripts import screen_data as sd

COLUMNS = (
    "id", "lane_at_creation", "status", "stage", "amount_cents", "created", "close_date", "closed_on",
    "cohort_lane", "cohort_outcome", "cohort_end", "images", "events",
)  # fmt: skip
IMAGE_FIELDS = ("recorded_at", "row_id", "stage", "amount_cents", "close_date")
EVENT_FIELDS = ("kind", "business_date", "recorded_at", "delta", "flags")
EVENT_KINDS = ("close_won", "close_lost", "reopen", "delete", "restore")
BASIS = (
    "every new-business deal of the as-of state, once, in id order. Status, stage, amount and close dates are the record at the as-of date; the lane is the lane at creation (the record names one lane per deal, none later). "
    "Cohort fields are separate: a deal is in a lane's counts when it has a cohort lane, and its cohort outcome (won, lost "
    "or unresolved) and end date are the ones those counts were made from, so a lane's list reconciles to its count from "
    "these rows alone. History is the recorded changes, not a business timeline: each row is dated by when it was recorded"
)
DEFINITIONS = {
    "lane_at_creation": "the lane the deal was in when created, an index into `lanes`; the record holds one lane per deal, so this is not a current attribute and equals `cohort_lane` for every deal that has one (a deal created before the window keeps its creation lane while `cohort_lane` is null); null where the record names none",
    "status": "commercial status at the as-of date (open, won, lost or deleted) under the rule that gives the counts, not the CRM stage",
    "stage": "the CRM stage on record at the as-of date (the last recorded image's stage)",
    "close_date": "the CRM CloseDate field as recorded: a planned date while the deal is open, the recorded date once it is closed",
    "closed_on": "for a won or lost deal, the effective day the closing counts (the day of its last counted closing event, one that changes the open stock: delta not 0); null otherwise",
    "cohort_lane": "the lane the deal was in when created, an index into `lanes`: the lane whose counts it is in; null if the deal is in no lane's counts",
    "cohort_outcome": "won, lost, or unresolved (still open, deleted, or closed after the censor date) within the observation window",
    "cohort_end": "the day the outcome counts for a won or lost deal; the censor date for an unresolved one",
    "images": f"recorded changes of stage, amount and close date, oldest first (timestamp, then row id): {list(IMAGE_FIELDS)}; the timestamp is when the change was recorded",
    "events": f"canonical events, oldest first: {list(EVENT_FIELDS)}; the kind is one of {list(EVENT_KINDS)}, the business date is the day it counts, delta its change to the open stock",
}  # fmt: skip
OUTCOME_OF_EVENT = {WIN: "won", LOSS: "lost"}
COUNTS = ("deals", "won", "lost", "unresolved")
BY_FLOW_EVENT = {"win": "close_won", "loss": "close_lost", "deleted": "delete"}


def creation_cohort(obs, deals) -> dict[str, tuple[str, str, date]]:
    """Each deal of the creation cohort by id: its lane at creation, its outcome (won, lost or unresolved) and the day it
    ends (the effective close, or the censor date), read from the observation rows the lane counts are made from."""
    creation = obs.stage_labels.index(CREATION)
    out = {}
    for r in np.flatnonzero(obs.stage == creation):
        deal = int(obs.deal[r])
        created = date.fromisoformat(str(deals.created[deal]))
        out[str(deals.deal_ids[deal])] = (
            obs.lanes[obs.lane[r]],
            OUTCOME_OF_EVENT.get(int(obs.event[r]), "unresolved"),
            created + timedelta(days=int(obs.time[r])),
        )
    return out


def event_kind(event: str, flags) -> str:
    """The name of a flow event: a reopening that the flow flags as restored is a restoration."""
    if event == "reopened":
        return "restore" if "restored" in flags else "reopen"
    return BY_FLOW_EVENT[event]


def _stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _day(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _cents(dollars) -> int | None:
    return None if dollars is None else round(dollars * 100)


def _images(rows) -> list[list]:
    return [
        [_stamp(at), row_id, stage, _cents(amount), _day(close)]
        for at, row_id, stage, amount, close in sorted(rows, key=lambda r: (r[0], r[1]))
    ]  # fmt: skip


def _events(rows) -> list[list]:
    kept = [
        (day, at, event_kind(event, flags), delta, sorted(flags))
        for event, day, delta, at, flags in rows
        if event != "admission"
    ]  # the admission is the creation, which `created` says
    return [[kind, day.isoformat(), _stamp(at), delta, list(flags)] for day, at, kind, delta, flags in sorted(kept, key=lambda e: e[:3])]  # fmt: skip


def registry_block(
    as_of: date, latest, deals: dict, flow, images, cohort: dict, window: dict
) -> dict:
    """The block from its sources (pure). `latest` are the state's `Latest` rows, `deals` the history's `Deal`s, `flow` rows of
    (deal, event, business date, delta, recorded at, flags), `images` rows of (deal, row id, recorded at, stage, amount in
    dollars, close date), `cohort` the creation cohort by id and `window` its window, as the block states it."""
    by_id = {r.opp: r for r in latest}
    state = sorted(by_id)
    current = {
        r["id"]: r
        for r in overview_data.deal_index(state, deals, latest, as_of, sd._segment)
    }
    flows, history = defaultdict(list), defaultdict(list)
    for opp, event, day, delta, at, flags in flow:
        flows[opp].append((event, day, delta, at, flags))
    for opp, row_id, at, stage, amount, close in images:
        history[opp].append((at, row_id, stage, amount, close))
    names = sorted(
        {c["source_lane"] for c in current.values() if c["source_lane"]}
        | {c[0] for c in cohort.values()}
    )
    index = {lane: i for i, lane in enumerate(names)}
    lanes = []
    for lane in names:
        member = funnel_data._members(lane)
        lanes.append({"lane": lane, "segment": member["segment"], "source": member["source"], "source_group": member["source.group"]})  # fmt: skip
    rows = []
    for i in state:
        now, latest_row = current[i], by_id[i]
        events = _events(flows[i])
        closing = f"close_{now['status']}"
        closed = [
            e[1] for e in events if e[0] == closing and e[3] != 0
        ]  # the counted sequence that sets the status
        lane, outcome, end = cohort.get(i, (None, None, None))
        rows.append([
            i, index.get(now["source_lane"]), now["status"], latest_row.stage, latest_row.amount_cents,
            now["created"], _day(latest_row.close_date), closed[-1] if closed else None,
            index.get(lane), outcome, _day(end), _images(history[i]), events,
        ])  # fmt: skip
    return {
        "basis": BASIS,
        "definitions": DEFINITIONS,
        "as_of": as_of.isoformat(),
        "cohort": {
            **window,
            "deals": len(cohort),
            "deals_by_lane": dict(
                sorted(Counter(c[0] for c in cohort.values()).items())
            ),
        },
        "lanes": lanes,
        "columns": list(COLUMNS),
        "deals": rows,
    }


def deal_rows(block: dict) -> list[dict]:
    """The block's deals as dicts by column name."""
    return [dict(zip(block["columns"], row, strict=True)) for row in block["deals"]]


# ---- the reads ------------------------------------------------------------------------------------


def read_inputs(store, as_of: date, deals) -> tuple:
    """(latest rows, history deals, flow rows, image rows) of the new-business deals of the state at `as_of`, as the
    store holds them. Flow rows are the evidence layer's own canonical events (`asof_opportunity_flow`, every row);
    image rows are the `OpportunityHistory` rows once each (as `derive` reads them), recorded by the end of the day."""
    known = datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)
    found = overview_data.read_sources(
        store, as_of, known, overview_data.lane_coverage(deals, deals.lanes), overview_data.latest_lanes(deals)
    )  # fmt: skip
    asof = overview_data.make_asof(store, as_of, known)
    ids = [r.opp for r in found["latest"]]
    flow = asof._rows(
        """SELECT opportunity_id, event, business_date, delta, recorded_at, flags FROM asof_opportunity_flow(?, ?)
           WHERE list_contains(?, opportunity_id) ORDER BY opportunity_id, business_date, observed_at""",
        asof.t, asof.k, ids,
    )  # fmt: skip
    columns = (
        ', r."StageName" AS _stage, r."Amount" AS _amount, r."CloseDate" AS _close'
    )
    images = asof._rows(
        f"""SELECT _id, _rid, _ts, _stage, _amount, _close FROM ({derive._history_rows("Opportunity", "OpportunityHistory", columns)})
            WHERE list_contains(?, _id) AND _ts <= ? ORDER BY _id, _ts, _rid""",
        ids, asof.day_end,
    )  # fmt: skip
    return found["latest"], found["deals"], flow, images


def deal_registry_block(store, as_of: date, deals, obs, options) -> dict:
    """The block for the deal observations `deals` and their landmark observations `obs` (fitted with `options`), from the
    store loaded through the as-of date."""
    latest, history, flow, images = read_inputs(store, as_of, deals)
    window = {
        "created_after": str(
            add_months(np.datetime64(as_of, "D"), -options.recency_months)
        ),
        "created_through": str(obs.censor_date),
        "recency_months": options.recency_months,
        "known_at": f"{as_of}T23:59:59Z",
    }
    flow = [(o, e, d, delta, at, list(flags)) for o, e, d, delta, at, flags in flow]
    return registry_block(
        as_of, latest, history, flow, images, creation_cohort(obs, deals), window
    )


# ---- the checks (`run_checks` runs them when the document holds the block) -------------------------------


def _lane_counts(block: dict) -> dict[str, Counter]:
    counted = defaultdict(Counter)
    for r in deal_rows(block):
        if r["cohort_lane"] is None:
            continue
        c = counted[block["lanes"][r["cohort_lane"]]["lane"]]
        c["deals"] += 1
        c[r["cohort_outcome"]] += 1
    return counted


def _cohort_checks(block: dict, rows: list[dict], listed: set) -> list[dict]:
    """Every cohort deal is on a row and in a stated lane count, listed in the funnel or not: the block's own total and
    by-lane counts of the cohort (read from the observations) against the rows' cohort lanes."""
    cohort = block["cohort"]
    placed = Counter(block["lanes"][r["cohort_lane"]]["lane"] for r in rows if r["cohort_lane"] is not None)  # fmt: skip
    stated = cohort["deals_by_lane"]
    outside = (set(stated) | set(placed)) - listed
    return [
        sd._check(
            "registry_cohort_total_equals_rows",
            cohort["deals"],
            sum(placed.values()),
            unit="count",
        ),
        sd._check(
            "registry_cohort_by_lane_sums_to_total",
            sum(stated.values()),
            cohort["deals"],
            unit="count",
        ),
        sd._check(
            "registry_cohort_outside_listed_lanes_equals_rows",
            sum(abs(stated.get(lane, 0) - placed.get(lane, 0)) for lane in outside),
            0,
            unit="count",
            compared=len(outside),
            reason="every cohort lane is one the funnel lists",
        ),
    ]


def registry_checks(block: dict, doc: dict, state_ids=None) -> list[dict]:
    """The block's reconciliations: each state deal once, in order; every published lane's counts from the cohort rows
    alone; the last recorded image against the current stage, amount and close date (each apart from commercial
    status); history and events strictly ordered where they must be and none past the document's as-of date, which the block's own must equal; every deal the deals block and the deal index name.
    `state_ids` are the ids of the as-of state, read apart from the block; none given, the two state checks are skipped."""
    rows = deal_rows(block)
    state = sorted(state_ids) if state_ids is not None else None
    ids = [r["id"] for r in rows]
    as_of = (doc.get("meta") or {}).get(
        "as_of"
    )  # the document's own date, not the block's claim of it
    limit = as_of or "9999-12-31"  # with no date these checks are skipped below
    known = state if state is not None else ids
    checks = [
        sd._check(
            "registry_has_every_state_deal_once",
            len(set(ids) ^ set(known)) + len(ids) - len(set(ids)),
            0,
            unit="count",
            basis="the registry's ids against the ids of the state's opportunity query",
            compared=len(state) if state else 0,
            reason="the state has no deals"
            if state is not None
            else "the state's ids were not supplied",
        ),
        sd._check(
            "registry_count_equals_state_count",
            len(ids),
            len(known),
            unit="count",
            basis="the registry's row count against the count of the state's opportunity query" if state is not None else None,
            compared=None if state is not None else 0,
            reason="the state's ids were not supplied",
        ),
        sd._check(
            "registry_deals_in_id_order",
            sum(a > b for a, b in itertools.pairwise(ids)),
            0,
            unit="count",
        ),
        sd._check(
            "registry_as_of_is_document_as_of",
            int(block["as_of"] != as_of),
            0,
            unit="count",
            compared=None if as_of else 0,
            reason="the document has no as-of date",
        ),
        sd._check(
            "registry_lane_at_creation_equals_cohort_lane",
            sum(r["cohort_lane"] is not None and r["lane_at_creation"] != r["cohort_lane"] for r in rows),
            0,
            unit="count",
        ),
    ]  # fmt: skip
    published = (doc.get("funnel") or {}).get("lanes")
    mine = _lane_counts(block)
    if published is None:
        checks.append(sd._check("registry_cohort_equals_lane_counts", 0, 0, unit="count", compared=0, reason="the funnel has no lane counts"))  # fmt: skip
    for lane in published or ():
        counts = mine.get(lane["lane"], Counter())
        checks.append(
            sd._check(
                f"registry_cohort_equals_lane_count:{lane['lane']}",
                sum(abs(lane[k] - counts[k]) for k in COUNTS),
                0,
                unit="count",
                basis="the lane's published deals, won, lost and unresolved counts against the cohort rows of the registry",
            )
        )
    checks += _cohort_checks(block, rows, {x["lane"] for x in published or ()})
    last = {r["id"]: r["images"][-1] for r in rows if r["images"]}
    for column, at in (("stage", 2), ("amount_cents", 3), ("close_date", 4)):
        now = {r["id"]: r[column] for r in rows}
        checks.append(
            sd._check(
                f"registry_last_image_equals_current:{column}",
                sum(image[at] != now[i] for i, image in last.items()),
                0,
                unit="count",
                compared=len(last),
                reason="no deal has recorded history",
            )
        )
    every = [image for r in rows for image in r["images"]]
    events = [
        e for r in rows for e in r["events"]
    ]  # a business date is a day the event counts: none is planned
    pairs = [
        (r["images"][i - 1], r["images"][i])
        for r in rows
        for i in range(1, len(r["images"]))
    ]
    checks += [
        sd._check(
            "registry_history_strictly_ordered",
            sum(a[:2] >= b[:2] for a, b in pairs),
            0,
            unit="count",
            compared=len(pairs),
            reason="no deal has two recorded changes",
        ),
        sd._check(
            "registry_history_never_passes_as_of",
            sum(image[0][:10] > limit for image in every),
            0,
            unit="count",
            compared=len(every) if as_of else 0,
            reason="no deal has recorded history"
            if as_of
            else "the document has no as-of date",
        ),
        sd._check(
            "registry_events_never_pass_as_of",
            sum(e[1] > limit or e[2][:10] > limit for e in events),
            0,
            unit="count",
            compared=len(events) if as_of else 0,
            reason="no deal has an event"
            if as_of
            else "the document has no as-of date",
        ),
    ]
    present = set(ids)
    deals_block = doc.get("deals")
    index = (doc.get("history") or {}).get("deal_index")
    for name, named in (
        ("registry_has_every_deal_block_deal", sd._described(deals_block) if sd._usable(deals_block) else None),
        ("registry_has_every_deal_index_deal", {r["id"] for r in index} if isinstance(index, list) else None),
    ):  # fmt: skip
        checks.append(
            sd._check(
                name,
                len(named - present) if named is not None else 0,
                0,
                unit="count",
                compared=len(named) if named else 0,
                reason="the document has no such deals to compare",
            )
        )
    return checks
