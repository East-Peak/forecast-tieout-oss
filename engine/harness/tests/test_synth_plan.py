"""The plan writer: a frozen plan stated on the plan date from the evidence of that date alone."""

import ast
import json
from datetime import date
from fractions import Fraction
from functools import cache
from pathlib import Path

import pytest

from engine.harness.catalog import load_catalog
from engine.harness.contract.keys import parse_lane_key
from engine.harness.contract.manifest import validate_extract
from engine.harness.evidence import load
from engine.harness.query import query
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.people import day_of
from engine.harness.synth.plan import (
    GROUP_OF,
    PLANNED_GROUPS,
    PROVISIONAL,
    build_plan,
    plan_extract_folders,
    split_exact,
)
from engine.harness.synth.records import extract_folder
from engine.harness.tests.generated_support import generated_dir
from engine.harness.tests.test_query_support import CATALOG_PATH

PLAN_DATE = date(2025, 1, 24)
DATES = [date(2024, 12, 31), PLAN_DATE, date(2025, 3, 31), date(2025, 6, 30)]
END = date(2025, 6, 30)
LAST_FY = (date(2024, 2, 1), date(2025, 1, 31))
SEGMENTS = ("SMB", "Mid-Market", "Enterprise")
MONTHS = [f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}-01" for m in range(2, 14)]


def params(variant="capacity_constrained"):
    return CompanyParams.for_variant(variant, end=END)


@cache
def company(variant="capacity_constrained", seed=1, replicate=0):
    fork = day_of(PLAN_DATE) + 1 if replicate else None
    return generated_dir(
        params(variant), seed, DATES, replicate=replicate, fork_day=fork
    )


def plan_lines(out: Path, when: date = PLAN_DATE) -> list[dict]:
    path = extract_folder(out, when) / "plan_file" / "plan_lines.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


def manifest(out):
    return json.loads((out / "truth" / "manifest.json").read_text())


def lines_of(lines, metric, role=None):
    return [
        x
        for x in lines
        if x["metric"] == metric and (role is None or x["role"] == role)
    ]


def series(lines, metric, lane):
    return {
        x["period"]: x["value"]
        for x in lines
        if x["metric"] == metric and x["lane"] == lane
    }


@cache
def evidence(out_name: str):
    out = Path(out_name)
    return load(plan_extract_folders(out, DATES, PLAN_DATE)), load_catalog(CATALOG_PATH)


def ask(out, metric, group_by, window=LAST_FY):
    store, cat = evidence(str(out))
    cells = query(
        store,
        cat,
        metric,
        list(group_by),
        None,
        window,
        PLAN_DATE,
        mode="contemporaneous",
    )
    return {c.key: c for c in cells}


def test_the_plan_file_validates_and_exists_only_from_the_plan_date():
    out = company()
    for when in DATES:
        folder = extract_folder(out, when) / "plan_file"
        assert folder.exists() == (when >= PLAN_DATE), when
        if folder.exists():
            assert validate_extract(folder) == []
            listed = json.loads((folder / "manifest.json").read_text())["objects"]
            # the plan itself, and the quota objects recorded beside it (the sales-org extension)
            assert set(listed) == {
                "plan_lines",
                "QuotaSeat",
                "QuotaPlan",
                "QuotaAssignment",
            }


def test_the_plan_is_frozen_the_same_bytes_in_every_later_extract():
    out = company()
    files = [
        (extract_folder(out, d) / "plan_file" / "plan_lines.jsonl").read_bytes()
        for d in DATES
        if d >= PLAN_DATE
    ]
    assert len(files) == 3 and len(set(files)) == 1 and len(files[0]) > 50_000


def test_every_line_has_a_known_metric_a_valid_lane_a_month_start_and_the_declared_roles():
    out = company()
    lines = plan_lines(out)
    cat = load_catalog(CATALOG_PATH)
    known = {m.id for m in cat.metrics}
    provisional = {x["metric"] for x in lines} - known
    assert provisional and provisional <= set(PROVISIONAL)
    assert set(manifest(out)["plan"]["provisional_metrics"]) == set(PROVISIONAL)
    for x in lines:
        parse_lane_key(x["lane"])
        assert x["period"].endswith("-01") and x["plan_version"] == "FY25-v1"
        assert (
            x["role"] in ("input", "target", "check")
            and x["recorded_at"] <= "2025-01-24T23:00:00Z"
        )
        assert x["unit"] == (
            PROVISIONAL[x["metric"]][0]
            if x["metric"] in PROVISIONAL
            else cat.metric(x["metric"]).unit
        )
    targets = [x for x in lines if x["role"] == "target"]
    assert {x["metric"] for x in targets} == {"bookings"}
    assert {x["lane"] for x in targets} == {f"segment={s}" for s in SEGMENTS}
    assert sorted({x["period"] for x in targets}) == MONTHS
    inputs = {x["metric"]: x for x in lines if x["role"] == "input"}
    for metric in ("win_rate", "average_deal", "sales_cycle_median"):
        lanes = {x["lane"] for x in lines_of(lines, metric, "input")}
        assert lanes and all(
            set(parse_lane_key(ln)) == {"segment", "source.group"} for ln in lanes
        ), metric
    for metric in ("provisional_spend", "provisional_cost_per_mql"):
        assert all(
            set(parse_lane_key(x["lane"])) == {"program"}
            for x in lines_of(lines, metric, "input")
        )
    for metric in (
        "provisional_planned_heads",
        "provisional_ramp_days",
        "provisional_hire_slip_days",
        "provisional_carrying_capacity_per_ae",
        "provisional_bdr_opps_per_ramped_month",
        "provisional_ae_self_sourced_per_ramped_month",
        "mql_to_opportunity",
    ):
        assert metric in inputs, metric
    checks = {x["metric"] for x in lines if x["role"] == "check"}
    assert {
        "won_deals",
        "opportunities_created",
        "mqls",
        "provisional_required_heads",
    } <= checks


def exact_split(total, weights):
    scale = sum(weights)
    exact = [Fraction(total * w, scale) for w in weights]
    out = [int(e) for e in exact]
    order = sorted(range(len(out)), key=lambda i: (-(exact[i] - out[i]), i))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def test_the_target_is_last_years_actual_times_the_recorded_ambition_split_exactly_in_cents():
    out = company()
    lines, plan = plan_lines(out), manifest(out)["plan"]
    by_seg = ask(out, "bookings", ["segment"])
    seg_actual = [int(by_seg[(s,)].value) for s in SEGMENTS]
    assert plan["last_fiscal_year_actual_cents"] == sum(seg_actual)
    pct = plan["growth_ambition_pct"]
    assert 10 <= pct <= 25
    expected_total = (sum(seg_actual) * (100 + pct) + 50) // 100
    targets = [x for x in lines if x["role"] == "target"]
    assert all(isinstance(x["value"], int) for x in targets)
    assert sum(x["value"] for x in targets) == expected_total == plan["target_cents"]
    seg_totals = exact_split(expected_total, seg_actual)
    by_month = ask(out, "won_deals", ["month"])
    weights = [
        int(by_month[(m[:7],)].value)
        for m in [f"{2024 + (n > 12)}-{(n - 1) % 12 + 1:02d}-01" for n in range(2, 14)]
    ]
    for s, total in zip(SEGMENTS, seg_totals, strict=True):
        got = series(targets, "bookings", f"segment={s}")
        assert [got[m] for m in MONTHS] == exact_split(total, weights)
        assert split_exact(total, weights) == exact_split(total, weights)


def test_the_check_volumes_follow_from_the_inputs_by_the_documented_arithmetic():
    lines = plan_lines(company())
    inputs = [x for x in lines if x["role"] == "input"]

    def one(metric, lane):
        return series(inputs, metric, lane)[MONTHS[0]]

    target = {s: series(lines, "bookings", f"segment={s}") for s in SEGMENTS}
    mix = {
        (s, src): one("provisional_source_mix", f"segment={s};source={src}")
        for s in SEGMENTS
        for src in GROUP_OF
    }
    for s in SEGMENTS:
        deal = {
            g: one("average_deal", f"segment={s};source.group={g}")
            for g in PLANNED_GROUPS
        }
        avg = sum(mix[s, src] * deal[GROUP_OF[src]] for src in GROUP_OF)
        wins = series(lines, "won_deals", f"segment={s}")
        for m in MONTHS:
            assert wins[m] == pytest.approx(target[s][m] / avg, abs=1e-3)
        # opportunities by creation month and source group: wins by source over the win rate, lagged by the cycle
        for g in PLANNED_GROUPS:
            lane = f"segment={s};source.group={g}"
            rate, cycle = one("win_rate", lane), one("sales_cycle_median", lane)
            lag = round(cycle / 30.4375)
            expect = {}
            for m in MONTHS:
                y, mo = divmod(int(m[:4]) * 12 + int(m[5:7]) - 1 - lag, 12)
                key = f"{y}-{mo + 1:02d}-01"
                expect[key] = sum(
                    wins[m] * mix[s, src] / rate
                    for src in GROUP_OF
                    if GROUP_OF[src] == g
                )
            got = series(lines, "opportunities_created", lane)
            assert got.keys() == expect.keys()
            for k in got:
                assert got[k] == pytest.approx(expect[k], abs=1e-3)
        capacity = one("provisional_carrying_capacity_per_ae", f"segment={s}")
        need = series(lines, "provisional_required_heads", f"role=AE;segment={s}")
        for i, m in enumerate(MONTHS):
            in_flight = sum(
                wins[m]
                * mix[s, src]
                / one("win_rate", f"segment={s};source.group={GROUP_OF[src]}")
                * one("sales_cycle_median", f"segment={s};source.group={GROUP_OF[src]}")
                / 30.4375
                for src in GROUP_OF
            )
            assert need[m] == pytest.approx(in_flight / capacity, abs=1e-3), (s, i)
    # MQLs needed, by program, are the marketing sources' opportunities over the assumed rate
    mqls = {}
    for x in lines_of(lines, "mqls", "check"):
        mqls[x["period"]] = mqls.get(x["period"], 0) + x["value"]
    rates = {
        src: one("mql_to_opportunity", f"source={src}")
        for src in ("Paid", "Events", "Inbound", "ABM")
    }
    expect = {}
    for s in SEGMENTS:
        wins = series(lines, "won_deals", f"segment={s}")
        for src, rate in rates.items():
            if not mix[s, src]:
                continue
            g = GROUP_OF[src]
            lane = f"segment={s};source.group={g}"
            lag = round(one("sales_cycle_median", lane) / 30.4375)
            win = one("win_rate", lane)
            for m in MONTHS:
                y, mo = divmod(int(m[:4]) * 12 + int(m[5:7]) - 1 - lag, 12)
                # the MQL lead time is the assumed MQL-to-opportunity lag in whole months
                mlag = round(one("mql_to_opportunity_lag", f"source={src}") / 30.4375)
                y2, mo2 = divmod(y * 12 + mo - mlag, 12)
                key = f"{y2}-{mo2 + 1:02d}-01"
                expect[key] = expect.get(key, 0) + wins[m] * mix[s, src] / win / rate
    assert mqls.keys() == expect.keys()
    for k, value in mqls.items():
        assert value == pytest.approx(expect[k], rel=1e-3)


def test_the_plan_does_not_depend_on_anything_recorded_after_the_plan_date():
    base, other = company(), company(replicate=1)
    assert (
        extract_folder(base, DATES[-1]) / "salesforce" / "Opportunity.jsonl"
    ).read_bytes() != (
        extract_folder(other, DATES[-1]) / "salesforce" / "Opportunity.jsonl"
    ).read_bytes()  # the futures really differ
    for when in DATES[1:]:
        a = (extract_folder(base, when) / "plan_file" / "plan_lines.jsonl").read_bytes()
        b = (
            extract_folder(other, when) / "plan_file" / "plan_lines.jsonl"
        ).read_bytes()
        assert a == b, when
    assert manifest(base)["plan"] == manifest(other)["plan"]
    # and it is a function of the extracts at or before the plan date alone
    folders = plan_extract_folders(base, DATES, PLAN_DATE)
    assert folders and all(f.parent.name <= f"extract_{PLAN_DATE}" for f in folders)
    assert all(f.name != "plan_file" for f in folders)
    assert build_plan(folders, PLAN_DATE, 1).lines == plan_lines(base)


def test_the_plan_is_seeded_and_the_ambition_varies_with_the_seed():
    first = manifest(company())["plan"]
    assert manifest(company(seed=2))["plan"]["growth_ambition_pct"] != first[
        "growth_ambition_pct"
    ] or (manifest(company(seed=2))["plan"]["optimisms"] != first["optimisms"])
    folders = plan_extract_folders(company(), DATES, PLAN_DATE)
    assert build_plan(folders, PLAN_DATE, 1).manifest == first


def plan_input(lines, metric, lane):
    return series([x for x in lines if x["role"] == "input"], metric, lane)


def test_every_recorded_optimism_is_visible_as_a_difference_from_the_evidence_value():
    out = company()
    lines, plan = plan_lines(out), manifest(out)["plan"]
    found = {o["optimism"] for o in plan["optimisms"]}
    assert {
        "deal_size_includes_the_very_large_deal",
        "win_rate_improvement_continues",
        "hires_start_on_planned_dates",
        "ramp_shorter_than_history",
        "cost_per_mql_flat_while_spend_steps_up",
    } <= found
    for o in plan["optimisms"]:
        assert (
            o["size"] == pytest.approx(o["plan_value"] - o["evidence_value"])
            and o["size"] != 0
        ), o
        got = plan_input(lines, o["metric"], o["lane"])
        if o["metric"] == "provisional_spend":
            assert sum(got.values()) == o["plan_value"]
            assert o["plan_value"] / o["evidence_value"] == pytest.approx(
                o["spend_step_factor"], rel=0.01
            )
            cost = plan_input(lines, "provisional_cost_per_mql", o["lane"])[MONTHS[0]]
            assert (
                cost == o["held_cost_per_mql_cents"]
                and abs(cost - o["evidence_cost_per_mql_cents"]) <= 250
            )
        else:
            assert got[MONTHS[0]] == pytest.approx(o["plan_value"], abs=1e-6), o
        if o["metric"] in ("win_rate", "average_deal"):
            window = tuple(date.fromisoformat(d) for d in o["window"])
            seg_group = tuple(parse_lane_key(o["lane"]).values())
            if o["grain"] == "lane":
                cell = ask(out, o["metric"], ["segment", "source.group"], window)[
                    seg_group
                ]
            else:  # a thin lane: the planner fell back to the segment's own figure
                cell = ask(out, o["metric"], ["segment"], window)[seg_group[:1]]
            assert cell.value == pytest.approx(o["evidence_value"])
    deal = next(o for o in plan["optimisms"] if o["optimism"].startswith("deal_size"))
    assert deal["size"] > 0.15 * deal["evidence_value"]  # includes the very large deal
    slip = next(
        o for o in plan["optimisms"] if o["optimism"] == "hires_start_on_planned_dates"
    )
    raw = [
        json.loads(x)
        for x in (
            extract_folder(out, PLAN_DATE) / "people_system" / "requisitions.jsonl"
        )
        .read_text()
        .splitlines()
    ]
    people = {
        p["person_id"]: p
        for p in map(
            json.loads,
            (extract_folder(out, PLAN_DATE) / "people_system" / "people.jsonl")
            .read_text()
            .splitlines(),
        )
    }
    slips = [
        (
            date.fromisoformat(people[r["person_id"]]["start_date"])
            - date.fromisoformat(r["planned_start"])
        ).days
        for r in raw
        if r["status"] == "filled" and r["closed_date"] <= PLAN_DATE.isoformat()
    ]
    assert slip["evidence_value"] == pytest.approx(sum(slips) / len(slips))
    assert "optimism" not in json.dumps(
        lines
    )  # optimisms live in the truth manifest only
    assert all(o["plan_value"] != o["evidence_value"] for o in plan["optimisms"])


def test_the_summary_walks_the_session_beside_the_truth_manifest_not_in_the_extracts():
    out = company()
    text = (out / "truth" / "plan_summary.md").read_text()
    for heading in (
        "## 1. The number",
        "## 2. Wins, opportunities and MQLs the plan needs",
        "## 3. Heads and capacity",
    ):
        assert heading in text
    assert "per rep" in text.lower() and "ambition" in text
    assert not list((out / "extracts").rglob("plan_summary.md"))


def test_only_the_plan_writer_may_use_the_evidence_the_catalog_or_the_query_layer():
    root = Path(__import__("engine.harness.synth", fromlist=["x"]).__file__).parent
    banned = {"evidence", "catalog", "query", "planning", "tieout_core"}
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [(node.module or "")] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            hit = {part for n in names for part in n.split(".")} & banned
            if path.name in ("plan.py", "cli.py"):
                assert not (hit & {"planning", "tieout_core"}), path.name
            else:
                assert not hit, (path.name, hit)
