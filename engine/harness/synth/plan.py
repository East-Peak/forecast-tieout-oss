"""The plan writer: what a planning team would state on the plan date, from the evidence it could see.

It reads ONLY the extracts written at or before the plan date, in contemporaneous mode, through the
evidence loader and the governed query layer (`load` + `query()`, plus the evidence's as-of views for the
few quantities the catalog has no metric for). It never reads the truth, the simulation or a later
extract, and it draws its own randomness from the seed alone, so the plan is the same whatever the
future turns out to be.

It walks the way a planning session goes: a finger-to-the-wind target (last year's actual times a
growth ambition), split by segment and month; the assumptions the team commits to, each last year's
observed value as of the plan date, rounded as a planner rounds, plus a few specific optimisms; and the
volumes the plan states for itself, derived with a spreadsheet's arithmetic (ratios and lags), moving
left from the target: wins, opportunities, MQLs by program, required heads. The arithmetic is
deliberately not the simulation's mechanism and is not forced to tie to the target through any model.

Every optimism is recorded for the truth manifest, never in the plan file.
"""

import json
import math
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median

from ..catalog import load_catalog
from ..contract.keys import lane_key
from ..evidence import AsOf, load
from ..query import query
from .rng import Streams

CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "adapters" / "generated" / "catalog.yaml"
)
SEGMENTS = ("SMB", "Mid-Market", "Enterprise")
GROUP_OF = {
    "Paid": "Marketing",
    "Events": "Marketing",
    "Inbound": "Marketing",
    "ABM": "Marketing",
    "BDR Outbound": "Sales",
    "AE Self-Sourced": "Sales",
    "Partner": "Partner",
}
PLANNED_GROUPS = ("Marketing", "Sales", "Partner")
MARKETING = ("Paid", "Events", "Inbound", "ABM")
# Metric ids the plan needs that the catalog does not define yet (a clearly named provisional id each).
PROVISIONAL = {
    "provisional_spend": (
        "cents",
        "Program spend per month; needs a `program` dimension",
    ),
    "provisional_cost_per_mql": (
        "cents",
        "Spend over MQLs by program; needs a `program` dimension",
    ),
    "provisional_source_mix": ("ratio", "Share of a segment's wins by source"),
    "provisional_bdr_opps_per_ramped_month": (
        "count",
        "Opportunities per ramped BDR-month, by segment",
    ),
    "provisional_ae_self_sourced_per_ramped_month": (
        "count",
        "Self-sourced opportunities per ramped AE-month, by segment",
    ),
    "provisional_planned_heads": (
        "count",
        "Planned head count by role (and segment for AEs); needs a `role` dimension",
    ),
    "provisional_ramp_days": ("days", "Assumed days to a ramped AE"),
    "provisional_hire_slip_days": (
        "days",
        "Assumed days between a planned and an actual start",
    ),
    "provisional_carrying_capacity_per_ae": (
        "count",
        "Open deals one ramped AE can work, by segment",
    ),
    "provisional_required_heads": (
        "count",
        "Ramped heads the plan's own volumes need, by role",
    ),
    "provisional_planned_ramped_heads": (
        "count",
        "Planned heads past the assumed ramp, by role",
    ),
}
AUTHORS = {
    "target": "CEO and CFO (fictional)",
    "sales": "Sales Operations (fictional)",
    "marketing": "Marketing (fictional)",
    "leadership": "Sales Leadership (fictional)",
    "check": "Revenue Operations planning sheet (fictional)",
}
RECORDED_HOUR = {"target": 12, "input": 14, "check": 16}


def _round_to(x: float, step: float) -> float:
    return math.floor(x / step + 0.5) * step


def split_exact(total: int, weights: list[int]) -> list[int]:
    """Integer shares of `total` in proportion to integer `weights`: floor shares, then the leftover
    units go to the largest remainders (ties to the earlier). Exact, no floating point."""
    scale = sum(weights)
    if scale <= 0:
        weights, scale = [1] * len(weights), len(weights)
    out = [total * w // scale for w in weights]
    order = sorted(range(len(out)), key=lambda i: (-(total * weights[i] % scale), i))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def month_firsts(start: date, n: int = 12) -> list[date]:
    out, y, m = [], start.year, start.month
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def program_source(campaign_type: str) -> str:
    """The planning team's own taxonomy of its programs."""
    t = campaign_type.lower()
    if "abm" in t:
        return "ABM"
    if "paid" in t or "display" in t:
        return "Paid"
    if "trade" in t or "webinar" in t or "event" in t:
        return "Events"
    return "Inbound"


@dataclass
class PlanBuild:
    lines: list[dict]
    optimisms: list[dict]
    manifest: dict
    summary: str
    facts: dict = field(default_factory=dict)


class _Reader:
    """The evidence as of the plan date, contemporaneous."""

    def __init__(self, folders: list[Path], plan_date: date):
        self.store = load(folders)
        self.catalog = load_catalog(CATALOG_PATH)
        self.t = plan_date
        self.asof = AsOf.contemporaneous(self.store, plan_date)

    def metric(self, metric, group_by=(), window=None, as_of=None) -> dict:
        cells = query(
            self.store,
            self.catalog,
            metric,
            list(group_by),
            None,
            window,
            as_of or self.t,
            mode="contemporaneous",
        )
        return {c.key: c for c in cells}

    def sql(self, text: str, *tables: str, extra=()) -> list[tuple]:
        """Rows of `text`; each `{}` is replaced in order by `asof_<table>(t, k)`; `extra` binds later `?`s."""
        params: list = []
        for _ in tables:
            params += [self.asof.t, self.asof.k]
        params += list(extra)
        marks = text.format(*(f"asof_{name}(?, ?)" for name in tables))
        return self.store.con.execute(marks, params).fetchall()


def _val(cell) -> float | None:
    return None if cell is None or cell.value is None else float(cell.value)


def build_plan(
    extract_folders: list[Path], plan_date: date, seed: int, version: str | None = None
) -> PlanBuild | None:
    """The plan as of `plan_date`, from the system folders of extracts at or before it; None when the
    evidence holds no bookings to plan from."""
    rd = _Reader(extract_folders, plan_date)
    streams = Streams(seed)  # the plan's randomness depends on the seed alone
    rng = lambda *key: streams.rng("plan", *key)
    this_fy = plan_date.year if plan_date.month >= 2 else plan_date.year - 1
    plan_fy = this_fy + 1
    version = version or f"FY{str(plan_fy)[2:]}-v1"
    last = (date(this_fy, 2, 1), date(plan_fy, 1, 31))
    months = month_firsts(date(plan_fy, 2, 1))
    pre_months = month_firsts(
        date(plan_fy - 1, 2, 1)
    )  # last year's months, for seasonality
    lines: list[dict] = []
    optimisms: list[dict] = []
    facts: dict = {
        "version": version,
        "plan_date": plan_date.isoformat(),
        "fiscal_year": plan_fy,
    }

    def put(metric, lane, period, value, unit, role, author):
        stamp = datetime(
            plan_date.year, plan_date.month, plan_date.day, RECORDED_HOUR[role]
        )
        lines.append(
            {
                "plan_version": version,
                "metric": metric,
                "lane": lane_key(lane) if isinstance(lane, dict) else lane,
                "period": period.isoformat(),
                "value": value,
                "unit": unit,
                "role": role,
                "author": author,
                "recorded_at": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )

    def flat(metric, lane, value, unit, author):
        for m in months:
            put(metric, lane, m, value, unit, "input", author)

    # ---- the target, top down --------------------------------------------------------------------
    by_seg = rd.metric("bookings", ["segment"], last)
    seg_actual = {s: int(_val(by_seg.get((s,))) or 0) for s in SEGMENTS}
    last_actual = sum(seg_actual.values())
    if last_actual <= 0:
        return None
    # seasonality is read from won-deal counts, so one very large deal does not set a month
    by_month = rd.metric("won_deals", ["month"], last)
    month_weights = [
        int(_val(by_month.get((m.strftime("%Y-%m"),))) or 0) for m in pre_months
    ]
    ambition_pct = int(
        rng("ambition").integers(10, 26)
    )  # the finger to the wind: plus 10 to 25 percent
    target_total = (last_actual * (100 + ambition_pct) + 50) // 100
    seg_targets = split_exact(target_total, [seg_actual[s] for s in SEGMENTS])
    target = {}
    for s, total in zip(SEGMENTS, seg_targets, strict=True):
        per_month = split_exact(total, month_weights)
        target[s] = per_month
        for m, v in zip(months, per_month, strict=True):
            put("bookings", {"segment": s}, m, v, "cents", "target", AUTHORS["target"])
    facts.update(
        last_fy_actual_cents=last_actual,
        segment_actual_cents=seg_actual,
        ambition_pct=ambition_pct,
        target_cents=target_total,
        segment_target_cents=dict(zip(SEGMENTS, seg_targets, strict=True)),
    )

    # ---- last year's observed rates at the plan's grain ------------------------------------------
    # win rates read two years of cohorts: long cycles leave one year's mature cohorts thin and
    # skewed to early losses
    mature = (date(this_fy - 1, 2, 1), last[1])
    win = rd.metric("win_rate", ["segment", "source.group"], mature)
    win_seg = rd.metric("win_rate", ["segment"], mature)
    deal = rd.metric("average_deal", ["segment", "source.group"], last)
    deal_seg = rd.metric("average_deal", ["segment"], last)
    cyc = rd.metric("sales_cycle_median", ["segment", "source.group"], last)
    cyc_seg = rd.metric("sales_cycle_median", ["segment"], last)
    wins_seg_src = rd.metric("won_deals", ["segment", "source"], last)
    wins_seg = rd.metric("won_deals", ["segment"], last)

    def supported(cell, floor) -> float | None:
        v = _val(cell)
        n = (
            cell.denominator
            if cell is not None and cell.denominator is not None
            else None
        )
        return v if v is not None and (n is None or n >= floor) else None

    evidence_win, evidence_deal, evidence_cycle = {}, {}, {}
    for s in SEGMENTS:
        for g in PLANNED_GROUPS:
            evidence_win[s, g] = supported(win.get((s, g)), 15) or _val(
                win_seg.get((s,))
            )
            evidence_deal[s, g] = supported(deal.get((s, g)), 4) or _val(
                deal_seg.get((s,))
            )
            evidence_cycle[s, g] = supported(cyc.get((s, g)), 4) or _val(
                cyc_seg.get((s,))
            )

    # optimism: the deal-size assumption includes last year's one very large deal
    seg_all_in = {}
    for s in SEGMENTS:
        wins_n = _val(wins_seg.get((s,))) or 0
        seg_all_in[s] = seg_actual[s] / wins_n if wins_n else None
    ratio = {
        s: (seg_all_in[s] / _val(deal_seg.get((s,))))
        for s in SEGMENTS
        if seg_all_in[s] and _val(deal_seg.get((s,)))
    }
    big_segment = (
        max(ratio, key=ratio.get) if ratio and max(ratio.values()) > 1.15 else None
    )

    # optimism: the win-rate improvement seen in one lane is assumed to continue
    half = (date(this_fy, 8, 1), last[1])
    first_half = (last[0], date(this_fy, 7, 31))
    recent = rd.metric("win_rate", ["segment", "source.group"], half)
    older = rd.metric("win_rate", ["segment", "source.group"], first_half)
    best, best_gain = None, 0.04
    for s in SEGMENTS:
        for g in PLANNED_GROUPS:
            a, b = recent.get((s, g)), older.get((s, g))
            if a is None or b is None or _val(a) is None or _val(b) is None:
                continue
            if (
                (a.denominator or 0) >= 20
                and (b.denominator or 0) >= 20
                and _val(a) - _val(b) > best_gain
            ):
                best, best_gain = (s, g), _val(a) - _val(b)
    continue_delta = round(float(rng("win_continue").uniform(0.03, 0.06)), 2)

    plan_win, plan_deal, plan_cycle = {}, {}, {}
    for s in SEGMENTS:
        for g in PLANNED_GROUPS:
            lane = {"segment": s, "source.group": g}
            w = evidence_win[s, g]
            if w is None:
                continue
            value = _round_to(w, 0.01)
            if best == (s, g):
                value = _round_to(_val(recent[s, g]) + continue_delta, 0.01)
                optimisms.append(
                    _opt(
                        "win_rate_improvement_continues",
                        "win_rate",
                        lane,
                        "ratio",
                        w,
                        value,
                        f"last six months ran {_val(recent[s, g]):.3f}; the plan adds {continue_delta} more",
                    )
                    | {
                        "window": [d.isoformat() for d in mature],
                        "grain": "lane"
                        if supported(win.get((s, g)), 15)
                        else "segment",
                    }
                )
            if value <= 0:
                continue
            plan_win[s, g] = round(value, 2)
            d = evidence_deal[s, g]
            if d is not None:
                value = _round_to(d, 50_000)
                if s == big_segment:
                    value = _round_to(seg_all_in[s], 50_000)
                    optimisms.append(
                        _opt(
                            "deal_size_includes_the_very_large_deal",
                            "average_deal",
                            lane,
                            "cents",
                            d,
                            value,
                            "the segment's average includes last year's one very large deal",
                        )
                        | {
                            "window": [d.isoformat() for d in last],
                            "grain": "lane"
                            if supported(deal.get((s, g)), 4)
                            else "segment",
                        }
                    )
                plan_deal[s, g] = int(value)
            c = evidence_cycle[s, g]
            if c is not None:
                plan_cycle[s, g] = int(_round_to(c, 5))
            flat("win_rate", lane, plan_win[s, g], "ratio", AUTHORS["sales"])
            if (s, g) in plan_deal:
                flat("average_deal", lane, plan_deal[s, g], "cents", AUTHORS["sales"])
            if (s, g) in plan_cycle:
                flat(
                    "sales_cycle_median",
                    lane,
                    plan_cycle[s, g],
                    "days",
                    AUTHORS["sales"],
                )

    # ---- the planned source mix, from last year's wins -------------------------------------------
    mix: dict[tuple, float] = {}
    for s in SEGMENTS:
        shares = {src: _val(wins_seg_src.get((s, src))) or 0 for src in GROUP_OF}
        total = sum(shares.values())
        for src, n in shares.items():
            mix[s, src] = round(n / total, 4) if total else 0.0
            flat(
                "provisional_source_mix",
                {"segment": s, "source": src},
                mix[s, src],
                "ratio",
                AUTHORS["sales"],
            )

    # ---- marketing: programs, spend, cost per MQL, MQL to opportunity ------------------------------
    w1 = date(plan_date.year, plan_date.month, 1) - timedelta(
        days=1
    )  # last complete month's end
    w0 = date(w1.year - 1, w1.month, 1) + timedelta(days=32)
    w0 = date(w0.year, w0.month, 1)  # twelve complete months: w0 .. w1
    spend_rows = rd.sql(
        "SELECT c.name, c.type, s.month, s.amount_cents FROM {} s JOIN {} c USING (campaign_id)",
        "spend",
        "campaign",
    )
    spend = {}
    ptype = {}
    for name, ctype, month, cents in spend_rows:
        spend[name, month] = spend.get((name, month), 0) + int(cents)
        ptype[name] = ctype
    mql_rows = rd.sql(
        "SELECT c.name, count(DISTINCT l.lead_id) FROM {} l JOIN {} tc ON tc.lead_id = l.lead_id "
        "JOIN {} c ON c.campaign_id = tc.campaign_id WHERE l.mql_date BETWEEN ? AND ? GROUP BY 1",
        "lead",
        "touch",
        "campaign",
        extra=[w0, w1],
    )
    program_mqls = {name: int(n) for name, n in mql_rows}
    programs = sorted(ptype)
    window_months = month_firsts(w0)
    prior_months = month_firsts(date(w0.year - 1, w0.month, 1))
    spend_w = {p: sum(spend.get((p, m), 0) for m in window_months) for p in programs}
    spend_prior = sum(spend.get((p, m), 0) for p in programs for m in prior_months)
    growth = (
        min(0.6, max(0.0, sum(spend_w.values()) / spend_prior - 1))
        if spend_prior
        else 0.0
    )
    growth = round(growth, 2)
    cost_evidence = {
        p: spend_w[p] / program_mqls[p]
        for p in programs
        if program_mqls.get(p) and spend_w[p]
    }
    step_pool = [
        p
        for p in programs
        if p in cost_evidence and program_source(ptype[p]) in ("Paid", "Events", "ABM")
    ]
    stepped, step_factor = None, 1.0
    if step_pool:
        stepped = step_pool[int(rng("step_program").integers(0, len(step_pool)))]
        step_factor = round(float(rng("step_factor").uniform(1.4, 1.8)), 2)
    plan_cost, plan_spend = {}, {}
    for p in programs:
        if p not in cost_evidence:
            continue
        plan_cost[p] = int(_round_to(cost_evidence[p], 500))  # to the nearest $5
        for m in months:
            base = spend.get((p, date(m.year - 1, m.month, 1)))
            if base is None:
                base = spend.get((p, date(m.year - 2, m.month, 1)), 0) * (1 + growth)
            value = base * (1 + growth) * (step_factor if p == stepped else 1.0)
            plan_spend[p, m] = int(_round_to(value, 10_000))  # to the nearest $100
            put(
                "provisional_spend",
                {"program": p},
                m,
                plan_spend[p, m],
                "cents",
                "input",
                AUTHORS["marketing"],
            )
        flat(
            "provisional_cost_per_mql",
            {"program": p},
            plan_cost[p],
            "cents",
            AUTHORS["marketing"],
        )
    if stepped:
        planned = int(sum(plan_spend[stepped, m] for m in months))
        run_rate = int(planned / step_factor)
        optimisms.append(
            _opt(
                "cost_per_mql_flat_while_spend_steps_up",
                "provisional_spend",
                {"program": stepped},
                "cents",
                run_rate,
                planned,
                f"spend steps up {step_factor}x on last year's run rate plus growth (a year's total shown) while cost "
                f"per MQL is held flat at ${plan_cost[stepped] / 100:,.0f}",
            )
            | {
                "spend_step_factor": step_factor,
                "held_cost_per_mql_cents": plan_cost[stepped],
                "evidence_cost_per_mql_cents": cost_evidence[stepped],
            }
        )
    r_win = rd.metric("mql_to_opportunity", ["source"], last)
    r_lag = rd.metric("mql_to_opportunity_lag", ["source"], last)
    plan_rate, plan_lag = {}, {}
    for src in MARKETING:
        v = _val(r_win.get((src,)))
        if v and _round_to(v, 0.01) > 0:
            plan_rate[src] = round(_round_to(v, 0.01), 2)
            flat(
                "mql_to_opportunity",
                {"source": src},
                plan_rate[src],
                "ratio",
                AUTHORS["marketing"],
            )
        lag = _val(r_lag.get((src,)))
        if lag is not None:
            plan_lag[src] = int(_round_to(lag, 5))
            flat(
                "mql_to_opportunity_lag",
                {"source": src},
                plan_lag[src],
                "days",
                AUTHORS["marketing"],
            )

    # ---- people: sourcing rates, heads, ramp, slip, capacity ------------------------------------------
    people = rd.sql(
        "SELECT person_id, role, team, segment, start_date, end_date, user_id FROM {}",
        "person",
    )
    ae_seg = {
        team: seg for _, role, team, seg, _, _, _ in people if role == "AE" and seg
    }
    opp_rows = rd.sql(
        "SELECT o.owner_id, o.sourcing_user_id, CAST(o.created_at AS DATE), o.stage, o.close_date, o.type FROM {} o",
        "opportunity",
    )
    tenure_floor = 90
    person_by_user = {
        u: (pid, role, seg, st, en) for pid, role, _, seg, st, en, u in people if u
    }

    def person_months(role, seg=None) -> float:
        days = 0
        for _, r, _, sg, st, en, _ in people:
            if r != role or (seg and sg != seg):
                continue
            lo = max(last[0], st + timedelta(days=tenure_floor))
            hi = min(last[1], (en - timedelta(days=1)) if en else last[1])
            days += max(0, (hi - lo).days + 1)
        return days / 30.4375

    def sourced(role, seg) -> int:
        n = 0
        for _, src_user, created, _, _, typ in opp_rows:
            who = person_by_user.get(src_user)
            if (
                typ == "New Business"
                and who
                and who[1] == role
                and who[2] == seg
                and last[0] <= created <= last[1]
            ):
                n += 1
        return n

    bdr_rate, ae_self_rate = {}, {}
    for s in SEGMENTS:
        pm = person_months("BDR", s)
        rate = _round_to(sourced("BDR", s) / pm, 0.25) if pm >= 3 else 0
        if rate > 0:
            bdr_rate[s] = round(rate, 2)
            flat(
                "provisional_bdr_opps_per_ramped_month",
                {"segment": s},
                bdr_rate[s],
                "count",
                AUTHORS["sales"],
            )
        pm = person_months("AE", s)
        rate = _round_to(sourced("AE", s) / pm, 0.05) if pm >= 3 else 0
        if rate > 0:
            ae_self_rate[s] = round(rate, 2)
            flat(
                "provisional_ae_self_sourced_per_ramped_month",
                {"segment": s},
                ae_self_rate[s],
                "count",
                AUTHORS["sales"],
            )

    # ramp: days from start to first win, for AEs hired after the books begin
    first_win: dict[str, date] = {}
    for owner, _, _, stage, close, typ in opp_rows:
        if (
            typ == "New Business"
            and stage == "Closed Won"
            and close
            and owner in person_by_user
        ):
            first_win[owner] = min(close, first_win.get(owner, close))
    earliest = min((c for _, _, c, _, _, _ in opp_rows), default=None)
    ramps = [
        (first_win[u] - st).days
        for u, (_, role, _, st, _) in person_by_user.items()
        if role == "AE" and u in first_win and earliest and st > earliest
    ]
    ramp_evidence = median(ramps) if len(ramps) >= 3 else None
    ramp_factor = round(float(rng("ramp").uniform(0.65, 0.8)), 2)
    ramp_plan = int(
        _round_to((ramp_evidence or 150) * (ramp_factor if ramp_evidence else 1.0), 15)
    )
    flat(
        "provisional_ramp_days",
        {"role": "AE"},
        ramp_plan,
        "days",
        AUTHORS["leadership"],
    )
    if ramp_evidence:
        optimisms.append(
            _opt(
                "ramp_shorter_than_history",
                "provisional_ramp_days",
                {"role": "AE"},
                "days",
                ramp_evidence,
                ramp_plan,
                f"history is {ramp_evidence} days to a first win; the plan assumes {ramp_factor} of that",
            )
        )

    # hires: requisitions and their historical slip
    reqs = rd.sql(
        "SELECT r.req_id, r.team, r.role, r.planned_start, r.status_at_t, r.person_id FROM {} r",
        "requisition",
    )
    start_of = {pid: st for pid, _, _, _, st, _, _ in people}
    slips = [
        (start_of[pid] - planned).days
        for _, _, _, planned, status, pid in reqs
        if status == "filled" and pid in start_of
    ]
    slip_evidence = sum(slips) / len(slips) if slips else None
    flat("provisional_hire_slip_days", {"role": "AE"}, 0, "days", AUTHORS["leadership"])
    if slip_evidence is not None and slip_evidence >= 7:
        optimisms.append(
            _opt(
                "hires_start_on_planned_dates",
                "provisional_hire_slip_days",
                {"role": "AE"},
                "days",
                slip_evidence,
                0,
                f"{len(slips)} earlier hires started {slip_evidence:.0f} days late on average; the plan assumes none",
            )
        )
    employed = [
        (role, seg, st)
        for _, role, _, seg, st, en, _ in people
        if st <= plan_date and (en is None or en > plan_date)
    ]
    hires: list[
        tuple[str, str | None, date, str]
    ] = []  # (role, segment, start, source of the requisition)
    for rid, team, role, planned, status, _ in reqs:
        if status == "open":
            hires.append(
                (
                    role,
                    ae_seg.get(team),
                    max(planned, plan_date + timedelta(days=1)),
                    rid,
                )
            )
    added = []
    for s in SEGMENTS:
        r = rng("added_ae", s)
        if r.random() < 0.5:
            start = date(plan_fy, int(r.integers(4, 10)), 1)
            hires.append(("AE", s, start, f"PLAN-AE-{s}"))
            added.append(
                {"role": "AE", "segment": s, "planned_start": start.isoformat()}
            )
    r = rng("added_bdr")
    if r.random() < 0.5:
        start = date(plan_fy, int(r.integers(4, 10)), 1)
        hires.append(("BDR", None, start, "PLAN-BDR"))
        added.append(
            {"role": "BDR", "segment": None, "planned_start": start.isoformat()}
        )
    heads, ramped_heads = {}, {}
    ramp_td = timedelta(days=ramp_plan)
    for m in months:
        for role, seg in [("AE", s) for s in SEGMENTS] + [("BDR", None)]:
            n = sum(
                1 for r_, sg, _ in employed if r_ == role and (seg is None or sg == seg)
            )
            n += sum(
                1
                for r_, sg, st, _ in hires
                if r_ == role and (seg is None or sg == seg) and st <= m
            )
            nr = sum(
                1
                for r_, sg, st in employed
                if r_ == role and (seg is None or sg == seg) and st + ramp_td <= m
            )
            nr += sum(
                1
                for r_, sg, st, _ in hires
                if r_ == role and (seg is None or sg == seg) and st + ramp_td <= m
            )
            lane = {"role": role} | ({"segment": seg} if seg else {})
            heads[role, seg, m], ramped_heads[role, seg, m] = n, nr
            put(
                "provisional_planned_heads",
                lane,
                m,
                n,
                "count",
                "input",
                AUTHORS["leadership"],
            )
            put(
                "provisional_planned_ramped_heads",
                lane,
                m,
                nr,
                "count",
                "check",
                AUTHORS["check"],
            )

    # carrying capacity: the plan's view of how many deals a rep can work
    cap_evidence, plan_cap = {}, {}
    month_ends = [
        min(
            date(m.year + (m.month == 12), m.month % 12 + 1, 1) - timedelta(days=1),
            plan_date,
        )
        for m in pre_months
    ]
    for end in month_ends:
        pipe = rd.metric("open_pipeline_deals", ["segment"], None, end)
        for s in SEGMENTS:
            n = _val(pipe.get((s,)))
            ramped = sum(
                1
                for r_, sg, st in employed_at(people, end)
                if r_ == "AE" and sg == s and st + timedelta(days=tenure_floor) <= end
            )
            if n is not None and ramped:
                cap_evidence.setdefault(s, []).append(n / ramped)
    cap_factor = round(float(rng("capacity").uniform(1.05, 1.15)), 2)
    for s, series in cap_evidence.items():
        top = sorted(series, reverse=True)[:3]
        evidence = sum(top) / len(top)
        if int(_round_to(evidence * cap_factor, 1)) < 1:
            continue
        plan_cap[s] = int(_round_to(evidence * cap_factor, 1))
        flat(
            "provisional_carrying_capacity_per_ae",
            {"segment": s},
            plan_cap[s],
            "count",
            AUTHORS["leadership"],
        )
        optimisms.append(
            _opt(
                "carrying_capacity_above_the_observed_peak",
                "provisional_carrying_capacity_per_ae",
                {"segment": s},
                "count",
                evidence,
                plan_cap[s],
                f"the plan assumes {cap_factor}x the busiest months' open deals per ramped AE",
            )
        )

    # ---- the plan's own volumes, moving left from the target ----------------------------------------
    sources = list(GROUP_OF)
    avg_deal = {
        s: sum(
            mix[s, src] * plan_deal[s, GROUP_OF[src]]
            for src in sources
            if (s, GROUP_OF[src]) in plan_deal
        )
        for s in SEGMENTS
    }
    wins = {}  # (segment, source, month index) -> wins needed
    opps_rate = {}  # (segment, month index) -> opportunities per month in flight terms
    for s in SEGMENTS:
        if not avg_deal[s]:
            continue
        for i, m in enumerate(months):
            w_total = target[s][i] / avg_deal[s]
            put(
                "won_deals",
                {"segment": s},
                m,
                round(w_total, 4),
                "count",
                "check",
                AUTHORS["check"],
            )
            for src in sources:
                g = GROUP_OF[src]
                if (s, g) in plan_win and mix[s, src]:
                    wins[s, src, i] = w_total * mix[s, src]
    opps_needed = {}  # (segment, source, creation month date) -> opportunities
    for (s, src, i), w in sorted(wins.items()):
        g = GROUP_OF[src]
        lag = round(plan_cycle.get((s, g), 0) / 30.4375)
        created = _shift_month(months[i], -lag)
        opps_needed[s, src, created] = w / plan_win[s, g]
        opps_rate[s, i] = opps_rate.get((s, i), 0.0) + w / plan_win[s, g]
    by_group = {}
    for (s, src, created), v in opps_needed.items():
        by_group[s, GROUP_OF[src], created] = (
            by_group.get((s, GROUP_OF[src], created), 0.0) + v
        )
    for (s, g, created), v in sorted(by_group.items()):
        put(
            "opportunities_created",
            {"segment": s, "source.group": g},
            created,
            round(v, 4),
            "count",
            "check",
            AUTHORS["check"],
        )
    mqls_needed = {}
    for src in MARKETING:
        if src not in plan_rate:
            continue
        members = [
            p
            for p in programs
            if program_source(ptype[p]) == src and program_mqls.get(p)
        ]
        total = sum(program_mqls[p] for p in members)
        shift = round(plan_lag.get(src, 0) / 30.4375)
        for (s, source, created), v in opps_needed.items():
            if source != src:
                continue
            at = _shift_month(created, -shift)
            for p in members:
                mqls_needed[p, at] = (
                    mqls_needed.get((p, at), 0.0)
                    + v / plan_rate[src] * program_mqls[p] / total
                )
    for (p, at), v in sorted(mqls_needed.items()):
        put("mqls", {"program": p}, at, round(v, 4), "count", "check", AUTHORS["check"])
    required = {}
    for s in SEGMENTS:
        if s not in plan_cap:
            continue
        for i, m in enumerate(months):
            in_flight = sum(
                wins[s, src, i]
                / plan_win[s, GROUP_OF[src]]
                * plan_cycle.get((s, GROUP_OF[src]), 0)
                / 30.4375
                for src in sources
                if (s, src, i) in wins
            )
            required["AE", s, i] = in_flight / plan_cap[s]
            put(
                "provisional_required_heads",
                {"role": "AE", "segment": s},
                m,
                round(required["AE", s, i], 4),
                "count",
                "check",
                AUTHORS["check"],
            )
    for i, m in enumerate(months):
        need = sum(
            wins.get((s, "BDR Outbound", i), 0.0) / plan_win[s, "Sales"] / bdr_rate[s]
            for s in SEGMENTS
            if s in bdr_rate and (s, "Sales") in plan_win
        )
        required["BDR", None, i] = need
        put(
            "provisional_required_heads",
            {"role": "BDR"},
            m,
            round(need, 4),
            "count",
            "check",
            AUTHORS["check"],
        )

    # ---- the file and its notes ---------------------------------------------------------------------
    seen = set()
    for line in lines:
        key = (
            line["plan_version"],
            line["metric"],
            line["lane"],
            line["period"],
            line["role"],
        )
        assert key not in seen, key
        seen.add(key)
    lines.sort(key=lambda d: (d["role"], d["metric"], d["lane"], d["period"]))
    facts.update(
        avg_deal=avg_deal,
        win=plan_win,
        deal=plan_deal,
        cycle=plan_cycle,
        mix=mix,
        rate=plan_rate,
        capacity=plan_cap,
        ramp_days=ramp_plan,
        programs=sorted(plan_cost),
        required=required,
        heads=heads,
        ramped_heads=ramped_heads,
        months=[m.isoformat() for m in months],
        wins=wins,
        opps=opps_needed,
        mqls=mqls_needed,
        stepped_program=stepped,
        growth=growth,
        bdr_rate=bdr_rate,
        ae_self_rate=ae_self_rate,
        plan_spend=plan_spend,
        plan_cost=plan_cost,
        target=target,
    )
    manifest = {
        "plan_version": version,
        "plan_date": plan_date.isoformat(),
        "growth_ambition_pct": ambition_pct,
        "last_fiscal_year_actual_cents": last_actual,
        "target_cents": target_total,
        "provisional_metrics": sorted(PROVISIONAL),
        "added_requisitions": added,
        "optimisms": optimisms,
        "lines": len(lines),
    }
    return PlanBuild(lines, optimisms, manifest, summary_text(facts), facts)


def employed_at(people, day: date):
    return [
        (role, seg, st)
        for _, role, _, seg, st, en, _ in people
        if st <= day and (en is None or en > day)
    ]


def _shift_month(first: date, by: int) -> date:
    y, m = divmod(first.year * 12 + first.month - 1 + by, 12)
    return date(y, m + 1, 1)


def _opt(name, metric, lane, unit, evidence, plan, why) -> dict:
    lane_text = lane_key(lane) if isinstance(lane, dict) else lane
    return {
        "optimism": name,
        "metric": metric,
        "lane": lane_text,
        "unit": unit,
        "evidence_value": evidence,
        "plan_value": plan,
        "size": plan - evidence,
        "why": why,
    }


def summary_text(f: dict) -> str:
    """The walk, as the planning session would show it."""
    d = lambda c: f"${c / 100:,.0f}"
    out = [
        f"# Plan {f['version']} (fictional company), frozen {f['plan_date']}",
        "",
        "## 1. The number",
        f"Last fiscal year booked {d(f['last_fy_actual_cents'])} as of the plan date. The ambition is plus {f['ambition_pct']} percent, so the target is **{d(f['target_cents'])}**.",
        "",
        "| Segment | Last year | Target | Planned avg ramped AEs | Per rep |",
        "|---|---|---|---|---|",
    ]
    for s, t in f["segment_target_cents"].items():
        ramped = [
            f["ramped_heads"].get(("AE", s, date.fromisoformat(m)), 0)
            for m in f["months"]
        ]
        avg = sum(ramped) / len(ramped) if ramped else 0
        out.append(
            f"| {s} | {d(f['segment_actual_cents'][s])} | {d(t)} | {avg:.1f} | {d(t / avg) if avg else 'n/a'} |"
        )
    out += [
        "",
        "## 2. Wins, opportunities and MQLs the plan needs",
        "",
        "| Segment | Avg deal | Wins needed | Opportunities needed (by creation) |",
        "|---|---|---|---|",
    ]
    for s in SEGMENTS:
        w = sum(v for (sg, _, _), v in f["wins"].items() if sg == s)
        o = sum(v for (sg, _, _), v in f["opps"].items() if sg == s)
        out.append(f"| {s} | {d(f['avg_deal'].get(s, 0))} | {w:.1f} | {o:.1f} |")
    out += [
        "",
        "By source group and segment (win rate / deal size / cycle days the plan assumes):",
        "",
    ]
    for (s, g), w in sorted(f["win"].items()):
        out.append(
            f"- {s} / {g}: win rate {w:.2f}, deal {d(f['deal'].get((s, g), 0))}, cycle {f['cycle'].get((s, g), 'n/a')} days"
        )
    out += ["", "MQLs needed by program (plan year total) against planned spend:", ""]
    for p in f["programs"]:
        need = sum(v for (pp, _), v in f["mqls"].items() if pp == p)
        spend = sum(v for (pp, _), v in f["plan_spend"].items() if pp == p)
        out.append(
            f"- {p}: {need:,.0f} MQLs needed; planned spend {d(spend)} at {d(f['plan_cost'][p])} per MQL"
        )
    out += [
        "",
        "## 3. Heads and capacity",
        "",
        f"Assumed ramp {f['ramp_days']} days; planned hires start on their planned dates.",
        "",
    ]
    for s in SEGMENTS:
        if ("AE", s, 0) in f["required"]:
            need = max(f["required"]["AE", s, i] for i in range(12))
            have = max(
                f["ramped_heads"].get(("AE", s, date.fromisoformat(m)), 0)
                for m in f["months"]
            )
            out.append(
                f"- {s}: up to {need:.1f} ramped AEs needed at {f['capacity'].get(s)} open deals each; plan has {have}"
            )
    return "\n".join(out) + "\n"


def write_plan_files(
    out: Path, extract_dates: list[date], plan_date: date, lines: list[dict]
) -> None:
    """The plan file in every extract at or after the plan date: the same bytes each time (it is frozen)."""
    from ..contract.manifest import build_manifest, write_manifest
    from .records import extract_folder

    text = "".join(json.dumps(line) + "\n" for line in lines)
    for when in extract_dates:
        if when < plan_date:
            continue
        folder = extract_folder(out, when) / "plan_file"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "plan_lines.jsonl").write_text(text)
        stamp = datetime(when.year, when.month, when.day, 23, tzinfo=UTC)
        write_manifest(folder, build_manifest(folder, "plan_file", stamp))


def plan_extract_folders(
    out: Path, extract_dates: list[date], plan_date: date
) -> list[Path]:
    """Every system folder of the extracts at or before the plan date (never the plan file itself)."""
    from .records import extract_folder

    return sorted(
        p
        for when in extract_dates
        if when <= plan_date
        for p in extract_folder(out, when).iterdir()
        if p.is_dir() and p.name != "plan_file"
    )
