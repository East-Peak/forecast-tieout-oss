"""The overall plan assumptions: a metric's plan and evidence for a name (a segment, or the Total), each on a definition stated apart.

Win rate and MQL to opportunity are the plan's stated rate at each model lane and the evidence's estimate at the same lane, weighted
alike. For win rate the weight is the plan run's opportunities created times the evidence's resolved fraction (win plus loss incidence at its
supported follow-up): the opportunities expected to resolve, so both rates stand on one population. For MQL to opportunity it is the plan
run's MQLs. A lane with no weight is not in the population. Average deal is the funnel row's own plan, forecast and actual to date.
Sales cycle is the median of the lanes' win-time curves mixed on one population: each lane's cumulative win time distribution (win incidence
by day over its incidence at the supported follow-up), weighted by the plan run's opportunities times the evidence's win incidence (the
wins expected under the evidence, the same weights for both sides, so the difference is timing), over the follow-up every lane's curves
share. The plan's curves are the ones its run uses (the evidence's, time-rescaled by stated cycle over evidence median day, then sampled on integer days). A metric that cannot be built from
what the engine already computes is omitted, with the reason, never approximated. Each entry also carries the sums of its dollar items' isolated
what-ifs, as two named values. Reads only.
"""

from collections import defaultdict

from engine.harness.contract.keys import parse_lane_key
from engine.harness.planning.assumptions import OffersPerMql, Unestimated
from engine.harness.scripts import funnel_data
from engine.harness.scripts import screen_data as sd

NO_VOLUMES = "the plan's volumes were not supplied"
NO_OUTCOMES = "the runs' wins, losses and MQL inputs were not supplied"
CYCLE_METHOD = (
    "Both figures are medians of conditional win-time curves, using identical lane weights: plan-run opportunities created times the "
    "evidence's win incidence at each lane's supported end. Plan win rates do not change the lane weights. Each curve conditions on wins "
    "within that lane's own supported follow-up, not all eventual wins, and a median is reported only when reached within the shortest "
    "support across both sides. The plan figure uses the plan-run curves; it is not the plan's aggregate closed-won median."
)
HALF = 0.5
EPS = 1e-12  # the engine's own tolerance for reaching half a lane's wins
IMPACT_BASIS = "sum of isolated lane what-ifs, not additive"
RECONCILIATION = (
    "stated_won_deals",
    "implied_won_deals",
    "stated_bookings_cents",
    "implied_bookings_cents",
)
TOLERANCE = 1e-9


def _dims(name: str) -> dict:
    return {} if name == "Total" else {"segment": name}


def _lane_name(lane: str) -> str:
    return " / ".join(parse_lane_key(lane).values())


def _names(lanes) -> str:
    return ", ".join(_lane_name(x) for x in lanes)


# ---- the sources: what the runs hold, read by model lane -------------------------------------------------


def win_inputs(items, found: dict) -> list[dict]:
    """The model lanes of each plan win-rate series, with the evidence's creation-cohort win and loss incidence at each lane's supported
    follow-up (the last point of its curves), before any averaging over lanes."""
    rows = []
    for i in items:
        if i.metric != "win_rate":
            continue
        for lane in i.model_lanes:
            payload = getattr(found.get(("win_probability", lane)), "payload", None)
            curves = getattr(getattr(payload, "creation", None), "incidence", None)
            win = loss = note = None
            if curves is None:
                note = (
                    payload.reason
                    if isinstance(payload, Unestimated)
                    else "the evidence has no creation-cohort win estimate for the lane"
                )
            else:
                win, loss = curves.win[-1], curves.loss[-1]
            rows.append({"lane": lane, "plan_lane": i.plan_lane, "item_id": sd.item_id(i), "win": win, "loss": loss, "evidence_note": note})  # fmt: skip
    return rows


def mql_inputs(items, found: dict, ratios: dict) -> list[dict]:
    """The model lanes of each plan input series for MQL to opportunity (the derivations' grain), with the evidence's own estimate at
    each lane: offers per MQL over the offers per opportunity the engine uses, before any averaging over lanes."""
    rows = []
    for i in items:
        if i.metric != "mql_to_opportunity":
            continue
        for lane in i.model_lanes:
            payload = getattr(found.get(("offers_per_mql", lane)), "payload", None)
            ratio = ratios.get(lane)
            value, note = None, None
            if not isinstance(payload, OffersPerMql):
                note = (
                    payload.reason
                    if isinstance(payload, Unestimated)
                    else "the evidence has no offers-per-MQL estimate for the lane"
                )
            elif not ratio:
                note = "the evidence has no offers per opportunity for the lane"
            else:
                value = payload.per_mql / ratio
            rows.append({"lane": lane, "plan_lane": i.plan_lane, "item_id": sd.item_id(i), "evidence": value, "evidence_note": note})  # fmt: skip
    return rows


def cycle_inputs(items, found: dict, plan_curves: dict | None) -> list[dict]:
    """The model lanes of each plan win-rate series with the cumulative win incidence by day of the evidence's creation cohort and of the
    plan's (the curves its run uses, kept by the tie-out), before any weighing. A side with no curve has None and a note."""
    rows = []
    for i in items:
        if i.metric != "win_rate":
            continue
        for lane in i.model_lanes:
            payload = getattr(found.get(("win_probability", lane)), "payload", None)
            curves = getattr(getattr(payload, "creation", None), "incidence", None)
            plan = (plan_curves or {}).get(lane)
            evidence_note = None
            if curves is None:
                evidence_note = (
                    payload.reason
                    if isinstance(payload, Unestimated)
                    else "the evidence has no creation-cohort win estimate for the lane"
                )
            rows.append({"lane": lane, "plan_lane": i.plan_lane, "item_id": sd.item_id(i),
                         "evidence": None if curves is None else tuple(curves.win), "evidence_note": evidence_note,
                         "plan": None if plan is None else tuple(plan.win),
                         "plan_note": None if plan is not None else "the plan's assumption set has no creation-cohort win curve for the lane"})  # fmt: skip
    return rows


def sources(items, found: dict, ratios: dict, plan_curves: dict | None = None) -> dict:
    """What `overall_for` reads besides the funnel's sources: each model lane of the win-rate and MQL input series with the evidence's
    own estimate there, and the win-time curves of both sides."""
    return {"win": win_inputs(items, found), "mql": mql_inputs(items, found, ratios), "cycle": cycle_inputs(items, found, plan_curves)}  # fmt: skip


# ---- the roll-ups -----------------------------------------------------------------------------------------


def _sum_cents(items: list[dict], field: str) -> int | None:
    values = [i[field] for i in items]
    ok = bool(values) and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in values
    )
    return sum(values) if ok else None


def _entry(
    metric: str,
    unit: str,
    label: str,
    basis: str,
    plan,
    evidence,
    coverage: dict,
    own: dict,
    items: list[dict],
) -> dict:
    mine = [i for i in items if i["metric"] == metric]
    return {
        "metric": metric, "unit": unit, "label": label, "basis": basis,
        "plan_value": plan, "evidence_value": evidence, "coverage": coverage, **own,
        "items": [i["item_id"] for i in mine],
        "removal_sum_cents": _sum_cents(mine, "removal_cents"),
        "add_back_sum_cents": _sum_cents(mine, "add_back_cents"),
        "impact_basis": IMPACT_BASIS,
    }  # fmt: skip


def _stated(raw: dict, metric: str, plan_lane: str):
    """(the plan's value for the series, why not): the plan's one value over the year, through the funnel's own reader."""
    plan = funnel_data._Plan(raw["plan_lines"], raw["year"], raw["to_date"])
    value, _, why = plan.stated(metric, parse_lane_key(plan_lane), True)
    return value, why


def _derived(name: str, raw: dict, rows: list[dict], stage: str, noun: str):
    """(the covered lanes with their rows, the lanes the stage covers, why not): the lanes of `name` the plan-inputs run covers for
    `stage` with a positive plan figure, and the one derivation row of each that has one."""
    figure = lambda lane: raw["implied"]["year"].get(lane, {}).get(stage)
    applicable = [
        x for x in funnel_data.plan_lanes(raw, stage, _dims(name)) if figure(x) != 0
    ]
    if not applicable:
        return (
            None,
            [],
            f"no model lane of {name} has any {noun} in the plan-inputs run (no {noun} to weigh)",
        )
    by_lane = defaultdict(list)
    for r in rows:
        if r["lane"] in applicable:
            by_lane[r["lane"]].append(r)
    twice = [x for x, rs in by_lane.items() if len(rs) > 1]
    if twice:
        return (
            None,
            applicable,
            f"{_names(twice)} is derived by more than one plan input series, so a sum over the series would count it twice",
        )
    covered = [(x, by_lane[x][0]) for x in applicable if x in by_lane]
    if not covered:
        return (
            None,
            applicable,
            f"no plan input series derives the rate of any model lane of {name}",
        )
    return covered, applicable, None


def _win_rate(name: str, raw: dict, ex: dict, items: list[dict]):
    covered, applicable, why = _derived(
        name, raw, ex["win"], "opportunities_created", "plan opportunities"
    )
    if why:
        return None, why
    lanes, unweighable, zero = [], [], []
    for lane, r in covered:
        rate, note = _stated(raw, "win_rate", r["plan_lane"])
        if rate is None:
            return (
                None,
                f"the plan's win rate for {r['plan_lane']} is not one value over the year ({note or 'not stated'})",
            )
        opps = raw["implied"]["year"][lane]["opportunities_created"]
        if opps is None:
            return (
                None,
                f"the plan-inputs run has no plan opportunities for {_lane_name(lane)}, and no other weight is used",
            )
        if r["win"] is None or r["loss"] is None:
            unweighable.append(
                lane
            )  # the resolved fraction, so the weight, is the evidence's
            continue
        fraction = r["win"] + r["loss"]
        if not fraction > 0:
            zero.append(lane)
            continue
        lanes.append({"lane": lane, "plan_lane": r["plan_lane"], "item_id": r["item_id"], "plan_opportunities": opps, "resolved_fraction": fraction,
                      "weight": opps * fraction, "plan_rate": rate, "evidence_rate": r["win"] / fraction})  # fmt: skip
    of = len(applicable) - len(zero)
    if not lanes:
        if unweighable:
            return (
                None,
                f"no evidence estimate for any weighted model lane of {name}, so no weight (opportunities expected to resolve) can be built",
            )
        return (
            None,
            f"no model lane of {name} has plan opportunities expected to resolve (no plan opportunities to weigh)",
        )
    mean = lambda field: (
        sum(x["weight"] * x[field] for x in lanes) / sum(x["weight"] for x in lanes)
    )
    coverage = {"members": len(lanes), "of": of}
    own = {
        "lanes": lanes, "plan_value_matched": mean("plan_rate"), "evidence_coverage": dict(coverage),
        "evidence_note": None if len(lanes) == of else "a lane without an evidence estimate cannot be weighed: the figures are over the lanes that have one",
    }  # fmt: skip
    return _entry("win_rate", "ratio", "Win rate", "lane win rates at plan mix, weighted by plan opportunities expected to resolve",
                  mean("plan_rate"), mean("evidence_rate"), coverage, own, items), None  # fmt: skip


def _conditional(win: tuple, upto: int) -> list[float]:
    """Share of a lane's wins landed by each day 0..upto: its win incidence by the day over its incidence at the supported follow-up."""
    return [w / win[-1] for w in win[: upto + 1]]


def _reaches(lanes: list[dict], field: str, day: int) -> bool:
    """Whether the mixture of the lanes' conditional curves holds half of the wins by `day`."""
    weight = sum(x["weight"] for x in lanes)
    return sum(x["weight"] * x[field][day] for x in lanes) / weight >= HALF - EPS


def _own_median(win: tuple) -> int:
    """The lane items' own definition: the first day by which half of the lane's wins at its supported follow-up have landed."""
    return next(d for d, w in enumerate(win) if w / win[-1] >= HALF - EPS)


def _sales_cycle(name: str, raw: dict, ex: dict, items: list[dict]):
    covered, applicable, why = _derived(
        name, raw, ex.get("cycle", []), "opportunities_created", "plan opportunities"
    )
    if why:
        return None, why
    members, zero = [], []
    for lane, r in covered:
        opps = raw["implied"]["year"][lane]["opportunities_created"]
        if opps is None:
            return (
                None,
                f"the plan-inputs run has no plan opportunities for {_lane_name(lane)}, and no other weight is used",
            )
        ev, pl = r["evidence"], r["plan"]
        if ev is not None and not ev[-1] > 0:
            zero.append(lane)  # no wins expected: not in the population
        elif ev is not None and pl is not None and pl[-1] > 0:
            members.append((lane, r, opps))
    of = len(applicable) - len(zero)
    if not members:
        return (
            None,
            f"no model lane of {name} that expects wins has both the evidence's and the plan's win-time curve, so no median of their mixture can be built",
        )
    follow_up = min(min(len(r["evidence"]), len(r["plan"])) - 1 for _, r, _ in members)
    lanes = []
    for lane, r, opps in members:
        ev_end = r["evidence"][-1]
        lanes.append({"lane": lane, "plan_lane": r["plan_lane"], "item_id": r["item_id"], "plan_opportunities": opps,
                      "evidence_win_incidence": ev_end, "weight": opps * ev_end,
                      "plan_median": _own_median(r["plan"]), "evidence_median": _own_median(r["evidence"]),
                      "plan_cdf": _conditional(r["plan"], follow_up), "evidence_cdf": _conditional(r["evidence"], follow_up)})  # fmt: skip
    medians, short = {}, []
    for side in ("plan", "evidence"):
        median = next(
            (d for d in range(follow_up + 1) if _reaches(lanes, f"{side}_cdf", d)), None
        )
        medians[side] = median
        if median is None:
            short.append(side)
    if short:
        return (
            None,
            f"the mixture of {name}'s lane win-time curves does not reach 0.5 of its wins on the {' and '.join(short)} side within {follow_up} days, the follow-up every lane's curves share",
        )
    for x in (
        lanes
    ):  # published to the day the mixture reaches half: enough to recompute the median
        for side in ("plan", "evidence"):
            x[f"{side}_cdf"] = x[f"{side}_cdf"][: medians[side] + 1]
    coverage = {"members": len(lanes), "of": of}
    own = {
        "comparable": True, "comparable_reason": None, "method_note": CYCLE_METHOD,
        "lanes": lanes, "plan_value_matched": float(medians["plan"]), "evidence_coverage": dict(coverage), "follow_up_days": follow_up,
        "evidence_note": None if len(lanes) == of else "a lane missing a win-time curve, or with zero supported win incidence, on either side cannot be mixed: the figures are over the lanes that have both",
    }  # fmt: skip
    return _entry("sales_cycle_median", "days", "Sales cycle", "median of the lanes' win-time curves at plan mix, weighted by expected wins",
                  float(medians["plan"]), float(medians["evidence"]), coverage, own, items), None  # fmt: skip


def _average_deal(name: str, raw: dict, row: dict | None, items: list[dict]):
    if row is None:
        return None, f"the funnel has no row for {name}"
    cell = row["cells"]["average_deal"]
    if cell.get("plan") is None:
        return (
            None,
            f"the funnel states no plan average deal for {name}: {cell.get('plan_note') or 'no plan'}",
        )
    of = len(
        [
            x
            for x in raw["ahead"]
            if all(funnel_data._members(x)[d] == v for d, v in _dims(name).items())
        ]
    )
    out = (
        (row["cells"]["won_deals"].get("forecast_scope") or {}).get("excluded")
    ) or ()
    own = {
        "plan_basis": cell["plan_basis"], "plan_note": cell.get("plan_note"), "actual_to_date": cell["actual"],
        "evidence_basis": "forecast full-year bookings / forecast won deals, from the funnel row",
    }  # fmt: skip
    return _entry("average_deal", "cents", "Average deal", "plan bookings / plan won deals; evidence is the full-year forecast including actuals to date", cell["plan"], cell["forecast"], {"members": of - len(out), "of": of}, own, items), None  # fmt: skip


def _mql(name: str, raw: dict, ex: dict, items: list[dict]):
    mqls_of = lambda lane: raw["implied"]["year"].get(lane, {}).get("mqls")
    # a lane the plan gives no MQLs is not in the population: it adds nothing to the plan or the evidence and is not counted
    applicable = [
        x for x in funnel_data.plan_lanes(raw, "mqls", _dims(name)) if mqls_of(x) != 0
    ]
    if not applicable:
        return (
            None,
            f"no model lane of {name} has any plan MQLs in the plan-inputs run (no plan MQLs to weigh)",
        )
    by_lane = defaultdict(list)
    for r in ex["mql"]:
        if r["lane"] in applicable:
            by_lane[r["lane"]].append(r)
    twice = [x for x, rs in by_lane.items() if len(rs) > 1]
    if twice:
        return (
            None,
            f"{_names(twice)} is derived by more than one plan input series, so a sum over the series would count it twice",
        )
    covered = [x for x in applicable if x in by_lane]
    if not covered:
        return (
            None,
            f"no plan input series derives the conversion of any model lane of {name}",
        )
    plan = funnel_data._Plan(raw["plan_lines"], raw["year"], raw["to_date"])
    lanes = []
    for lane in covered:
        r = by_lane[lane][0]
        conversion, _, why = plan.stated(
            "mql_to_opportunity", parse_lane_key(r["plan_lane"]), True
        )
        if conversion is None:
            return (
                None,
                f"the plan's conversion for {r['plan_lane']} is not one value over the year ({why or 'not stated'})",
            )
        if mqls_of(lane) is None:
            return (
                None,
                f"the plan-inputs run has no plan MQLs for {_lane_name(lane)}, and no other weight is used",
            )
        lanes.append({"lane": lane, "plan_lane": r["plan_lane"], "item_id": r["item_id"], "plan_mqls": mqls_of(lane),
                      "plan_conversion": conversion, "evidence_conversion": r["evidence"]})  # fmt: skip
    mean = lambda field, mine: sum(x["plan_mqls"] * x[field] for x in mine) / sum(x["plan_mqls"] for x in mine) if mine else None  # fmt: skip
    have = [x for x in lanes if x["evidence_conversion"] is not None]
    own = {
        "comparable": False, "comparable_reason": sd.MQL_BASIS["not_comparable"],  # the item's own flag and wording: the evidence is a flow estimate
        "lanes": lanes, "plan_value_matched": mean("plan_conversion", have), "evidence_coverage": {"members": len(have), "of": len(lanes)},
        "evidence_note": None if len(have) == len(lanes) else "the evidence has no estimate for some weighted lane: the evidence and the matched plan are over the lanes that have one",
    }  # fmt: skip
    return _entry("mql_to_opportunity", "ratio", "MQL to opportunity", "opportunities per MQL at plan MQL mix", mean("plan_conversion", lanes),
                  mean("evidence_conversion", have), {"members": len(lanes), "of": len(applicable)}, own, items), None  # fmt: skip


def overall_for(
    name: str, items: list[dict], raw: dict, ex: dict | None, row: dict | None
) -> tuple[list[dict], list[dict]]:
    """(the entries, the metrics left out and why) for one name. `raw` is the funnel's sources, `ex` what `sources` read, `row` the
    name's funnel row (None where there is none)."""
    entries, omitted = [], []
    builds = (
        ("win_rate", lambda: _win_rate(name, raw, ex, items) if ex else (None, NO_OUTCOMES)),
        ("average_deal", lambda: _average_deal(name, raw, row, items)),
        ("sales_cycle_median", lambda: _sales_cycle(name, raw, ex, items) if ex else (None, NO_OUTCOMES)),
        ("mql_to_opportunity", lambda: _mql(name, raw, ex, items) if ex else (None, NO_OUTCOMES)),
    )  # fmt: skip
    for metric, build in builds:
        entry, why = build()
        if entry:
            entries.append(entry)
        else:
            omitted.append({"metric": metric, "reason": why})
    entries.sort(
        key=lambda e: (
            "win_rate",
            "sales_cycle_median",
            "average_deal",
            "mql_to_opportunity",
        ).index(e["metric"])
    )
    return entries, omitted


def reconciliation(name: str, raw: dict | None, row: dict | None) -> dict:
    """The plan's stated won deals and bookings beside what its inputs imply, as plain figures: a business discrepancy, not a check."""
    out = dict.fromkeys(RECONCILIATION)
    if raw is None:
        return out
    cells = (row or {}).get("cells") or {}
    stated = lambda stage: cells.get(stage, {}).get("plan") if cells.get(stage, {}).get("plan_basis") in ("stated", "derived") else None  # fmt: skip
    implied = lambda stage: funnel_data.plan_volume(raw, stage, _dims(name))
    bookings = implied("bookings")
    return {"stated_won_deals": stated("won_deals"), "implied_won_deals": implied("won_deals"),
            "stated_bookings_cents": stated("bookings"), "implied_bookings_cents": None if bookings is None else round(bookings)}  # fmt: skip


def _rows(funnel) -> dict:
    """The funnel's segment-first rows: the total under 'Total', each segment under its name."""
    rows = funnel.get("rows") if sd._usable(funnel) else None
    return {
        ("Total" if r["level"] == "total" else r["label"]): r
        for r in rows or ()
        if r.get("hierarchy") == "segment" and r["level"] in ("total", "segment")
    }  # fmt: skip


def attach(bridge: dict, raw: dict | None, ex: dict | None, funnel) -> None:
    """Put `overall`, `overall_omitted` and `plan_reconciliation` in every name's assumptions. `raw` is the funnel's sources (None where
    not supplied), `ex` what `sources` read, `funnel` the document's funnel block."""
    rows = _rows(funnel)
    for name, block in bridge.items():
        a = block["assumptions"]
        if raw is None:
            a["overall"], a["overall_omitted"] = (
                [],
                [{"metric": None, "reason": NO_VOLUMES}],
            )
        else:
            a["overall"], a["overall_omitted"] = overall_for(
                name, a["items"], raw, ex, rows.get(name)
            )
        a["plan_reconciliation"] = reconciliation(name, raw, rows.get(name))


# ---- the checks -----------------------------------------------------------------------------------------


def _close(a, b) -> float:
    """How far apart two figures are: 0 when both are none, one for a figure against none."""
    if a is None or b is None:
        return float(a is not b)
    return abs(a - b) / max(1.0, abs(b))


def _arithmetic(tag: str, e: dict) -> dict:
    gap = 0.0
    if e["metric"] == "win_rate":
        lanes = e["lanes"]
        weight = sum(x["weight"] for x in lanes)
        gap = max(
            [
                _close(x["weight"], x["plan_opportunities"] * x["resolved_fraction"])
                for x in lanes
            ],
            default=0.0,
        )
        for value, field in (
            ("plan_value", "plan_rate"),
            ("plan_value_matched", "plan_rate"),
            ("evidence_value", "evidence_rate"),
        ):
            mean = (
                sum(x["weight"] * x[field] for x in lanes) / weight
                if weight > 0
                else None
            )
            gap = max(gap, _close(e[value], mean))
    elif e["metric"] == "mql_to_opportunity":
        have = [x for x in e["lanes"] if x["evidence_conversion"] is not None]
        mean = lambda field, mine: sum(x["plan_mqls"] * x[field] for x in mine) / sum(x["plan_mqls"] for x in mine) if sum(x["plan_mqls"] for x in mine) > 0 else None  # fmt: skip
        for value, field, mine in (("plan_value", "plan_conversion", e["lanes"]), ("plan_value_matched", "plan_conversion", have), ("evidence_value", "evidence_conversion", have)):  # fmt: skip
            gap = max(gap, _close(e[value], mean(field, mine)))
        gap = max(
            gap,
            float(
                e["evidence_coverage"] != {"members": len(have), "of": len(e["lanes"])}
            ),
        )
    elif e["metric"] == "sales_cycle_median":
        gap = _cycle_gap(e)
    return sd._check(f"overall_arithmetic:{tag}", gap, 0, TOLERANCE, "ratio")


def _cycle_gap(e: dict) -> float:
    """The sales cycle from its own lanes: each weight is opportunities times the evidence's incidence, each side's value the first day the
    weighted mix of the published curves holds half the wins (they run to that day), the matched plan the plan, the coverage the same."""
    lanes = e["lanes"]
    gap = max(
        [
            _close(x["weight"], x["plan_opportunities"] * x["evidence_win_incidence"])
            for x in lanes
        ],
        default=0.0,
    )
    gap = max(
        gap,
        _close(e["plan_value_matched"], e["plan_value"]),
        float(e["evidence_coverage"] != e["coverage"]),
    )
    for value in ("plan", "evidence"):
        day = e[f"{value}_value"]
        field = f"{value}_cdf"
        first = (
            isinstance(day, int | float)
            and day == int(day)
            and all(len(x[field]) == int(day) + 1 for x in lanes)
            and _reaches(lanes, field, int(day))
            and (
                day == 0
                or not _reaches(
                    [{**x, field: x[field][:-1]} for x in lanes], field, int(day) - 1
                )
            )
        )
        gap = max(gap, float(not first), float(not day <= e["follow_up_days"]))
    return gap


def _lane_range(tag: str, e: dict) -> dict:
    """Each side's mixture median lies between the smallest and the largest of the member lanes' own medians of the same curves."""
    gap = 0.0
    for side in ("plan", "evidence"):
        medians = [x[f"{side}_median"] for x in e["lanes"]]
        gap += max(
            0.0, min(medians) - e[f"{side}_value"], e[f"{side}_value"] - max(medians)
        )
    return sd._check(f"overall_median_within_lane_medians:{tag}", gap, 0, unit="days")


def _coverage(tag: str, e: dict) -> dict:
    members, of = e["coverage"]["members"], e["coverage"]["of"]
    keys = [x["lane"] if isinstance(x, dict) else x for x in e.get("lanes", ())]
    bad = (not 1 <= members <= of) + (
        bool(keys) and (len(keys) != members or len(set(keys)) != len(keys))
    )
    return sd._check(f"overall_coverage:{tag}", bad, 0, unit="count")


def _item_checks(tag: str, e: dict, items: list[dict]) -> list[dict]:
    listed = e["items"]
    have = {i["item_id"] for i in items if i["metric"] == e["metric"]}
    mine = [i for i in items if i["item_id"] in listed]
    checks = [
        sd._check(
            f"overall_items_exist:{tag}",
            len(set(listed) ^ have) + (len(set(listed)) != len(listed)),
            0,
            unit="count",
        )
    ]
    gap = sum(
        _close(e[f"{m}_sum_cents"], _sum_cents(mine, f"{m}_cents"))
        for m in ("removal", "add_back")
    )
    return [
        *checks,
        sd._check(f"overall_impacts_equal_item_sums:{tag}", gap, 0, unit="cents"),
    ]


def _average_deal_check(name: str, e: dict, row: dict | None) -> dict:
    check = f"overall_average_deal_equals_funnel_row:{name}"
    if row is None:
        return sd._skipped(
            check, "the funnel has no row for the name", sd.CONSISTENCY, None, "cents"
        )
    cell = row["cells"]["average_deal"]
    gap = sum(_close(e[field], cell.get(source)) * max(1.0, abs(cell.get(source) or 0)) for field, source in (("plan_value", "plan"), ("evidence_value", "forecast"), ("actual_to_date", "actual")))  # fmt: skip
    return sd._check(check, gap, 0, 0)


def _totals(bridge: dict) -> list[dict]:
    """The Total's lane weights are the sum of the segments' wherever every name has the entry."""
    out = []
    pick = lambda n, metric: next(
        (
            e
            for e in bridge[n]["assumptions"].get("overall", ())
            if e["metric"] == metric
        ),
        None,
    )
    segments = [n for n in bridge if n != "Total"]
    for metric, field in (
        ("win_rate", "weight"),
        ("sales_cycle_median", "weight"),
        ("mql_to_opportunity", "plan_mqls"),
    ):
        entries = {n: pick(n, metric) for n in bridge}
        if "Total" not in bridge or not all(entries.values()):
            continue
        values = [
            sum(x[field] for x in entries[n]["lanes"]) for n in (*segments, "Total")
        ]
        out.append(sd._check(f"overall_total_is_sum_of_segments:{metric}:{field}", values[-1], sum(values[:-1]), TOLERANCE * max(1.0, abs(values[-1])), "count"))  # fmt: skip
    return out


def overall_checks(doc: dict) -> list[dict]:
    """Per name and metric: the arithmetic from its own lanes and weights, the coverage, the items and the impact sums, the average deal
    against the funnel row's cells, and the Total's weights against the segments'. All are document consistency: none rests on a source
    computed apart from the entry. The plan's stated figures against its inputs' implied ones are reported (`plan_reconciliation`), not checked."""
    bridge, rows, checks = doc["bridge"], _rows(doc.get("funnel")), []
    for name, block in bridge.items():
        a = block["assumptions"]
        for e in a.get("overall", ()):
            tag = f"{name}:{e['metric']}"
            checks += [
                _arithmetic(tag, e),
                _coverage(tag, e),
                *_item_checks(tag, e, a["items"]),
            ]
            if e["metric"] == "average_deal":
                checks.append(_average_deal_check(name, e, rows.get(name)))
            if e["metric"] == "sales_cycle_median":
                checks.append(_lane_range(tag, e))
    return checks + _totals(bridge)
