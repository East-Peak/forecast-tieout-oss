"""Tie-out, solve and gap bridge over many generated development companies, as a plain report.

    python -m engine.harness.scripts.planning_report --variants demand_limited --seeds 1 2 3 \\
        --workers 4 --workdir <folder> [--out report.json] [--keep]

For each (variant, seed): the plan tie-out at the plan date, the required-demand solve for the plan's
fiscal-year bookings target, and the gap bridge at mid-year. Dollars are whole dollars. A company that
raises is recorded with its traceback and the run goes on; the exit status is then 1. Each company's
generated folder is deleted as soon as its numbers are computed unless `--keep`. Seeds 101 to 120 are
held out and refused."""

import sys
from collections import Counter, defaultdict

from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.solve import solve_required_demand
from engine.harness.planning.tieout import tie_out
from engine.harness.scripts import report_common as rc

TOP_ITEMS = 5
ENTERPRISE = "Enterprise"


def _removal(item) -> int:
    return item.removal_dollars.cents or 0


def tie_block(tie) -> dict:
    top = set(tie.top_lanes)
    evidence = tie.evidence_implied_cents or {}
    by_lane = {
        b.lane: {
            "target": rc.dollars(b.target_cents),
            "implied_plan": rc.dollars(b.implied_cents),
            "implied_evidence": rc.dollars(evidence.get(b.lane, 0)),
        }
        for b in tie.by_lane
        if b.lane in top
    }
    return {
        "as_of": tie.as_of,
        "fiscal_year": tie.fiscal_year,
        "target": rc.dollars(tie.target_cents),
        "implied_plan": rc.dollars(tie.implied_cents),
        "implied_evidence": sum(v["implied_evidence"] for v in by_lane.values()),
        "by_lane": by_lane,
        "inputs": {
            "used": len(tie.used),
            "unused": len(tie.unused),
            "not_stated": len(tie.not_stated),
            "unused_reasons": dict(Counter(u.reason for u in tie.unused)),
        },
    }


def solve_block(solve) -> dict:
    last = None
    need = solve.required
    if need is not None and need.marginal is not None:
        positive = [m for m, x in zip(need.months, need.marginal) if x > 0]
        last = positive[-1] if positive else None
    return {
        "status": solve.status,
        "reason": solve.reason,
        "target": round(solve.target),
        "s": solve.s,
        "forecast": round(solve.forecast_bookings),
        "floor": round(solve.floor),
        "upper_bound": None
        if solve.upper_bound is None or solve.upper_bound == float("inf")
        else round(solve.upper_bound),
        "binding": {b.team: list(b.months) for b in solve.binding},
        "beyond_base_load": [x.team for x in solve.load if x.beyond_base_load],
        "last_month_marginal_positive": last,
    }


def bridge_block(b) -> dict:
    def parts(x) -> dict:
        return {
            "A": rc.dollars(x.target_cents),
            "B": rc.dollars(x.freeze_implied_cents),
            "C0": rc.dollars(x.freeze_evidence_from_today_cents),
            "C": rc.dollars(x.plan_from_today_cents),
            "D": rc.dollars(x.forecast_cents),
            "plan_never_tied": rc.dollars(x.plan_never_tied),
            "state_against_phasing": rc.dollars(x.state_against_phasing),
            "evidence_refresh": rc.dollars(x.evidence_refresh_of_unstated_inputs),
            "assumptions_not_holding": rc.dollars(x.assumptions_not_holding),
        }

    def dollars_of(what):
        return None if what.cents is None else rc.dollars(what.cents)

    ranked = sorted(b.items, key=lambda i: -abs(_removal(i)))[:TOP_ITEMS]
    total = b.total
    failed = [
        f"{i.name} [{i.lane}]: {i.left} != {i.right}"
        for i in b.reconciles()
        if not i.holds
    ]
    return {
        "as_of": b.as_of,
        "total": parts(total),
        "by_lane": {x.lane: parts(x) for x in b.by_lane},
        "top_items": [
            {
                "metric": i.metric,
                "plan_lane": i.plan_lane,
                "plan_value": i.plan_value,
                "evidence_value": i.evidence_value,
                "removal_dollars": dollars_of(i.removal_dollars),
                "add_back_dollars": dollars_of(i.add_back_dollars),
            }
            for i in ranked
        ],
        "unattributed_removal": {k: rc.dollars(v) for k, v in b.unattributed},
        "unattributed_add_back": {k: rc.dollars(v) for k, v in b.add_back_unattributed},
        "reconciles": not failed,
        "failed_identities": failed,
        "comparable": {x.lane: x.comparable for x in b.by_lane},
        "not_comparable": {
            x.lane: x.not_comparable for x in b.by_lane if not x.comparable
        },
        "fallback_fill_by_run": {
            r: rc.dollars(c) for r, c in total.fallback_fill_cents
        },
    }


def analyze(root, variant, seed) -> dict:
    freeze = rc.build_state(root, rc.PLAN_DATE)
    plan = rc.read_plan(root)
    tie = tie_out(
        freeze.snapshot, freeze.deals, freeze.roster, plan, freeze.evidence,
        rc.PLAN_DATE, evidence_run=True,
    )  # fmt: skip
    solve = solve_required_demand(
        freeze.snapshot, freeze.deals, freeze.roster, freeze.evidence, rc.PLAN_DATE,
        tie.target_cents, ForecastOptions(), fiscal_year=rc.FISCAL_YEAR,
    )  # fmt: skip
    out = {"tieout": tie_block(tie), "solve": solve_block(solve)}
    del tie, solve
    mid = rc.build_state(root, rc.MID_YEAR)
    out["bridge"] = bridge_block(
        gap_bridge(freeze, mid, plan, rc.MID_YEAR, ForecastOptions())
    )
    return out


# ---- the report ----------------------------------------------------------------------------------


def _m(x) -> str:
    return "n/a" if x is None else f"{x:,}"


def render_company(c: dict) -> str:
    t, s, b = c["tieout"], c["solve"], c["bridge"]
    lines = [f"\n=== {c['variant']} seed {c['seed']} ==="]
    lines.append(
        f"tie-out at {t['as_of']}, FY{t['fiscal_year']}: target ${_m(t['target'])}, implied by plan inputs "
        f"${_m(t['implied_plan'])}, by evidence ${_m(t['implied_evidence'])}"
    )
    for lane, v in t["by_lane"].items():
        lines.append(
            f"  {lane:<22} target {_m(v['target']):>14}  plan {_m(v['implied_plan']):>14}  evidence {_m(v['implied_evidence']):>14}"
        )
    i = t["inputs"]
    lines.append(
        f"  plan input series: {i['used']} used, {i['unused']} unused, {i['not_stated']} not stated"
    )
    for reason, n in sorted(i["unused_reasons"].items(), key=lambda kv: -kv[1]):
        lines.append(f"    unused x{n}: {reason}")
    bound = "none" if s["upper_bound"] is None else "$" + _m(s["upper_bound"])
    scale = "n/a" if s["s"] is None else f"{s['s']:.3f}"
    lines.append(
        f"solve for ${_m(s['target'])}: {s['status']}, s {scale}, forecast ${_m(s['forecast'])}, "
        f"floor ${_m(s['floor'])}, upper bound {bound}"
    )
    lines.append(
        f"  binding teams: {', '.join(f'{k} ({len(v)} months)' for k, v in s['binding'].items()) or 'none'}; "
        f"load beyond the forecast's: {', '.join(s['beyond_base_load']) or 'none'}; "
        f"last month with positive marginal bookings per arrival: {s['last_month_marginal_positive'] or 'n/a'}"
    )
    lines.append(f"gap bridge at {b['as_of']} (A target, B plan at freeze, C0, C, D):")
    for name, v in (*b["by_lane"].items(), ("TOTAL", b["total"])):
        lines.append(
            f"  {name:<22} A {_m(v['A']):>13} B {_m(v['B']):>13} C0 {_m(v['C0']):>13} C {_m(v['C']):>13} D {_m(v['D']):>13}"
        )
        lines.append(
            f"  {'':<22} never tied {_m(v['plan_never_tied'])}, state vs phasing {_m(v['state_against_phasing'])}, "
            f"evidence refresh {_m(v['evidence_refresh'])}, assumptions not holding {_m(v['assumptions_not_holding'])}"
        )
    lines.append("  top items by removal dollars:")
    for it in b["top_items"]:
        lines.append(
            f"    {it['metric']} on {it['plan_lane'] or '*'}: plan {it['plan_value']:,.4g}, evidence "
            f"{'n/a' if it['evidence_value'] is None else format(it['evidence_value'], ',.4g')}, "
            f"removal ${_m(it['removal_dollars'])}, add-back ${_m(it['add_back_dollars'])}"
        )
    lines.append(
        f"  unattributed: removal {_m(sum(b['unattributed_removal'].values()))}, add-back {_m(sum(b['unattributed_add_back'].values()))}"
    )
    lines.append(
        "  identities: "
        + (
            "all hold"
            if b["reconciles"]
            else "FAIL " + "; ".join(b["failed_identities"])
        )
    )
    lines.append(
        f"  comparable: {', '.join(f'{k}={v}' for k, v in b['comparable'].items())}; fallback-fill dollars by run: "
        + (
            ", ".join(f"{r} {_m(v)}" for r, v in b["fallback_fill_by_run"].items())
            or "none"
        )
    )
    return "\n".join(lines)


def summarize(companies: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for variant in dict.fromkeys(c["variant"] for c in companies):
        mine = [c for c in companies if c["variant"] == variant]
        over = [
            lane["target"] - lane["implied_plan"]
            for c in mine
            for name, lane in c["tieout"]["by_lane"].items()
            if ENTERPRISE in name
        ]
        positive = [x for x in over if x > 0]
        parts: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        for c in mine:
            for lane, v in (
                *c["bridge"]["by_lane"].items(),
                ("TOTAL", c["bridge"]["total"]),
            ):
                for part, x in v.items():
                    parts[lane][part].append(x)
        largest = Counter(
            c["bridge"]["top_items"][0]["metric"]
            for c in mine
            if c["bridge"]["top_items"]
        )
        out[variant] = {
            "companies": len(mine),
            "enterprise_target_exceeds_plan_implied": len(positive),
            "enterprise_mean_excess": sum(over) / len(over) if over else None,
            "solve_status": dict(Counter(c["solve"]["status"] for c in mine)),
            "bridge_mean_by_lane": {
                lane: {p: sum(xs) / len(xs) for p, xs in v.items()}
                for lane, v in parts.items()
            },
            "largest_item_metric": dict(largest.most_common()),
            "failed_identities": {
                str(c["seed"]): c["bridge"]["failed_identities"]
                for c in mine
                if not c["bridge"]["reconciles"]
            },
        }
    return out


def render_summary(summary: dict) -> str:
    lines = ["\n=== SUMMARY across seeds ==="]
    for variant, s in summary.items():
        lines.append(f"\n{variant} ({s['companies']} companies)")
        mean = s["enterprise_mean_excess"]
        lines.append(
            f"  Enterprise target above its plan-implied value in {s['enterprise_target_exceeds_plan_implied']} "
            f"of {s['companies']}; mean target less plan-implied ${'n/a' if mean is None else format(round(mean), ',')}"
        )
        lines.append(f"  solve status: {s['solve_status']}")
        lines.append("  mean of each bridge part by segment ($):")
        for lane, v in s["bridge_mean_by_lane"].items():
            lines.append(
                f"    {lane:<22} "
                + "  ".join(
                    f"{p} {round(x):,}"
                    for p, x in v.items()
                    if p in ("A", "B", "C0", "C", "D")
                )
            )
        lines.append(f"  largest item by metric: {s['largest_item_metric']}")
        if s["failed_identities"]:
            lines.append("  !!! IDENTITIES FAILED !!!")
            for seed, fails in s["failed_identities"].items():
                lines.append(f"  !!! seed {seed}: {'; '.join(fails)}")
    return "\n".join(lines)


def render(companies: list[dict]) -> str:
    text = "\n".join(render_company(c) for c in companies)
    return (
        text + "\n" + render_summary(summarize(companies))
        if companies
        else "no companies"
    )


def main(argv=None) -> int:
    return rc.drive(
        __doc__.split("\n")[0], argv, analyze, render, summarize, name="planning_report"
    )


if __name__ == "__main__":
    sys.exit(main())
