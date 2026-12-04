"""The funnel block of the screen document: hand-built inputs for the rules, one real company for the figures."""

import copy
from types import SimpleNamespace

import pytest

from engine.harness.scripts import funnel_data, screen_data
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

YEAR = [f"2025-{m:02d}" for m in range(2, 13)] + ["2026-01"]
TO_DATE = YEAR[:6]
PAID, BDR, UNKNOWN = (
    "segment=Alpha;source=Paid",
    "segment=Alpha;source=BDR Outbound",
    "segment=Alpha;source=Unknown",
)
BETA_PAID = "segment=Beta;source=Paid"
LANES = [PAID, BDR, UNKNOWN, BETA_PAID]
WIN = "segment=Alpha;source.group=Marketing"


def line(metric, lane, value, months=YEAR):
    return [
        SimpleNamespace(metric=metric, lane=lane, period=f"{m}-01", value=value)
        for m in months
    ]


def lane_figures(mqls, opps, wins, cents):
    return {
        "mqls": mqls,
        "opportunities_created": opps,
        "won_deals": wins,
        "bookings": cents,
    }


GROUP = {"Paid": "Marketing", "BDR Outbound": "Sales", "Unknown": "Unknown"}
MEASURED = {  # to date, by model lane: MQLs (None where the lane has no marketing qualification), opportunities, wins, cents
    PAID: (60, 30, 2, 200), BDR: (None, 10, 1, 100), UNKNOWN: (4, 2, 0, 0), BETA_PAID: (40, 20, 2, 200),
}  # fmt: skip


def measured():
    """The query's cells at every level, summed from the lanes: a total over nothing but not-applicable cells has no value."""
    out = {}
    for lane, values in MEASURED.items():
        segment, source = (p.split("=")[1] for p in lane.split(";"))
        for metric, value in zip(
            ("mqls", "opportunities_created", "won_deals", "bookings"), values
        ):
            for key in (
                ("total", ()),
                ("segment", (segment,)),
                ("source_group", (segment, GROUP[source])),
                ("source", (segment, source)),
            ):
                if value is None:
                    out.setdefault((metric, *key), (None, "not applicable", True))
                else:
                    out[metric, *key] = (
                        ((out.get((metric, *key)) or (0, None))[0] or 0) + value,
                        None,
                        False,
                    )
    return out


def sources(**over):
    ahead = {
        PAID: lane_figures(30.0, 10.0, 2.0, 700),
        BDR: lane_figures(None, 4.0, 1.0, 300),
        UNKNOWN: lane_figures(None, 0.0, 0.0, 50),
        BETA_PAID: lane_figures(20.0, 8.0, 3.0, 900),
    }
    figures = lambda k: {
        lane: {m: k * v for m, v in f.items() if v is not None}
        for lane, f in ahead.items()
    }
    return {
        "window": {"fiscal_year_start": "2025-02-01", "as_of": "2025-07-31", "fiscal_year_end": "2026-01-31"},
        "year": YEAR, "to_date": TO_DATE, "actual": measured(), "ahead": ahead,
        "implied": {"year": figures(10), "to_date": figures(4)},
        "plan_lines": [
            *line("bookings", "segment=Alpha", 100), *line("bookings", "segment=Beta", 50),
            *line("won_deals", "segment=Alpha", 0.5), *line("win_rate", WIN, 0.3),
            *line("opportunities_created", "segment=Alpha;source.group=Marketing", 1.0, YEAR[:4]),
            *line("mqls", "program=Search", 2.0), *line("mqls", "program=Social", 1.0),
            *line("average_deal", WIN, 5_000_000),
        ],
        **over,
    }  # fmt: skip


def item(metric, lane, value, count=8.0, exposure=56.0, note=""):
    return {"item_id": f"{metric}|{lane}", "metric": metric, "plan_lane": lane, "evidence_value": value,
            "evidence_count": count, "evidence_exposure": exposure, "evidence_note": note or None}  # fmt: skip


ITEMS = [item("win_rate", WIN, 0.13), item("average_deal", WIN, 2_000_000.0, 16.0, 16.0),
         item("sales_cycle_median", WIN, None, note="no estimate for this lane")]  # fmt: skip


def block(src=None, items=ITEMS, ids=("win_rate|" + WIN,)):
    return funnel_data.funnel_block(src or sources(), items, set(ids))


def cell(b, row, stage):
    return next(r for r in b["rows"] if r["id"] == row)["cells"][stage]


def test_the_stages_are_the_eight_in_order_with_their_kind_and_unit():
    assert [(s["id"], s["kind"], s["unit"]) for s in block()["stages"]] == [
        ("mqls", "volume", "count"), ("mql_to_opportunity", "rate", "ratio"),
        ("opportunities_created", "volume", "count"), ("win_rate", "rate", "ratio"),
        ("sales_cycle_median", "days", "days"), ("won_deals", "volume", "count"),
        ("average_deal", "money", "cents"), ("bookings", "money", "cents"),
    ]  # fmt: skip


def test_the_window_is_the_fiscal_year_and_the_as_of_date():
    assert block()["window"] == sources()["window"]


def test_rows_run_total_segment_group_source_with_parents_and_unknown_kept():
    rows = [(r["id"], r["level"], r["parent"]) for r in block()["rows"]]
    assert rows == [
        ("total", "total", None), ("Alpha", "segment", "total"),
        ("Alpha/Marketing", "source_group", "Alpha"), ("Alpha/Marketing/Paid", "source", "Alpha/Marketing"),
        ("Alpha/Sales", "source_group", "Alpha"), ("Alpha/Sales/BDR Outbound", "source", "Alpha/Sales"),
        ("Alpha/Unknown", "source_group", "Alpha"), ("Alpha/Unknown/Unknown", "source", "Alpha/Unknown"),
        ("Beta", "segment", "total"), ("Beta/Marketing", "source_group", "Beta"),
        ("Beta/Marketing/Paid", "source", "Beta/Marketing"),
    ]  # fmt: skip


def test_every_cell_carries_the_documented_fields():
    keys = {
        "actual",
        "actual_note",
        "forecast",
        "plan",
        "plan_to_date",
        "plan_basis",
        "plan_note",
        "basis",
        "evidence_id",
        "modeled",
        "modeled_note",
        "not_applicable",
    }
    assert all(set(c) == keys for r in block()["rows"] for c in r["cells"].values())


def test_a_measured_actual_is_the_query_value_and_a_cell_it_does_not_apply_to_says_why():
    b = block()
    assert cell(b, "Alpha", "mqls")["actual"] == 64
    na = cell(b, "Alpha/Sales", "mqls")
    assert na["actual"] is None and na["actual_note"] == "not applicable"
    assert (
        na["not_applicable"] is True
        and cell(b, "Alpha", "mqls")["not_applicable"] is False
    )


def test_a_rate_is_modeled_at_the_lane_the_plan_states_it_and_its_actual_is_not_shown():
    c = cell(block(), "Alpha/Marketing", "win_rate")
    assert c["modeled"] == 0.13 and c["modeled_note"] is None
    assert c["basis"] == {"count": 56.0, "noun": "deals"}
    assert c["evidence_id"] == "win_rate|" + WIN
    assert c["actual"] is None and "censored" in c["actual_note"]


def test_a_rate_has_no_modeled_value_where_the_engine_has_none_and_says_so():
    for row in ("total", "Alpha", "Alpha/Marketing/Paid"):
        c = cell(block(), row, "win_rate")
        assert c["modeled"] is None and "no evidence value" in c["modeled_note"]
        assert c["basis"] is None and "censored" in c["actual_note"]
    c = cell(block(), "Alpha/Marketing", "sales_cycle_median")
    assert c["modeled"] is None and c["modeled_note"] == "no estimate for this lane"
    assert "censored" in c["actual_note"]


def test_an_item_without_an_evidence_view_has_no_evidence_id():
    assert cell(block(ids=()), "Alpha/Marketing", "win_rate")["evidence_id"] is None


def test_the_average_deal_modeled_value_is_the_evidence_value_in_cents():
    c = cell(block(), "Alpha/Marketing", "average_deal")
    assert c["modeled"] == 2_000_000.0 and c["basis"] == {
        "count": 16.0,
        "noun": "won deals",
    }


def snapshot(bound="exact", missing=None):
    """Admissions by lane (rows) over three months: the lanes' months of 2025-02 to 2025-04."""
    import numpy as np

    values = np.array([[1, 2, 3], [4, 0, 1], [0, 0, 2], [5, 5, 5]])
    return SimpleNamespace(
        lanes=tuple(LANES),
        months=("2025-02", "2025-03", "2025-04"),
        admissions=SimpleNamespace(values=values, bound=bound, missing=missing),
    )


def test_opportunities_are_the_snapshots_admissions_to_date_at_every_level():
    got = funnel_data.admissions(snapshot(), ["2025-02", "2025-03"])
    assert got["opportunities_created", "total", ()] == (3 + 4 + 0 + 10, None, False)
    assert got["opportunities_created", "segment", ("Alpha",)][0] == 3 + 4
    assert got["opportunities_created", "source_group", ("Alpha", "Marketing")][0] == 3
    assert got["opportunities_created", "source", ("Alpha", "BDR Outbound")][0] == 4
    b = block(sources(actual={**measured(), **got}))
    assert cell(b, "Alpha", "opportunities_created")["actual"] == 7


def test_a_qualified_admissions_measure_says_so_in_the_note_and_a_missing_month_gives_no_value():
    got = funnel_data.admissions(snapshot("lower_bound"), ["2025-02"])
    assert "lower bound" in got["opportunities_created", "total", ()][1]
    import numpy as np

    gap = np.zeros((4, 3), dtype=bool)
    gap[0, 0] = True
    got = funnel_data.admissions(snapshot(missing=gap), ["2025-02"])
    assert got["opportunities_created", "source", ("Alpha", "Paid")][0] is None
    assert got["opportunities_created", "segment", ("Alpha",)][0] is None
    assert got["opportunities_created", "segment", ("Beta",)][0] == 5


def test_forecast_is_actual_plus_the_engines_months_ahead_summed_over_the_lanes_of_the_row():
    b = block()
    assert cell(b, "Alpha", "won_deals")["forecast"] == 3 + 2.0 + 1.0 + 0.0
    assert cell(b, "total", "won_deals")["forecast"] == 5 + 6.0
    assert cell(b, "Alpha/Unknown/Unknown", "mqls")["forecast"] == 4
    assert cell(b, "Alpha/Marketing/Paid", "mqls")["forecast"] == 60 + 30.0


def test_bookings_forecast_is_the_runs_full_year_cents_by_lane_and_summed():
    b = block()
    assert cell(b, "Alpha", "bookings")["forecast"] == 700 + 300 + 50
    assert cell(b, "total", "bookings")["forecast"] == 1950


def test_a_rate_has_no_forecast_and_the_average_deal_forecast_is_bookings_over_wins():
    b = block()
    assert cell(b, "Alpha", "win_rate")["forecast"] is None
    assert cell(b, "Alpha", "average_deal")["forecast"] == round(1050 / 6)
    assert cell(b, "Alpha/Unknown", "average_deal")["forecast"] is None


def test_a_stated_money_plan_is_summed_over_the_window_and_the_year():
    c = cell(block(), "Alpha", "bookings")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"], c["plan_note"]) == (
        1200,
        600,
        "stated",
        None,
    )


def test_a_plan_with_no_total_line_is_derived_by_summing_the_stated_lines_with_the_formula():
    c = cell(block(), "total", "bookings")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (1800, 900, "derived")
    assert c["plan_note"] == "sum of the stated bookings lines: Alpha + Beta"


def test_a_total_is_derived_from_lines_that_name_no_segment_or_source():
    c = cell(block(), "total", "mqls")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (36.0, 18.0, "derived")
    assert "2 lanes" in c["plan_note"]


def test_a_plan_stated_for_part_of_the_window_is_not_summed_and_the_implied_run_stands_in():
    c = cell(block(), "Alpha/Marketing", "opportunities_created")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (100.0, 40.0, "implied")
    assert "plan-inputs run" in c["plan_note"]


def test_implied_values_sum_the_runs_lanes_and_skip_a_lane_with_no_value():
    c = cell(block(), "Alpha", "mqls")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (300.0, 120.0, "implied")


def test_a_stated_rate_is_the_value_over_every_month_and_never_implied_or_blended():
    c = cell(block(), "Alpha/Marketing", "win_rate")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"], c["plan_note"]) == (
        0.3,
        0.3,
        "stated",
        None,
    )
    for row in ("total", "Alpha", "Alpha/Marketing/Paid"):
        c = cell(block(), row, "win_rate")
        assert c["plan"] is None and c["plan_basis"] == "absent"
        assert (
            c["plan_note"] == "the plan states win_rate only at segment x source.group"
        )


def test_a_rate_that_changes_during_the_window_is_absent_with_the_reason():
    steps = [
        *line("win_rate", WIN, 0.3, YEAR[:6]),
        *line("win_rate", WIN, 0.4, YEAR[6:]),
    ]
    src = sources(plan_lines=steps)
    c = cell(block(src), "Alpha/Marketing", "win_rate")
    assert c["plan"] is None and c["plan_basis"] == "absent"
    assert "one value" in c["plan_note"]


def test_a_metric_the_plan_never_states_is_absent_with_the_reason():
    c = cell(block(), "Alpha", "mql_to_opportunity")
    assert (
        c["plan_basis"] == "absent"
        and c["plan_note"] == "the plan states no mql_to_opportunity"
    )


def test_average_deal_is_bookings_over_won_deals_of_the_same_row_in_each_column():
    c = cell(block(), "Alpha", "average_deal")
    assert (c["actual"], c["forecast"], c["plan"], c["plan_to_date"]) == (
        100,
        175,
        200,
        200,
    )
    assert (
        c["plan_basis"] == "derived"
        and c["plan_note"] == "plan bookings / plan won deals of this row"
    )
    assert c["actual_note"] == "bookings over deals won"
    assert c["basis"] is None and c["evidence_id"] is None


def test_a_stated_average_deal_lane_has_the_same_actual_as_any_row_and_keeps_its_stated_plan():
    c = cell(block(), "Alpha/Marketing", "average_deal")
    assert (c["actual"], c["forecast"], c["plan"], c["plan_basis"]) == (
        100,
        175,
        5_000_000,
        "stated",
    )
    assert c["actual_note"] == "bookings over deals won"
    assert c["modeled"] == 2_000_000.0


def test_average_deal_with_no_deals_won_is_null_and_says_so():
    c = cell(block(), "Alpha/Unknown", "average_deal")
    assert c["actual"] is None and c["actual_note"] == "no deals won: no average"
    assert c["plan_basis"] == "absent"


def test_no_other_rate_or_cycle_is_derived_from_cells():
    for stage in ("win_rate", "sales_cycle_median", "mql_to_opportunity"):
        assert cell(block(), "Alpha", stage)["plan_basis"] == "absent"


# ---- the checks ----------------------------------------------------------------------------------

GRID = {"Total": {"closed_to_date_cents": 500, "target_cents": 1800, "forecast_cents": 1950},
        "Alpha": {"closed_to_date_cents": 300, "target_cents": 1200, "forecast_cents": 1050},
        "Beta": {"closed_to_date_cents": 200, "target_cents": 600, "forecast_cents": 900}}  # fmt: skip


def checks(funnel, grid=GRID, deals=None):
    doc = {"funnel": funnel, "grid": grid, "deals": deals or screen_data.unavailable("none"),
           "meta": {"as_of": "2025-07-31"}}  # fmt: skip
    return {c["name"]: c for c in screen_data._funnel_checks(doc)}


def test_consistent_funnel_passes_every_check_and_each_check_compared_something():
    found = checks(block())
    assert all(c["status"] in ("ok", "skipped") for c in found.values()), [
        c for c in found.values() if c["status"] == "failed"
    ]
    assert found["funnel_children_sum_to_parent:bookings:actual"]["status"] == "ok"
    assert found["funnel_children_sum_to_parent:won_deals:forecast"]["status"] == "ok"
    assert found["funnel_bookings_plan_equals_grid_target:Total"]["status"] == "ok"
    assert (
        len([n for n in found if n.startswith("funnel_children_sum_to_parent")]) == 12
    )


def test_a_missing_child_that_is_not_marked_not_applicable_fails_and_a_marked_one_passes():
    gone = copy.deepcopy(block())
    paid = next(r for r in gone["rows"] if r["id"] == "Alpha/Marketing/Paid")["cells"][
        "won_deals"
    ]
    paid["actual"] = paid["forecast"] = None
    assert (
        checks(gone)["funnel_children_sum_to_parent:won_deals:actual"]["status"]
        == "failed"
    )
    assert (
        checks(block())["funnel_children_sum_to_parent:mqls:actual"]["status"] == "ok"
    )


def test_children_that_do_not_sum_to_their_parent_fail_the_named_check():
    broken = copy.deepcopy(block())
    next(r for r in broken["rows"] if r["id"] == "Alpha")["cells"]["won_deals"][
        "actual"
    ] = 4
    found = checks(broken)
    assert found["funnel_children_sum_to_parent:won_deals:actual"]["status"] == "failed"
    assert found["funnel_children_sum_to_parent:won_deals:actual"]["difference"] == 1


def test_a_bookings_cell_that_differs_from_the_grid_fails_that_segment_only():
    grid = copy.deepcopy(GRID)
    grid["Beta"]["forecast_cents"] += 1
    found = checks(block(), grid)
    assert (
        found["funnel_bookings_forecast_equals_grid_forecast:Beta"]["status"]
        == "failed"
    )
    assert (
        found["funnel_bookings_forecast_equals_grid_forecast:Alpha"]["status"] == "ok"
    )


def test_won_deals_actual_equals_the_count_of_closed_won_rows():
    rows = [{"segment": s} for s in ("Alpha",) * 3 + ("Beta",) * 2]
    ok = checks(block(), deals={"closed_won": rows})
    assert ok["funnel_won_deals_equals_closed_won_rows:Total"]["status"] == "ok"
    bad = checks(block(), deals={"closed_won": rows[1:]})
    assert bad["funnel_won_deals_equals_closed_won_rows:Alpha"]["status"] == "failed"


def test_an_additive_family_with_nothing_to_compare_is_skipped_not_passed():
    src = sources(plan_lines=[])
    src["implied"] = {"year": {l: {} for l in LANES}, "to_date": {l: {} for l in LANES}}
    found = checks(funnel_data.funnel_block(src, [], set()))
    assert found["funnel_children_sum_to_parent:bookings:plan"]["status"] == "skipped"


def test_the_document_without_funnel_inputs_says_unavailable_and_adds_no_checks():
    assert screen_data.funnel_blocks(None, None, {}) == screen_data.unavailable(
        "the funnel's inputs were not supplied"
    )
    assert screen_data._funnel_checks({"funnel": screen_data.unavailable("x")}) == []


# ---- one real company ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def seed_one():
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    return screen_data.build(root, "demand_limited", 1)


def test_seed_one_funnel_reconciles_to_the_grid_and_the_deals(seed_one):
    names = [c for c in seed_one["checks"] if c["name"].startswith("funnel_")]
    assert len(names) == 28 and all(c["status"] == "ok" for c in names), [
        c for c in names if c["status"] != "ok"
    ]
    funnel = seed_one["funnel"]
    assert funnel["window"] == {
        "fiscal_year_start": "2025-02-01",
        "as_of": "2025-07-31",
        "fiscal_year_end": "2026-01-31",
    }
    total, grid = cell(funnel, "total", "bookings"), seed_one["grid"]["Total"]
    assert (total["actual"], total["plan"], total["forecast"]) == (
        grid["closed_to_date_cents"], grid["target_cents"], grid["forecast_cents"])  # fmt: skip


def test_seed_one_modeled_values_are_the_bridge_evidence_values(seed_one):
    entries = {
        e["item_id"]: e for e in seed_one["bridge"]["Total"]["assumptions"]["items"]
    }
    shown = [c for r in seed_one["funnel"]["rows"] for s in ("win_rate", "sales_cycle_median", "average_deal")
             if (c := r["cells"][s])["modeled"] is not None]  # fmt: skip
    assert len(shown) == 27
    for c in shown:
        assert c["modeled"] == entries[c["evidence_id"]]["evidence_value"]
    win = cell(seed_one["funnel"], "Enterprise/Marketing", "win_rate")
    assert (
        win["modeled"]
        == entries["win_rate|segment=Enterprise;source.group=Marketing"][
            "evidence_value"
        ]
    )
    assert win["actual"] is None


def test_seed_one_opportunities_follow_the_models_admissions_and_equal_the_created_count(
    seed_one,
):
    """The snapshot's admissions are the measure the forecast continues from; here no admitted lead is missing
    its opportunity, so it equals the created-date count (it need not in general)."""
    by_segment = {r["id"]: r["cells"]["opportunities_created"]["actual"] for r in seed_one["funnel"]["rows"]
                  if r["level"] == "segment"}  # fmt: skip
    assert by_segment == {"Enterprise": 35, "Mid-Market": 272, "SMB": 497}
