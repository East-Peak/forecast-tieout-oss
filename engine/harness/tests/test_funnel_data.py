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
                ("source_group", (GROUP[source],)),
                ("source", (source,)),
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


CLOSED, AHEAD = TO_DATE, [m for m in YEAR if m not in TO_DATE]
STAGE_ORDER = ("mqls", "opportunities_created", "won_deals", "bookings")


def spread(total, months):
    """A total over months for a hand-built source: split between the first two, nothing after (None stays None)."""
    if total is None:
        return dict.fromkeys(months)
    half = total // 2 if isinstance(total, int) else total / 2
    return {m: half if i == 0 else total - half if i == 1 else total * 0 for i, m in enumerate(months)}  # fmt: skip


def actual_monthly():
    return {key: spread(value[0], CLOSED) for key, value in measured().items()}


def ahead_by_month(ahead):
    """The run's months ahead by lane; bookings are the run's year less the closed months' measured cents."""
    out = {m: {lane: {} for lane in ahead} for m in AHEAD}
    for lane, figures in ahead.items():
        for i, stage in enumerate(STAGE_ORDER):
            value = figures[stage]
            if stage == "bookings":
                value -= MEASURED[lane][3]
            for m, x in spread(value, AHEAD).items():
                out[m][lane][stage] = x
    return out


def implied_by_month(year, to_date):
    out = {m: {lane: {} for lane in year} for m in YEAR}
    for lane, figures in year.items():
        for stage, value in figures.items():
            parts = {
                **spread(to_date[lane][stage], CLOSED),
                **spread(value - to_date[lane][stage], AHEAD),
            }
            for m, x in parts.items():
                out[m][lane][stage] = x
    return out


def opportunity_records():
    """Records counted in the months the monthly actuals say; the first of each lane was admitted on the last day of
    its month and created the day after, so the CRM date and the counted date differ."""
    rows = []
    for lane, values in MEASURED.items():
        segment, source = (p.split("=")[1] for p in lane.split(";"))
        in_first = spread(values[1], CLOSED)[CLOSED[0]]
        for i in range(values[1]):
            month = CLOSED[0] if i < in_first else CLOSED[1]
            counted = f"{month}-28" if i == 0 else f"{month}-14"
            created = f"{CLOSED[1]}-01" if i == 0 else counted
            rows.append({"id": f"{lane}#{i}", "segment": segment, "source": source, "source_group": GROUP[source],
                         "created": created, "counted": counted, "status": "open", "stage": "Proposal",
                         "closed": None, "amount_cents": 1000})  # fmt: skip
    return rows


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
        "actual_monthly": actual_monthly(), "ahead_by_month": ahead_by_month(ahead),
        "implied_by_month": implied_by_month(figures(10), figures(4)),
        "records": {"opportunities": opportunity_records()},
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
    return funnel_data.funnel_block(
        src or sources(), items, ids if isinstance(ids, dict) else set(ids)
    )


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
    rows = [
        (r["id"], r["level"], r["parent"])
        for r in block()["rows"]
        if r["hierarchy"] == "segment"
    ]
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
        "monthly",
        "monthly_note",
        "forecast_scope",
        "plan_scope",
        "evidence_scope",
    }
    assert all(
        set(c) == keys | ({"aggregate"} & set(c))
        for r in block()["rows"]
        for c in r["cells"].values()
    )  # aggregate only where the plan states no win rate or cycle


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
        assert (
            c["modeled"] is None
            and c["modeled_note"] == "Too few deals for an estimate: 0 of the 30 needed"
        )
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
    assert "sum of the 2 stated" in c["plan_note"]


def test_a_plan_stated_for_part_of_the_window_is_not_summed_and_the_implied_run_stands_in():
    c = cell(block(), "Alpha/Marketing", "opportunities_created")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (100.0, 40.0, "implied")
    assert "plan-inputs run" in c["plan_note"]


def test_implied_values_sum_the_runs_lanes_and_skip_only_a_lane_the_stage_does_not_apply_to():
    c = cell(block(), "Alpha/Marketing", "mqls")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (300.0, 120.0, "implied")
    c = cell(
        block(), "Alpha", "mqls"
    )  # Unknown applies to MQLs and the plan run has none for it
    assert c["plan"] is None and c["plan_basis"] == "absent"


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
        assert c["plan_note"] == "no plan at this level of detail"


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
        and c["plan_note"] == "the plan states no MQL to opportunity"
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
        and c["plan_note"] == "plan bookings divided by plan won deals of this row"
    )
    assert c["actual_note"] == "bookings divided by deals won"
    assert c["basis"] is None and c["evidence_id"] is None


def test_a_stated_average_deal_lane_has_the_same_actual_as_any_row_and_keeps_its_stated_plan():
    c = cell(block(), "Alpha/Marketing", "average_deal")
    assert (c["actual"], c["forecast"], c["plan"], c["plan_basis"]) == (
        100,
        175,
        5_000_000,
        "stated",
    )
    assert c["actual_note"] == "bookings divided by deals won"
    assert c["modeled"] == 2_000_000.0


def test_average_deal_with_no_deals_won_is_null_and_says_so():
    c = cell(block(), "Alpha/Unknown", "average_deal")
    assert c["actual"] is None and c["actual_note"] == "no deals won, so no average"
    assert c["plan_basis"] == "absent"


def test_no_other_rate_or_cycle_is_derived_from_cells():
    for stage in ("win_rate", "sales_cycle_median", "mql_to_opportunity"):
        assert cell(block(), "Alpha", stage)["plan_basis"] == "absent"


# ---- monthly series ------------------------------------------------------------------------------

ADDITIVE = ("mqls", "opportunities_created", "won_deals", "bookings")


def series(b, row, stage, field):
    return [e[field] for e in cell(b, row, stage)["monthly"]]


def test_a_volume_cell_has_one_entry_per_fiscal_month_actual_for_closed_months_forecast_for_months_ahead():
    entries = cell(block(), "Alpha/Marketing/Paid", "won_deals")["monthly"]
    assert [e["month"] for e in entries] == YEAR
    assert all(set(e) == {"month", "actual", "plan", "forecast"} for e in entries)
    assert [e["actual"] for e in entries[:6]] == [1, 1, 0, 0, 0, 0]
    assert all(e["forecast"] is None for e in entries[:6])
    assert [e["forecast"] for e in entries[6:]] == [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]
    assert all(e["actual"] is None for e in entries[6:])


def test_closed_months_sum_to_the_cell_actual_and_closed_plus_ahead_to_its_forecast_in_every_row():
    for r in block()["rows"]:
        for stage in ADDITIVE:
            c = r["cells"][stage]
            if c["actual"] is None:
                continue
            closed = sum(e["actual"] for e in c["monthly"] if e["actual"] is not None)
            assert closed == pytest.approx(c["actual"]), (r["id"], stage)
            if (
                c["forecast"] is None
            ):  # a year is stated only when every month behind it is
                assert any(e["forecast"] is None for e in c["monthly"][6:]), (
                    r["id"],
                    stage,
                )
                continue
            ahead = sum(e["forecast"] or 0 for e in c["monthly"])
            assert closed + ahead == pytest.approx(c["forecast"]), (r["id"], stage)


def test_a_bookings_month_ahead_is_the_runs_cents_for_that_month_and_a_closed_month_the_measured_cents():
    b = block()
    assert series(b, "Alpha", "bookings", "actual")[:3] == [150, 150, 0]
    assert series(b, "Alpha", "bookings", "forecast")[6:8] == [375, 375]


def test_a_stated_plan_shows_the_plans_own_month():
    assert series(block(), "Alpha", "bookings", "plan") == [100] * 12


def test_a_derived_plan_is_summed_month_by_month_with_the_cells_formula():
    b = block()
    assert series(b, "total", "bookings", "plan") == [150] * 12
    assert series(b, "total", "mqls", "plan") == [3.0] * 12


def test_an_implied_plan_is_the_plan_runs_month_summed_over_the_rows_lanes():
    b = block()
    plan = series(b, "Alpha/Marketing", "mqls", "plan")
    assert plan == [60.0, 60.0, 0, 0, 0, 0, 90.0, 90.0, 0, 0, 0, 0]
    assert sum(plan) == pytest.approx(cell(b, "Alpha/Marketing", "mqls")["plan"])
    assert sum(
        series(b, "Alpha/Marketing", "opportunities_created", "plan")
    ) == pytest.approx(100.0)


def test_a_monthly_plan_follows_the_cells_basis_and_is_null_where_the_plan_is_absent_with_the_reason():
    src = sources(plan_lines=[])
    src["implied"] = {"year": {l: {} for l in LANES}, "to_date": {l: {} for l in LANES}}
    src["implied_by_month"] = {m: {l: {} for l in LANES} for m in YEAR}
    c = cell(block(src), "Alpha", "bookings")
    assert all(e["plan"] is None for e in c["monthly"])
    assert c["plan_note"] in c["monthly_note"]


def test_a_rate_or_a_median_has_no_monthly_series_and_says_why():
    for stage in ("win_rate", "sales_cycle_median", "mql_to_opportunity"):
        c = cell(block(), "Alpha/Marketing", stage)
        assert c["monthly"] is None and "one figure for the year" in c["monthly_note"]


def test_a_cell_the_stage_does_not_apply_to_has_no_forecast_months_and_the_note_says_why():
    c = cell(block(), "Alpha/Sales", "mqls")
    assert all(e["actual"] is None and e["forecast"] is None for e in c["monthly"])
    assert "Not applicable" in c["monthly_note"]


def test_a_complete_series_has_no_note():
    assert cell(block(), "Alpha", "bookings")["monthly_note"] is None


def test_a_month_the_run_has_no_figure_for_is_null_with_the_months_named():
    src = sources()
    for lane in LANES:
        src["ahead_by_month"]["2025-12"][lane]["won_deals"] = None
    c = cell(block(src), "Alpha", "won_deals")
    assert c["monthly"][10]["forecast"] is None and "2025-12" in c["monthly_note"]
    assert c["monthly"][9]["forecast"] is not None


def test_average_deal_monthly_is_each_months_bookings_over_its_won_deals_and_null_with_none_won():
    b = block()
    assert series(b, "Alpha", "average_deal", "actual")[:3] == [150, 75, None]
    assert series(b, "Alpha", "average_deal", "forecast")[6:9] == [250, 250, None]
    assert series(b, "Alpha", "average_deal", "plan") == [200] * 12
    assert series(b, "Alpha/Marketing", "average_deal", "plan") == [5_000_000] * 12


# ---- the source group order ----------------------------------------------------------------------


def by_group(b):
    return [r for r in b["rows"] if r["hierarchy"] == "source_group"]


def test_every_row_says_which_order_it_belongs_to_and_the_second_order_nests_group_segment_source():
    b = block()
    assert {r["hierarchy"] for r in b["rows"]} == set(funnel_data.ORDERS)
    assert [(r["id"], r["level"], r["parent"], r["label"]) for r in by_group(b)] == [
        ("group:total", "total", None, "Total"),
        ("group:Marketing", "source_group", "group:total", "Marketing"),
        ("group:Marketing/Alpha", "segment", "group:Marketing", "Alpha"),
        ("group:Marketing/Alpha/Paid", "source", "group:Marketing/Alpha", "Paid"),
        ("group:Marketing/Beta", "segment", "group:Marketing", "Beta"),
        ("group:Marketing/Beta/Paid", "source", "group:Marketing/Beta", "Paid"),
        ("group:Sales", "source_group", "group:total", "Sales"),
        ("group:Sales/Alpha", "segment", "group:Sales", "Alpha"),
        ("group:Sales/Alpha/BDR Outbound", "source", "group:Sales/Alpha", "BDR Outbound"),
        ("group:Unknown", "source_group", "group:total", "Unknown"),
        ("group:Unknown/Alpha", "segment", "group:Unknown", "Alpha"),
        ("group:Unknown/Alpha/Unknown", "source", "group:Unknown/Alpha", "Unknown"),
    ]  # fmt: skip


def test_the_second_orders_total_segment_beneath_a_group_and_leaves_are_the_first_orders_cells():
    b = block()
    for stage, *_ in funnel_data.STAGES:
        assert cell(b, "group:total", stage) == cell(b, "total", stage)
        assert cell(b, "group:Marketing/Alpha", stage) == cell(
            b, "Alpha/Marketing", stage
        )
        assert cell(b, "group:Marketing/Beta/Paid", stage) == cell(
            b, "Beta/Marketing/Paid", stage
        )
        assert cell(b, "group:Sales/Alpha/BDR Outbound", stage) == cell(b, "Alpha/Sales/BDR Outbound", stage)  # fmt: skip


def test_a_source_group_row_sums_its_segments_in_every_additive_figure_and_month():
    b = block()
    c = cell(b, "group:Marketing", "won_deals")
    assert (c["actual"], c["forecast"]) == (4, 4 + 2.0 + 3.0)
    assert cell(b, "group:Marketing", "bookings")["actual"] == 400
    assert cell(b, "group:Marketing", "bookings")["forecast"] == 700 + 900
    assert series(b, "group:Marketing", "won_deals", "actual")[:2] == [2, 2]


def test_a_source_group_rows_plan_is_summed_lanes_of_the_plan_run_when_nothing_is_stated_at_that_grain():
    c = cell(block(), "group:Marketing", "bookings")
    assert (c["plan"], c["plan_basis"]) == (16000, "implied")
    assert sum(e["plan"] for e in c["monthly"]) == 16000


def test_a_rate_across_segments_is_null_and_says_where_it_is_stated():
    c = cell(block(), "group:Marketing", "win_rate")
    assert (
        c["modeled"] is None
        and c["modeled_note"] == "Too few deals for an estimate: 0 of the 30 needed"
    )
    assert c["plan"] is None and c["plan_basis"] == "absent"


def test_the_average_deal_of_a_source_group_is_its_bookings_over_its_won_deals():
    c = cell(block(), "group:Marketing", "average_deal")
    assert (c["actual"], c["forecast"]) == (100, round(1600 / 9))


# ---- the source first orders ----------------------------------------------------------------------


def of(b, hierarchy):
    return [r for r in b["rows"] if r["hierarchy"] == hierarchy]


def test_the_document_carries_five_row_orders_each_named_by_its_dimensions():
    assert funnel_data.ORDERS == {
        "segment": ("segment", "source.group", "source"),
        "source_group": ("source.group", "segment", "source"),
        "source_group-source-segment": ("source.group", "source", "segment"),
        "source-segment": ("source", "segment"),
        "segment-source": ("segment", "source"),
    }
    assert block()["rows"][0]["hierarchy"] == "segment"
    assert list(dict.fromkeys(r["hierarchy"] for r in block()["rows"])) == list(
        funnel_data.ORDERS
    )


def test_group_then_source_then_segment_nests_each_source_under_its_group_and_each_segment_under_its_source():
    rows = [
        (r["id"], r["level"], r["parent"], r["label"])
        for r in of(block(), "source_group-source-segment")
    ]
    assert rows == [
        ("source_group-source-segment:total", "total", None, "Total"),
        ("source_group-source-segment:Marketing", "source_group", "source_group-source-segment:total", "Marketing"),
        ("source_group-source-segment:Marketing/Paid", "source", "source_group-source-segment:Marketing", "Paid"),
        ("source_group-source-segment:Marketing/Paid/Alpha", "segment", "source_group-source-segment:Marketing/Paid", "Alpha"),
        ("source_group-source-segment:Marketing/Paid/Beta", "segment", "source_group-source-segment:Marketing/Paid", "Beta"),
        ("source_group-source-segment:Sales", "source_group", "source_group-source-segment:total", "Sales"),
        ("source_group-source-segment:Sales/BDR Outbound", "source", "source_group-source-segment:Sales", "BDR Outbound"),
        ("source_group-source-segment:Sales/BDR Outbound/Alpha", "segment", "source_group-source-segment:Sales/BDR Outbound", "Alpha"),
        ("source_group-source-segment:Unknown", "source_group", "source_group-source-segment:total", "Unknown"),
        ("source_group-source-segment:Unknown/Unknown", "source", "source_group-source-segment:Unknown", "Unknown"),
        ("source_group-source-segment:Unknown/Unknown/Alpha", "segment", "source_group-source-segment:Unknown/Unknown", "Alpha"),
    ]  # fmt: skip


def test_source_then_segment_and_segment_then_source_are_two_levels_under_the_total():
    rows = [(r["id"], r["level"], r["parent"]) for r in of(block(), "source-segment")]
    assert rows == [
        ("source-segment:total", "total", None),
        ("source-segment:Paid", "source", "source-segment:total"),
        ("source-segment:Paid/Alpha", "segment", "source-segment:Paid"),
        ("source-segment:Paid/Beta", "segment", "source-segment:Paid"),
        ("source-segment:BDR Outbound", "source", "source-segment:total"),
        ("source-segment:BDR Outbound/Alpha", "segment", "source-segment:BDR Outbound"),
        ("source-segment:Unknown", "source", "source-segment:total"),
        ("source-segment:Unknown/Alpha", "segment", "source-segment:Unknown"),
    ]  # fmt: skip
    rows = [(r["id"], r["level"], r["parent"]) for r in of(block(), "segment-source")]
    assert rows == [
        ("segment-source:total", "total", None),
        ("segment-source:Alpha", "segment", "segment-source:total"),
        ("segment-source:Alpha/Paid", "source", "segment-source:Alpha"),
        ("segment-source:Alpha/BDR Outbound", "source", "segment-source:Alpha"),
        ("segment-source:Alpha/Unknown", "source", "segment-source:Alpha"),
        ("segment-source:Beta", "segment", "segment-source:total"),
        ("segment-source:Beta/Paid", "source", "segment-source:Beta"),
    ]  # fmt: skip


def test_every_row_at_a_grain_another_order_has_is_that_orders_cell_in_every_stage():
    b = block()
    same = [
        ("source_group-source-segment:total", "total"), ("source-segment:total", "total"), ("segment-source:total", "total"),
        ("source_group-source-segment:Marketing", "group:Marketing"),
        ("source_group-source-segment:Marketing/Paid/Beta", "Beta/Marketing/Paid"),
        ("source-segment:Paid/Alpha", "Alpha/Marketing/Paid"),
        ("source-segment:BDR Outbound/Alpha", "Alpha/Sales/BDR Outbound"),
        ("segment-source:Beta", "Beta"), ("segment-source:Alpha/Paid", "Alpha/Marketing/Paid"),
        ("source_group-source-segment:Marketing/Paid", "source-segment:Paid"),
    ]  # fmt: skip
    for stage, *_ in funnel_data.STAGES:
        for mine, theirs in same:
            assert cell(b, mine, stage) == cell(b, theirs, stage), (mine, stage)


def test_a_source_row_sums_its_segments_in_every_additive_figure_and_month():
    b = block()
    c = cell(b, "source-segment:Paid", "won_deals")
    assert (c["actual"], c["forecast"]) == (4, 4 + 2.0 + 3.0)
    assert cell(b, "source-segment:Paid", "mqls")["actual"] == 100
    assert cell(b, "source-segment:Paid", "bookings")["actual"] == 400
    assert cell(b, "source-segment:Paid", "bookings")["forecast"] == 700 + 900
    assert series(b, "source-segment:Paid", "won_deals", "actual")[:2] == [2, 2]
    assert cell(b, "source-segment:BDR Outbound", "mqls")["not_applicable"] is True


def test_a_source_rows_plan_goes_through_the_same_basis_rules_as_any_other_row():
    c = cell(block(), "source-segment:Paid", "bookings")
    assert (c["plan"], c["plan_basis"]) == (16000, "implied")
    assert sum(e["plan"] for e in c["monthly"]) == 16000


def test_a_rate_at_a_source_across_segments_is_null_and_says_where_it_is_stated():
    for stage, note in (
        ("win_rate", "Too few deals for an estimate: 0 of the 30 needed"),
        (
            "mql_to_opportunity",
            "the model estimates MQL to opportunity only per source",
        ),
        ("sales_cycle_median", "Too few deals for an estimate: 0 of the 30 needed"),
    ):
        c = cell(block(), "source-segment:Paid", stage)
        assert c["modeled"] is None and c["modeled_note"] == note
        assert c["plan"] is None and c["plan_basis"] == "absent"
        assert c["actual"] is None and "censored" in c["actual_note"]


def test_the_average_deal_of_a_source_is_its_bookings_over_its_won_deals():
    c = cell(block(), "source-segment:Paid", "average_deal")
    assert (c["actual"], c["forecast"]) == (100, round(1600 / 9))
    assert c["actual_note"] == "bookings divided by deals won"


# ---- what an estimate stands on ---------------------------------------------------------------------

WINDOW = {
    "created_after": "2023-07-31",
    "created_through": "2025-07-21",
    "recency_months": 24,
}
EVIDENCE = {
    "win_rate|" + WIN: {
        "comparable": False,
        "comparable_reason": "the plan's figure and the model's are not the same statistic",
        "estimation_window": WINDOW,
        "raw": {
            "complete": False,
            "lanes_excluded": [
                {"lane": "segment=Beta;source=Paid", "reason": "no MQLs in the window"}
            ],
        },
    }
}


def test_an_estimate_carries_its_window_its_exclusions_and_whether_it_compares_with_the_plan():
    c = cell(block(ids=EVIDENCE), "Alpha/Marketing", "win_rate")
    assert c["evidence_scope"] == {
        "comparable": False,
        "comparable_reason": "the plan's figure and the model's are not the same statistic",
        "window": WINDOW,
        "excluded": [{"lane": "Beta / Paid", "reason": "no MQLs in the window"}],
    }


def test_a_cell_with_no_evidence_behind_it_has_no_scope_and_a_complete_estimate_has_no_exclusions():
    b = block(ids=EVIDENCE)
    assert cell(b, "Alpha/Marketing/Paid", "win_rate")["evidence_scope"] is None
    assert cell(b, "Alpha/Marketing", "mqls")["evidence_scope"] is None
    whole = {
        "win_rate|" + WIN: {
            "comparable": None,
            "estimation_window": WINDOW,
            "raw": {"complete": True, "lanes_excluded": []},
        }
    }
    scope = cell(block(ids=whole), "Alpha/Marketing", "win_rate")["evidence_scope"]
    assert (
        scope["excluded"] == []
        and scope["comparable"] is None
        and scope["window"] == WINDOW
    )


def test_the_same_estimate_in_a_source_group_row_of_every_order_carries_the_same_scope():
    b = block(ids=EVIDENCE)
    assert (
        cell(b, "group:Marketing/Alpha", "win_rate")["evidence_scope"]
        == cell(b, "Alpha/Marketing", "win_rate")["evidence_scope"]
    )


def test_where_an_estimate_is_stated_is_said_as_a_fact_about_the_stage_never_as_a_pointer_to_rows():
    b = block()
    for row in (
        "total",
        "Alpha",
        "group:Marketing",
        "source-segment:Paid",
        "segment-source:Alpha",
    ):
        assert "beneath" not in cell(b, row, "mql_to_opportunity")["modeled_note"]
    assert (
        cell(b, "source-segment:Paid", "mql_to_opportunity")["modeled_note"]
        == "the model estimates MQL to opportunity only per source"
    )
    assert (
        cell(b, "total", "average_deal")["modeled_note"]
        == "the model estimates average deal only per segment and source group"
    )


# ---- win rate and sales cycle at every row ------------------------------------------------------------

ALPHA_SALES, BETA_MARKETING = (
    "segment=Alpha;source.group=Sales",
    "segment=Beta;source.group=Marketing",
)


def lane_entry(lane, key, value, won, lost, open_):
    return {
        "lane": lane,
        key: value,
        "exposure": float(won + lost + open_),
        "wins": won,
        "losses": lost,
        "censored": open_,
    }


def lane_view(metric, plan_lane, *entries):
    return {"metric": metric, "estimation_window": WINDOW, "estimator": {"by_model_lane": list(entries)},
            "counts": {"won": sum(e["wins"] for e in entries), "lost": sum(e["losses"] for e in entries),
                       "censored": sum(e["censored"] for e in entries)}}  # fmt: skip


LANE_VALUES = {  # lane -> (win, cycle days, won, lost, unresolved)
    PAID: (0.20, 60.0, 8, 28, 4), BDR: (0.30, 100.0, 3, 8, 1), BETA_PAID: (0.10, 200.0, 4, 41, 5),
}  # fmt: skip
PLAN_LANES = {WIN: [PAID], ALPHA_SALES: [BDR], BETA_MARKETING: [BETA_PAID]}
LANE_ITEMS = [item(metric, plan, LANE_VALUES[lanes[0]][i]) for plan, lanes in PLAN_LANES.items()
              for i, metric in enumerate(("win_rate", "sales_cycle_median"))] + [item("average_deal", WIN, 2_000_000.0, 16.0, 16.0)]  # fmt: skip
LANE_VIEWS = {
    f"{metric}|{plan}": lane_view(metric, plan, *(lane_entry(x, key, LANE_VALUES[x][i], *LANE_VALUES[x][2:]) for x in lanes))
    for plan, lanes in PLAN_LANES.items()
    for i, (metric, key) in enumerate((("win_rate", "modeled_rate"), ("sales_cycle_median", "modeled_days")))
}  # fmt: skip
COHORTS = {UNKNOWN: {"deals": 4, "won": 0, "lost": 1, "unresolved": 3}}


def lane_block():
    return block(sources(lane_cohorts=COHORTS), LANE_ITEMS, LANE_VIEWS)


def weighted(index, lanes):
    deals = {x: sum(LANE_VALUES[x][2:]) for x in lanes}
    return sum(LANE_VALUES[x][index] * deals[x] for x in lanes) / sum(deals.values())


def test_the_sales_cycle_column_is_named_for_what_it_is_not_a_median():
    assert [
        s["label"] for s in block()["stages"] if s["id"] == "sales_cycle_median"
    ] == ["Sales cycle"]


def test_the_block_exports_one_entry_per_lane_with_its_deals_outcomes_and_modeled_values():
    lanes = {x["lane"]: x for x in lane_block()["lanes"]}
    assert set(lanes) == set(LANES)
    assert lanes[PAID] == {"lane": PAID, "segment": "Alpha", "source": "Paid", "source_group": "Marketing", "deals": 40,
                           "won": 8, "lost": 28, "unresolved": 4, "win": 0.20, "cycle": 60.0}  # fmt: skip
    assert lanes[UNKNOWN] == {"lane": UNKNOWN, "segment": "Alpha", "source": "Unknown", "source_group": "Unknown",
                              "deals": 4, "won": 0, "lost": 1, "unresolved": 3, "win": None, "cycle": None}  # fmt: skip


def test_the_floors_are_stated_in_the_block():
    assert lane_block()["evidence_floors"] == {"deals": 30, "won_deals_for_cycle": 5}


def test_a_row_the_plan_does_not_state_shows_the_deal_weighted_average_of_its_lanes_and_what_it_stands_on():
    b = lane_block()
    for row, lanes in (
        ("total", [PAID, BDR, BETA_PAID]),
        ("group:Marketing", [PAID, BETA_PAID]),
        ("source-segment:Paid", [PAID, BETA_PAID]),
    ):
        c = cell(b, row, "win_rate")
        assert c["modeled"] == pytest.approx(weighted(0, lanes), abs=1e-12), row
        deals = sum(sum(LANE_VALUES[x][2:]) for x in lanes)
        assert (
            c["basis"] == {"count": deals, "noun": "deals"}
            and c["modeled_note"] is None
        ), row
        assert (c["plan"], c["plan_basis"], c["plan_note"]) == (
            None,
            "absent",
            "no plan at this level of detail",
        ), row
        assert c["evidence_id"] is None
        a = c["aggregate"]
        assert (a["deals"], a["won"], a["lost"], a["unresolved"]) == (deals, *(sum(LANE_VALUES[x][i] for x in lanes) for i in (2, 3, 4))), row  # fmt: skip
        assert (
            a["single"] is False
            and a["window"] == WINDOW
            and a["floor"] == {"deals": 30, "won": None}
        )
        assert [x["lane"] for x in a["lanes"]] == [
            " / ".join(v.split("=")[1] for v in x.split(";"))
            for x in LANES
            if x in lanes
        ], row


def test_the_cycle_at_a_row_above_one_lane_is_the_same_weighted_average_of_the_lane_figures():
    c = cell(lane_block(), "total", "sales_cycle_median")
    assert c["modeled"] == pytest.approx(weighted(1, [PAID, BDR, BETA_PAID]), abs=1e-12)
    assert c["aggregate"]["floor"] == {"deals": 30, "won": 5}


def test_a_single_lane_row_is_that_lanes_own_value():
    c = cell(lane_block(), "Alpha/Marketing/Paid", "win_rate")
    assert (
        c["modeled"] == 0.20
        and c["aggregate"]["single"] is True
        and c["aggregate"]["deals"] == 40
    )
    assert [x["lane"] for x in c["aggregate"]["lanes"]] == ["Alpha / Paid"]


def test_a_row_the_plan_states_is_unchanged_and_has_no_aggregate():
    c = cell(lane_block(), "Alpha/Marketing", "win_rate")
    assert (
        c["modeled"] == 0.20
        and c["evidence_id"] == "win_rate|" + WIN
        and "aggregate" not in c
    )
    assert c["basis"] == {"count": 56.0, "noun": "deals"}


def test_a_row_with_fewer_deals_than_the_floor_is_blank_and_says_how_many_it_has():
    c = cell(lane_block(), "Alpha/Sales/BDR Outbound", "win_rate")
    assert c["modeled"] is None and c["basis"] is None
    assert c["modeled_note"] == "Too few deals for an estimate: 12 of the 30 needed"
    assert c["aggregate"]["deals"] == 12 and c["aggregate"]["lanes"][0]["value"] == 0.30


def test_a_cycle_needs_five_won_deals_even_where_there_are_deals_enough():
    b = lane_block()
    assert cell(b, "Beta/Marketing/Paid", "win_rate")["modeled"] == 0.10
    c = cell(b, "Beta/Marketing/Paid", "sales_cycle_median")
    assert (
        c["modeled"] is None
        and c["modeled_note"] == "Too few won deals for a cycle: 4 of the 5 needed"
    )
    assert c["aggregate"]["won"] == 4 and c["aggregate"]["deals"] == 50


def test_deals_with_no_source_are_left_out_and_counted_where_a_row_includes_them():
    b = lane_block()
    c = cell(b, "Alpha", "win_rate")
    assert c["aggregate"]["left_out"] == {"deals": 4, "lanes": ["Alpha / Unknown"]}
    assert cell(b, "Beta", "win_rate")["aggregate"]["left_out"] is None
    u = cell(b, "Alpha/Unknown/Unknown", "win_rate")
    assert (
        u["modeled"] is None
        and u["modeled_note"] == "Deals with no source are not estimated: 4 deals"
    )


def test_a_row_where_the_engine_gave_no_lane_values_is_blank_with_the_floor_reason():
    c = cell(block(), "total", "win_rate")
    assert (
        c["modeled"] is None
        and c["modeled_note"] == "Too few deals for an estimate: 0 of the 30 needed"
    )


def test_every_order_shows_the_same_figure_for_the_same_row():
    b = lane_block()
    assert cell(b, "segment-source:Alpha/Paid", "win_rate") == cell(
        b, "Alpha/Marketing/Paid", "win_rate"
    )
    assert cell(b, "source_group-source-segment:Marketing/Paid", "win_rate") == cell(
        b, "source-segment:Paid", "win_rate"
    )
    assert cell(b, "source-segment:total", "sales_cycle_median") == cell(
        b, "total", "sales_cycle_median"
    )


def test_mql_to_opportunity_keeps_saying_where_it_is_stated():
    c = cell(lane_block(), "source-segment:Paid", "mql_to_opportunity")
    assert (
        c["modeled"] is None
        and c["modeled_note"]
        == "the model estimates MQL to opportunity only per source"
    )


def lane_checks(funnel=None):
    return checks(funnel or lane_block(), views=LANE_VIEWS)


LANE_CHECKS = (
    "funnel_lane_deals_equal_outcomes", "funnel_lane_value_is_deal_weighted_average:win_rate",
    "funnel_lane_value_is_deal_weighted_average:sales_cycle_median", "funnel_lane_counts_sum_to_parent",
    "funnel_lane_cells_agree_across_orders", "funnel_lane_floors_hold", "funnel_lanes_equal_plan_item_lanes",
    "funnel_lane_cell_claims_equal_lanes:win_rate", "funnel_lane_cell_claims_equal_lanes:sales_cycle_median",
    "funnel_lane_figures_equal_estimator",
)  # fmt: skip


def test_the_lane_checks_all_pass_on_a_consistent_funnel_and_each_compared_something():
    found = lane_checks()
    for name in LANE_CHECKS:
        assert found[name]["status"] == "ok", found[name]


def test_a_lane_value_that_is_not_the_weighted_average_fails():
    broken = copy.deepcopy(lane_block())
    cell(broken, "total", "win_rate")["modeled"] += 0.01
    assert (
        lane_checks(broken)["funnel_lane_value_is_deal_weighted_average:win_rate"][
            "status"
        ]
        == "failed"
    )


def test_a_parent_whose_deals_differ_from_the_sum_beneath_fails():
    broken = copy.deepcopy(lane_block())
    cell(broken, "Alpha", "win_rate")["aggregate"]["won"] += 1
    assert lane_checks(broken)["funnel_lane_counts_sum_to_parent"]["status"] == "failed"


def test_a_lane_whose_deals_are_not_its_outcomes_fails():
    broken = copy.deepcopy(lane_block())
    broken["lanes"][0]["deals"] += 1
    assert lane_checks(broken)["funnel_lane_deals_equal_outcomes"]["status"] == "failed"


def test_a_row_stated_blank_above_the_floor_or_filled_below_it_fails():
    filled = copy.deepcopy(lane_block())
    c = cell(filled, "Alpha/Sales/BDR Outbound", "win_rate")
    c["modeled"], c["modeled_note"] = 0.3, None
    assert lane_checks(filled)["funnel_lane_floors_hold"]["status"] == "failed"
    blank = copy.deepcopy(lane_block())
    c = cell(blank, "total", "win_rate")
    c["modeled"], c["modeled_note"] = None, "no"
    assert lane_checks(blank)["funnel_lane_floors_hold"]["status"] == "failed"
    silent = copy.deepcopy(lane_block())
    cell(silent, "Alpha/Sales/BDR Outbound", "win_rate")["modeled_note"] = None
    assert lane_checks(silent)["funnel_lane_floors_hold"]["status"] == "failed"


def test_a_row_that_differs_between_orders_fails():
    broken = copy.deepcopy(lane_block())
    cell(broken, "source-segment:Paid", "win_rate")["modeled"] = 0.5
    assert (
        lane_checks(broken)["funnel_lane_cells_agree_across_orders"]["status"]
        == "failed"
    )


def test_a_lane_missing_from_the_plan_items_lanes_fails():
    broken = copy.deepcopy(lane_block())
    next(x for x in broken["lanes"] if x["lane"] == BDR)["win"] = None
    assert (
        lane_checks(broken)["funnel_lanes_equal_plan_item_lanes"]["status"] == "failed"
    )


CLAIMS = "funnel_lane_cell_claims_equal_lanes"
FIGURES = "funnel_lane_figures_equal_estimator"


def test_the_cell_claims_and_the_lane_figures_checks_pass_on_a_consistent_funnel():
    found = lane_checks()
    for name in (f"{CLAIMS}:win_rate", f"{CLAIMS}:sales_cycle_median", FIGURES):
        assert found[name]["status"] == "ok", found[name]


@pytest.mark.parametrize("stage", ["win_rate", "sales_cycle_median"])
def test_a_denominator_or_exclusion_that_differs_from_the_lanes_fails_for_either_stage(
    stage,
):
    name = f"{CLAIMS}:{stage}"
    for mutate in (
        lambda c: c["basis"].update(count=c["basis"]["count"] + 67),
        lambda c: c["aggregate"].update(deals=c["aggregate"]["deals"] + 67),
        lambda c: c["aggregate"].update(won=c["aggregate"]["won"] + 1),
        lambda c: c["aggregate"].update(lost=c["aggregate"]["lost"] - 1),
        lambda c: c["aggregate"].update(unresolved=c["aggregate"]["unresolved"] + 1),
        lambda c: c["aggregate"].update(left_out=None),
        lambda c: c["aggregate"].update(
            left_out={"deals": 0, "lanes": ["Alpha / Unknown"]}
        ),
        lambda c: c["aggregate"]["lanes"].pop(),
        lambda c: c["aggregate"]["lanes"][0].update(value=0.99),
    ):
        broken = copy.deepcopy(lane_block())
        mutate(cell(broken, "total", stage))
        assert lane_checks(broken)[name]["status"] == "failed"


def test_a_basis_on_a_blank_cell_or_a_missing_basis_on_a_figure_fails():
    broken = copy.deepcopy(lane_block())
    cell(broken, "total", "win_rate")["basis"] = None
    assert lane_checks(broken)[f"{CLAIMS}:win_rate"]["status"] == "failed"
    broken = copy.deepcopy(lane_block())
    cell(broken, "Alpha/Sales/BDR Outbound", "win_rate")["basis"] = {
        "count": 12,
        "noun": "deals",
    }
    assert lane_checks(broken)[f"{CLAIMS}:win_rate"]["status"] == "failed"


def test_an_exported_lane_that_differs_from_its_estimators_provenance_fails():
    for field, change in (
        ("win", 0.5),
        ("deals", 41),
        ("won", 9),
        ("lost", 29),
        ("unresolved", 5),
        ("cycle", 61.0),
    ):
        broken = copy.deepcopy(lane_block())
        next(x for x in broken["lanes"] if x["lane"] == PAID)[field] = change
        assert lane_checks(broken)[FIGURES]["status"] == "failed", field


def test_a_lane_the_estimator_has_no_value_for_but_the_funnel_exports_one_fails():
    broken = copy.deepcopy(lane_block())
    next(x for x in broken["lanes"] if x["lane"] == UNKNOWN)["win"] = 0.2
    assert lane_checks(broken)[FIGURES]["status"] == "failed"


def test_a_lane_cohort_that_disagrees_with_the_estimators_own_counts_stops_the_build():
    wrong = {**COHORTS, PAID: {"deals": 41, "won": 8, "lost": 29, "unresolved": 4}}
    with pytest.raises(ValueError, match="Alpha / Paid"):
        block(sources(lane_cohorts=wrong), LANE_ITEMS, LANE_VIEWS)
    agreeing = {**COHORTS, PAID: {"deals": 40, "won": 8, "lost": 28, "unresolved": 4}}
    block(sources(lane_cohorts=agreeing), LANE_ITEMS, LANE_VIEWS)


def test_the_lane_cohorts_are_read_from_the_observations_the_estimator_fitted():
    import numpy as np

    fitted = SimpleNamespace(
        stage_labels=("Qualify", "creation"),
        stage=np.array([1, 1, 1, 0]),
        event=np.array([1, 2, 0, 1]),
        lane=np.array([0, 0, 1, 1]),
        lanes=(PAID, UNKNOWN),
    )
    assert screen_data._lane_cohorts(fitted) == {
        PAID: {"deals": 2, "won": 1, "lost": 1, "unresolved": 0},
        UNKNOWN: {"deals": 1, "won": 0, "lost": 0, "unresolved": 1},
    }


# ---- the opportunity records ---------------------------------------------------------------------


def test_the_block_carries_the_opportunity_records_it_was_given():
    records = block()["records"]["opportunities"]
    assert len(records) == 62
    assert set(records[0]) == {"id", "segment", "source", "source_group", "created", "counted", "status", "stage", "closed", "amount_cents"}  # fmt: skip


# ---- a figure is never built from part of its parts ----------------------------------------------


def without(src, month, stage, lane=PAID):
    """The source with one lane's figure for one month ahead missing (the annual figure goes with it)."""
    src["ahead_by_month"][month][lane][stage] = None
    src["ahead"][lane][stage] = None
    return src


def test_a_lane_with_no_forecast_for_a_month_makes_every_parent_month_and_year_null_and_names_it():
    c = lambda row, stage="won_deals": cell(
        block(without(sources(), "2025-08", "won_deals")), row, stage
    )
    assert c("Alpha/Marketing/Paid")["monthly"][6]["forecast"] is None
    for row in ("Alpha/Marketing", "Alpha", "total", "group:Marketing"):
        got = c(row)
        assert got["monthly"][6]["forecast"] is None and got["forecast"] is None, row
        assert "2025-08" in got["monthly_note"] and "Paid" in got["monthly_note"], row
        assert got["monthly"][7]["forecast"] is not None  # only the month that lacks it
    assert (
        c("Alpha/Sales")["monthly"][6]["forecast"] is not None
    )  # a row without the lane is whole


def test_an_average_deal_is_null_wherever_its_bookings_or_won_deals_are_incomplete():
    got = cell(
        block(without(sources(), "2025-08", "won_deals")), "Alpha", "average_deal"
    )
    assert got["monthly"][6]["forecast"] is None and got["forecast"] is None
    assert got["monthly"][7]["forecast"] is not None
    got = cell(
        block(without(sources(), "2025-08", "bookings")), "Alpha", "average_deal"
    )
    assert got["monthly"][6]["forecast"] is None and got["forecast"] is None


def test_a_child_that_does_not_apply_never_nulls_its_parent_but_one_that_should_contribute_does():
    b = block()
    assert cell(b, "Alpha/Marketing", "mqls")["forecast"] == 90.0  # Paid only
    assert (
        cell(b, "Alpha/Unknown/Unknown", "mqls")["forecast"] is None
    )  # applicable, and the run has none
    assert cell(b, "Alpha", "mqls")["forecast"] is None
    assert "Unknown" in cell(b, "Alpha", "mqls")["monthly_note"]
    assert (
        cell(b, "Alpha/Sales", "mqls")["actual"] is None
    )  # not applicable: nothing missing, nothing summed


def test_an_implied_plan_is_null_where_a_lane_that_should_contribute_has_no_plan_run_figure():
    src = sources()
    for m in YEAR:
        src["implied_by_month"][m][PAID]["won_deals"] = None
    src["implied"]["year"][PAID].pop("won_deals")
    src["implied"]["to_date"][PAID].pop("won_deals")
    c = cell(block(src), "Alpha/Marketing", "won_deals")
    assert c["plan_basis"] == "absent" and c["plan"] is None
    assert all(e["plan"] is None for e in c["monthly"]) and "Plan:" in c["monthly_note"]


def test_a_parent_with_a_figure_over_a_child_that_has_none_fails_the_checks_and_so_does_the_reverse():
    for field, index in (("forecast", 7), ("actual", 0)):
        broken = copy.deepcopy(block())
        kid = cell(broken, "Alpha/Marketing/Paid", "won_deals")
        kid["monthly"][index][field] = None
        found = checks(broken)
        assert (
            found["funnel_monthly_children_sum_to_parent:won_deals:" + field]["status"]
            == "failed"
        ), field
    broken = copy.deepcopy(block())
    cell(broken, "Alpha/Marketing/Paid", "won_deals")["forecast"] = None
    assert (
        checks(broken)["funnel_children_sum_to_parent:won_deals:forecast"]["status"]
        == "failed"
    )
    reverse = copy.deepcopy(block())
    top = cell(reverse, "Alpha", "won_deals")
    top["forecast"] = None
    top["monthly"][7]["forecast"] = None
    found = checks(reverse)
    assert (
        found["funnel_children_sum_to_parent:won_deals:forecast"]["status"] == "failed"
    )
    assert (
        found["funnel_monthly_children_sum_to_parent:won_deals:forecast"]["status"]
        == "failed"
    )


def test_a_cell_with_a_figure_and_a_month_ahead_missing_fails_the_closed_plus_ahead_check():
    broken = copy.deepcopy(block())
    cell(broken, "Alpha/Marketing/Paid", "won_deals")["monthly"][7]["forecast"] = None
    assert (
        checks(broken)["funnel_monthly_closed_plus_ahead_sums_to_forecast:won_deals"][
            "status"
        ]
        == "failed"
    )
    whole = copy.deepcopy(block())
    paid = cell(whole, "Alpha/Marketing/Paid", "won_deals")
    paid["forecast"] = None
    assert (
        checks(whole)["funnel_monthly_closed_plus_ahead_sums_to_forecast:won_deals"][
            "status"
        ]
        == "failed"
    )


# ---- a month the run does not cover -----------------------------------------------------------------


def fake_run(months=("2025-08", "2025-09"), actual=("2025-07",)):
    import numpy as np

    n = len(months)
    return SimpleNamespace(
        lanes=(PAID,), months=months, actual_months=actual,
        mqls=np.full((1, n), 1.5), admissions=np.full((1, n), 2.5), wins=np.full((1, n), 0.5),
        bookings=np.full((1, n), 10.0), actual_bookings_cents=np.array([[700]]),
    )  # fmt: skip


def test_a_month_the_run_does_not_cover_is_null_not_zero_and_its_year_is_null():
    got = funnel_data.lane_figures(fake_run(), ["2025-07", "2025-08", "2025-09"])[PAID]
    assert got["bookings"] == 700 + 1000 + 1000
    got = funnel_data.lane_figures(fake_run(), ["2025-09", "2025-10"])[PAID]
    assert got == {
        "mqls": None,
        "opportunities_created": None,
        "won_deals": None,
        "bookings": None,
    }
    covered = funnel_data.lane_figures(fake_run(), ["2025-09"])[PAID]
    assert covered["bookings"] == 1000 and covered["won_deals"] == 0.5
    assert (
        funnel_data.lane_figures(fake_run(), ["2025-06", "2025-07"])[PAID]["bookings"]
        is None
    )


def test_a_year_month_with_no_bookings_figure_leaves_the_annual_forecast_null_and_the_grid_check_catches_it():
    src = sources()
    for lane in LANES:
        src["ahead_by_month"]["2026-01"][lane]["bookings"] = None
        src["ahead"][lane]["bookings"] = None
    b = block(src)
    c = cell(b, "Alpha", "bookings")
    assert c["forecast"] is None and c["monthly"][11]["forecast"] is None
    assert "2026-01" in c["monthly_note"]
    assert cell(b, "Alpha", "average_deal")["forecast"] is None
    assert (
        checks(b)["funnel_bookings_forecast_equals_grid_forecast:Alpha"]["status"]
        == "failed"
    )


# ---- one date basis for records and monthly actuals ---------------------------------------------------


def test_each_record_carries_the_date_it_was_counted_on_beside_its_crm_created_date():
    records = block()["records"]["opportunities"]
    assert any(r["counted"][:7] != r["created"][:7] for r in records)


def test_records_grouped_by_counted_month_equal_the_monthly_actual_of_every_row_and_pass():
    assert (
        checks(block())[
            "funnel_opportunity_records_by_counted_month_equal_monthly_actual"
        ]["status"]
        == "ok"
    )


def test_an_admission_and_a_creation_in_different_months_is_counted_where_it_was_admitted():
    funnel = block()
    admitted_in_february = [r for r in funnel["records"]["opportunities"] if r["counted"][:7] == "2025-02" and r["created"][:7] == "2025-03"]  # fmt: skip
    assert (
        admitted_in_february
    )  # counted in February's actual though the CRM created it in March
    feb = cell(funnel, "total", "opportunities_created")["monthly"][0]["actual"]
    assert feb == len(
        [r for r in funnel["records"]["opportunities"] if r["counted"][:7] == "2025-02"]
    )


def test_a_record_counted_in_the_wrong_month_fails_the_per_month_check_but_a_changed_crm_date_does_not():
    name = "funnel_opportunity_records_by_counted_month_equal_monthly_actual"
    moved = copy.deepcopy(block())
    moved["records"]["opportunities"][0]["counted"] = "2025-04-02"
    assert checks(moved)[name]["status"] == "failed"
    redated = copy.deepcopy(block())
    redated["records"]["opportunities"][0]["created"] = "2025-05-09"
    assert checks(redated)[name]["status"] == "ok"
    gone = copy.deepcopy(block())
    gone["records"]["opportunities"][0]["counted"] = None
    assert checks(gone)[name]["status"] == "failed"


# ---- a lane the run never covers is out of scope, not incomplete -------------------------------------


def scoped(**over):
    """The sources with the Unknown source out of scope for MQLs in both runs (the run's roles leave it out)."""
    src = sources(**over)
    src["out_of_scope"] = {"forecast": {"mqls": {UNKNOWN}}, "plan": {"mqls": {UNKNOWN}}}
    return src


def test_a_lane_the_run_never_forecasts_adds_its_actual_to_date_and_nothing_further_and_says_so():
    b = block(scoped())
    c = cell(b, "Alpha", "mqls")
    assert c["actual"] == 64 and c["forecast"] == 64 + 30.0
    scope = c["forecast_scope"]
    assert (scope["excluded"], scope["excluded_actual"]) == (["Alpha / Unknown"], 4)
    assert "4 to date" in scope["note"] and "nothing further" in scope["note"]
    assert [e["forecast"] for e in c["monthly"][6:8]] == [
        15.0,
        15.0,
    ]  # months ahead carry the covered lanes
    assert c["monthly_note"] is None or "forecast" not in c["monthly_note"]
    assert cell(b, "Alpha/Marketing", "mqls")["forecast_scope"] is None
    assert (
        cell(b, "total", "mqls")["forecast"] == 64 + 30.0 + 40 + 20.0
    )  # Alpha and Beta, Paid ahead only


def test_the_out_of_scope_lanes_own_row_has_actual_only_and_no_forecast_with_a_note_not_a_forecast_of_zero_more():
    c = cell(block(scoped()), "Alpha/Unknown/Unknown", "mqls")
    assert c["actual"] == 4 and c["forecast"] is None
    assert c["forecast_scope"]["excluded_actual"] == 4
    assert all(e["forecast"] is None for e in c["monthly"][6:])
    assert "does not cover" in c["monthly_note"]


def test_a_plan_over_lanes_the_plan_run_does_not_cover_sums_the_covered_ones_and_names_the_others():
    b = block(scoped())
    c = cell(b, "Alpha", "mqls")
    assert (c["plan"], c["plan_to_date"], c["plan_basis"]) == (300.0, 120.0, "implied")
    assert (
        c["plan_scope"]["excluded"] == ["Alpha / Unknown"]
        and "does not plan" in c["plan_scope"]["note"]
    )
    assert sum(e["plan"] for e in c["monthly"]) == pytest.approx(300.0)
    leaf = cell(b, "Alpha/Unknown/Unknown", "mqls")
    assert (
        leaf["plan"] is None
        and leaf["plan_basis"] == "absent"
        and "does not plan" in leaf["plan_note"]
    )
    assert cell(b, "Alpha/Marketing", "mqls")["plan_scope"] is None


def test_a_lane_that_is_in_scope_but_missing_a_month_still_nulls_the_parent_even_beside_an_out_of_scope_one():
    src = scoped()
    src["ahead_by_month"]["2025-08"][PAID]["mqls"] = None
    src["ahead"][PAID]["mqls"] = None
    c = cell(block(src), "Alpha", "mqls")
    assert (
        c["forecast"] is None
        and c["monthly"][6]["forecast"] is None
        and c["monthly"][7]["forecast"] is not None
    )
    assert "2025-08" in c["monthly_note"] and "Paid" in c["monthly_note"]


def test_the_review_scenarios_still_null_when_nothing_is_out_of_scope():
    b = block(without(sources(), "2025-08", "won_deals"))
    assert cell(b, "Alpha", "won_deals")["forecast"] is None
    assert cell(b, "Alpha", "won_deals")["forecast_scope"] is None
    assert (
        cell(b, "Alpha", "mqls")["forecast"] is None
    )  # Unknown has none and is not declared out of scope


def run_with(roles, mqls, unavailable=None):
    import numpy as np

    return SimpleNamespace(
        lanes=tuple(roles),
        mqls=np.array(mqls, dtype=float),
        unavailable=unavailable or {},
    )


def test_a_lane_is_out_of_scope_only_when_its_role_leaves_mqls_out_and_the_run_has_none_in_any_month():
    nan = float("nan")
    roles = {PAID: "mql", BDR: "bdr", UNKNOWN: "run_rate", BETA_PAID: "run_rate"}
    run = run_with(roles, [[1, 2], [nan, nan], [nan, nan], [3, nan]])
    assert funnel_data.out_of_scope(run, roles) == {
        "mqls": {BDR, UNKNOWN}
    }  # BETA_PAID has a figure in a month
    failed = run_with(roles, [[nan, nan]] * 4, {PAID: "no offers per MQL estimate"})
    assert funnel_data.out_of_scope(failed, roles) == {
        "mqls": {BDR, UNKNOWN, BETA_PAID}
    }  # PAID: an MQL lane
    listed = run_with(
        roles,
        [[1, 2], [nan, nan], [nan, nan], [nan, nan]],
        {UNKNOWN: "the run failed this lane"},
    )
    assert UNKNOWN not in funnel_data.out_of_scope(listed, roles)["mqls"]


def test_a_funnel_with_a_scoped_exclusion_passes_every_check():
    found = checks(block(scoped()))
    assert all(c["status"] in ("ok", "skipped") for c in found.values()), [c for c in found.values() if c["status"] == "failed"]  # fmt: skip
    assert found["funnel_forecast_scope_matches_children"]["status"] == "ok"
    assert found["funnel_children_sum_to_parent:mqls:forecast"]["status"] == "ok"


def test_a_scope_exclusion_that_does_not_match_the_children_fails():
    for field, change in (
        ("forecast_scope", {"excluded": [], "excluded_actual": 0, "note": "x"}),
    ):
        broken = copy.deepcopy(block(scoped()))
        cell(broken, "Alpha", "mqls")[field] = change
        assert (
            checks(broken)["funnel_forecast_scope_matches_children"]["status"]
            == "failed"
        )
    broken = copy.deepcopy(block(scoped()))
    cell(broken, "Alpha", "mqls")["forecast_scope"] = None
    assert (
        checks(broken)["funnel_forecast_scope_matches_children"]["status"] == "failed"
    )
    broken = copy.deepcopy(block(scoped()))
    cell(broken, "Alpha", "mqls")["plan_scope"] = None
    assert checks(broken)["funnel_plan_scope_matches_children"]["status"] == "failed"


def test_a_parent_forecast_that_leaves_out_the_excluded_actual_or_a_child_out_of_scope_with_a_figure_fails():
    broken = copy.deepcopy(block(scoped()))
    cell(broken, "Alpha", "mqls")["forecast"] -= 4
    assert (
        checks(broken)["funnel_children_sum_to_parent:mqls:forecast"]["status"]
        == "failed"
    )
    broken = copy.deepcopy(block(scoped()))
    cell(broken, "Alpha/Unknown/Unknown", "mqls")["monthly"][7]["forecast"] = 1.0
    assert (
        checks(broken)["funnel_forecast_scope_matches_children"]["status"] == "failed"
    )
    broken = copy.deepcopy(block(scoped()))
    cell(broken, "Alpha/Unknown/Unknown", "mqls")["forecast"] = (
        4  # a forecast of nothing further, claimed as scope
    )
    assert (
        checks(broken)["funnel_forecast_scope_matches_children"]["status"] == "failed"
    )


# ---- the checks ----------------------------------------------------------------------------------

GRID = {"Total": {"closed_to_date_cents": 500, "target_cents": 1800, "forecast_cents": 1950},
        "Alpha": {"closed_to_date_cents": 300, "target_cents": 1200, "forecast_cents": 1050},
        "Beta": {"closed_to_date_cents": 200, "target_cents": 600, "forecast_cents": 900}}  # fmt: skip


def checks(funnel, grid=GRID, deals=None, views=None):
    doc = {"funnel": funnel, "grid": grid, "deals": deals or screen_data.unavailable("none"),
           "evidence_by_item": views or {}, "meta": {"as_of": "2025-07-31"}}  # fmt: skip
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
    src["implied_by_month"] = {m: {l: {} for l in LANES} for m in YEAR}
    found = checks(funnel_data.funnel_block(src, [], set()))
    assert found["funnel_children_sum_to_parent:bookings:plan"]["status"] == "skipped"


def test_the_document_without_funnel_inputs_says_unavailable_and_adds_no_checks():
    assert screen_data.funnel_blocks(None, None, {}) == screen_data.unavailable(
        "the funnel's inputs were not supplied"
    )
    assert screen_data._funnel_checks({"funnel": screen_data.unavailable("x")}) == []


def test_every_new_check_passes_on_a_consistent_funnel_and_compared_something():
    found = checks(block())
    names = [
        n
        for n in found
        if n.startswith(("funnel_monthly", "funnel_source_group", "funnel_opportunity"))
    ]
    assert all(
        found[n]["status"] == "ok" for n in names if "plan_not_compared" not in n
    ), [
        found[n]
        for n in names
        if found[n]["status"] != "ok" and "plan_not_compared" not in n
    ]
    assert "funnel_opportunity_records_equal_opportunities_created" in names
    assert "funnel_source_group_leaves_equal_segment_leaves" in names
    assert (
        len(
            [
                n
                for n in names
                if n.startswith("funnel_source_group_children_sum_to_parent")
            ]
        )
        == 12
    )
    assert "funnel_monthly_actual_sums_to_actual:bookings" in names


def test_a_monthly_series_that_does_not_sum_to_its_cell_fails_the_named_check():
    for field, index, name in (
        ("actual", 0, "funnel_monthly_actual_sums_to_actual:won_deals"),
        ("forecast", 7, "funnel_monthly_closed_plus_ahead_sums_to_forecast:won_deals"),
        ("plan", 3, "funnel_monthly_plan_sums_to_plan:won_deals"),
    ):
        broken = copy.deepcopy(block())
        cell(broken, "Alpha/Marketing/Paid", "won_deals")["monthly"][index][field] += 1
        assert checks(broken)[name]["status"] == "failed", name


def test_a_monthly_child_that_does_not_add_to_its_parent_fails_the_per_month_check():
    broken = copy.deepcopy(block())
    cell(broken, "Alpha", "bookings")["monthly"][0]["actual"] += 5
    assert (
        checks(broken)["funnel_monthly_children_sum_to_parent:bookings:actual"][
            "status"
        ]
        == "failed"
    )


def test_source_group_children_and_leaves_are_checked():
    broken = copy.deepcopy(block())
    cell(broken, "group:Marketing", "won_deals")["actual"] += 1
    assert (
        checks(broken)["funnel_source_group_children_sum_to_parent:won_deals:actual"][
            "status"
        ]
        == "failed"
    )
    broken = copy.deepcopy(block())
    cell(broken, "group:Marketing/Beta/Paid", "mqls")["actual"] += 1
    assert (
        checks(broken)["funnel_source_group_leaves_equal_segment_leaves"]["status"]
        == "failed"
    )


def test_every_source_first_order_is_checked_for_children_leaves_and_total():
    found = checks(block())
    for order in ("source_group_source_segment", "source_segment", "segment_source"):
        names = [
            n for n in found if n.startswith(f"funnel_{order}_children_sum_to_parent")
        ]
        assert len(names) == 12 and all(
            found[n]["status"] in ("ok", "skipped") for n in names
        ), order  # a plan on mixed bases is said not compared, never failed
        assert found[f"funnel_{order}_forecast_scope_matches_children"]["status"] in (
            "ok",
            "skipped",
        )
    assert found["funnel_row_orders_leaves_equal_segment_leaves"]["status"] == "ok"
    assert found["funnel_row_orders_totals_equal_segment_total"]["status"] == "ok"


def test_a_source_first_row_that_does_not_add_up_or_differs_from_the_segment_orders_cell_fails():
    broken = copy.deepcopy(block())
    cell(broken, "source-segment:Paid", "won_deals")["actual"] += 1
    assert (
        checks(broken)["funnel_source_segment_children_sum_to_parent:won_deals:actual"][
            "status"
        ]
        == "failed"
    )
    broken = copy.deepcopy(block())
    cell(broken, "segment-source:Beta/Paid", "mqls")["actual"] += 1
    assert (
        checks(broken)["funnel_row_orders_leaves_equal_segment_leaves"]["status"]
        == "failed"
    )
    broken = copy.deepcopy(block())
    cell(broken, "source_group-source-segment:total", "bookings")["actual"] += 1
    assert (
        checks(broken)["funnel_row_orders_totals_equal_segment_total"]["status"]
        == "failed"
    )


def test_a_source_first_rows_records_must_match_its_opportunities_created():
    broken = copy.deepcopy(block())
    cell(broken, "source-segment:Paid", "opportunities_created")["actual"] += 1
    assert (
        checks(broken)["funnel_opportunity_records_equal_opportunities_created"][
            "status"
        ]
        == "failed"
    )


def test_a_plan_that_cannot_add_up_to_its_parts_is_said_not_compared_in_every_order_never_dropped():
    found = checks(block())
    for prefix in (
        "funnel",
        "funnel_source_group",
        "funnel_source_group_source_segment",
        "funnel_source_segment",
        "funnel_segment_source",
    ):
        mixed = [
            c
            for n, c in found.items()
            if n.startswith(f"{prefix}_plan_not_compared:")
            or (
                n.startswith(f"{prefix}_children_sum_to_parent:")
                and n.endswith(":plan")
                and c["status"] == "skipped"
            )
        ]
        assert mixed and all(c["status"] == "skipped" for c in mixed), prefix
        assert all("not expected to sum" in c["reason"] for c in mixed), prefix
    reason = (
        found["funnel_segment_source_plan_not_compared:bookings"]["reason"]
        if "funnel_segment_source_plan_not_compared:bookings" in found
        else found["funnel_segment_source_children_sum_to_parent:bookings:plan"][
            "reason"
        ]
    )
    assert (
        "stated or derived target" in reason
        and "implied by the plan's inputs" in reason
    )
    assert all(c["status"] in ("ok", "skipped") for c in found.values())


def test_the_monthly_plans_that_do_not_add_up_are_said_not_compared_too():
    found = checks(block())
    c = found["funnel_monthly_plan_not_compared:bookings"]
    assert c["status"] == "skipped" and "not expected to sum" in c["reason"]


def test_the_document_must_carry_all_five_orders_each_with_one_total_and_every_segment_source_leaf():
    name = "funnel_row_orders_are_complete"
    assert checks(block())[name]["status"] == "ok"
    gone = copy.deepcopy(block())
    gone["rows"] = [r for r in gone["rows"] if r["hierarchy"] != "source-segment"]
    assert checks(gone)[name]["status"] == "failed"
    short = copy.deepcopy(block())
    short["rows"] = [r for r in short["rows"] if r["id"] != "segment-source:Beta/Paid"]
    assert checks(short)[name]["status"] == "failed"
    twice = copy.deepcopy(block())
    twice["rows"].append(
        {
            **next(r for r in twice["rows"] if r["id"] == "source-segment:total"),
            "id": "source-segment:total2",
        }
    )
    assert checks(twice)[name]["status"] == "failed"
    extra = copy.deepcopy(block())
    extra["rows"].append({**extra["rows"][0], "id": "x:total", "hierarchy": "mystery"})
    assert checks(extra)[name]["status"] == "failed"


def test_a_missing_or_extra_opportunity_record_fails_the_count_check():
    name = "funnel_opportunity_records_equal_opportunities_created"
    short = copy.deepcopy(block())
    short["records"]["opportunities"].pop()
    assert checks(short)[name]["status"] == "failed"
    extra = copy.deepcopy(block())
    extra["records"]["opportunities"].append(
        {**extra["records"]["opportunities"][0], "id": "extra"}
    )
    assert checks(extra)[name]["status"] == "failed"


# ---- one real company ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def seed_one():
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    return screen_data.build(root, "demand_limited", 1)


def test_seed_one_funnel_reconciles_to_the_grid_and_the_deals(seed_one):
    names = [
        c
        for c in seed_one["checks"]
        if c["name"].startswith("funnel_") and not c["name"].startswith("funnel_facts_")
    ]
    assert len(names) == 142 and not [c for c in names if c["status"] == "failed"]
    not_compared = [c for c in names if c["status"] == "skipped"]
    assert len(not_compared) == 15 and all(c["reason"] for c in not_compared)
    assert (
        sum("not expected to sum" in c["reason"] for c in not_compared) == 14
    )  # a stated target above plans implied by the plan's inputs; the 15th has no annual MQL plan to compare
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
    shown = [c for r in seed_one["funnel"]["rows"] if r["hierarchy"] == "segment"
             for s in ("win_rate", "sales_cycle_median", "average_deal")
             if (c := r["cells"][s])["modeled"] is not None and c["evidence_id"]]  # fmt: skip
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
                  if r["level"] == "segment" and r["hierarchy"] == "segment"}  # fmt: skip
    assert by_segment == {"Enterprise": 35, "Mid-Market": 272, "SMB": 497}


def test_seed_one_monthly_series_tie_to_every_cell_and_enterprise_opportunities_are_35_over_six_months(
    seed_one,
):
    for r in seed_one["funnel"]["rows"]:
        for stage in ADDITIVE:
            c = r["cells"][stage]
            if c["actual"] is not None:
                assert sum(
                    e["actual"] for e in c["monthly"] if e["actual"] is not None
                ) == pytest.approx(c["actual"])
    enterprise = cell(seed_one["funnel"], "Enterprise", "opportunities_created")[
        "monthly"
    ]
    assert [e["actual"] for e in enterprise[:6]] == [3, 11, 11, 3, 4, 3]
    assert all(e["actual"] is None for e in enterprise[6:]) and all(
        e["forecast"] is None for e in enterprise[:6]
    )


def test_seed_one_total_bookings_monthly_plan_is_the_plans_months_and_sums_to_the_target(
    seed_one,
):
    c = cell(seed_one["funnel"], "total", "bookings")
    assert all(e["plan"] is not None for e in c["monthly"])
    assert (
        sum(e["plan"] for e in c["monthly"])
        == c["plan"]
        == seed_one["grid"]["Total"]["target_cents"]
    )


def test_seed_one_opportunity_records_are_the_counted_opportunities_by_segment_and_month(
    seed_one,
):
    records = seed_one["funnel"]["records"]["opportunities"]
    assert len(records) == 804 and len({r["id"] for r in records}) == 804
    assert {r["status"] for r in records} <= {"open", "won", "lost"}
    assert all(
        r["counted"] and "2025-02-01" <= r["counted"] <= "2025-07-31" for r in records
    )
    for r in records:
        assert r["closed"] is None if r["status"] == "open" else r["closed"] is not None
    months = {}
    for r in records:
        months[r["segment"], r["counted"][:7]] = (
            months.get((r["segment"], r["counted"][:7]), 0) + 1
        )
    enterprise = cell(seed_one["funnel"], "Enterprise", "opportunities_created")[
        "monthly"
    ]
    assert [months.get(("Enterprise", e["month"]), 0) for e in enterprise[:6]] == [
        e["actual"] for e in enterprise[:6]
    ]


def test_seed_one_source_group_rows_sum_and_their_leaves_are_the_segment_orders(
    seed_one,
):
    funnel = seed_one["funnel"]
    top = [
        r
        for r in funnel["rows"]
        if r["hierarchy"] == "source_group" and r["level"] == "source_group"
    ]
    assert [r["label"] for r in top] == ["Marketing", "Sales", "Partner", "Unknown"]
    for stage in ("won_deals", "bookings"):
        assert (
            sum(r["cells"][stage]["actual"] for r in top)
            == cell(funnel, "total", stage)["actual"]
        )


def test_seed_one_mqls_without_a_source_are_out_of_scope_and_every_other_mql_figure_is_stated(
    seed_one,
):
    funnel = seed_one["funnel"]
    total = cell(funnel, "total", "mqls")
    assert total["forecast"] == pytest.approx(4650.55688875705)
    assert total["forecast_scope"]["excluded_actual"] == 114
    assert sorted(total["forecast_scope"]["excluded"]) == [
        "Enterprise / Unknown",
        "Mid-Market / Unknown",
        "SMB / Unknown",
    ]
    assert [round(cell(funnel, s, "mqls")["plan"], 1) for s in ("Enterprise", "Mid-Market", "SMB")] == [107.5, 1777.0, 3162.1]  # fmt: skip
    leaf = cell(funnel, "Enterprise/Unknown/Unknown", "mqls")
    assert leaf["actual"] == 3 and leaf["forecast"] is None and leaf["plan"] is None
    assert cell(funnel, "Enterprise/Marketing", "mqls")["forecast_scope"] is None


def test_seed_one_source_first_rows_sum_to_the_segment_orders_figures_and_state_no_blended_rate(
    seed_one,
):
    funnel = seed_one["funnel"]
    sources = [
        r
        for r in funnel["rows"]
        if r["hierarchy"] == "source-segment" and r["level"] == "source"
    ]
    assert [r["label"] for r in sources] == ["Paid", "Events", "Inbound", "ABM", "BDR Outbound", "AE Self-Sourced", "Partner", "Unknown"]  # fmt: skip
    for stage in ("won_deals", "bookings", "opportunities_created"):
        assert (
            sum(r["cells"][stage]["actual"] for r in sources)
            == cell(funnel, "total", stage)["actual"]
        )
    for r in sources:
        kids = [k for k in funnel["rows"] if k["parent"] == r["id"]]
        assert r["cells"]["bookings"]["actual"] == sum(
            k["cells"]["bookings"]["actual"] for k in kids
        )
        for stage in ("win_rate", "sales_cycle_median"):
            c = r["cells"][stage]
            assert (
                "aggregate" in c
                and c["plan_note"] == "no plan at this level of detail"
                and (c["modeled"] is None) == (c["modeled_note"] is not None)
            )
        c = r["cells"][
            "mql_to_opportunity"
        ]  # the engine states this one per source: its value, or why it has none
        assert (c["modeled"] is not None) == (c["modeled_note"] is None)
    entries = {
        e["item_id"]: e for e in seed_one["bridge"]["Total"]["assumptions"]["items"]
    }
    stated = [
        r["cells"]["mql_to_opportunity"]
        for r in sources
        if r["cells"]["mql_to_opportunity"]["modeled"] is not None
    ]
    assert stated and all(
        c["modeled"] == entries[c["evidence_id"]]["evidence_value"] for c in stated
    )
    paid = sources[0]["cells"]
    assert paid["average_deal"]["actual"] == round(
        paid["bookings"]["actual"] / paid["won_deals"]["actual"]
    )
    ids = [r["id"] for r in funnel["rows"]]
    assert len(ids) == len(set(ids))


def test_seed_one_every_estimate_says_what_it_stands_on_and_the_source_level_rates_do_not_compare_with_the_plan(
    seed_one,
):
    funnel = seed_one["funnel"]
    paid = cell(funnel, "source-segment:Paid", "mql_to_opportunity")["evidence_scope"]
    assert paid["comparable"] is False and "same-month" in paid["comparable_reason"]
    assert paid["excluded"] == [
        {
            "lane": "Enterprise / Paid",
            "reason": "no MQLs in the window: this lane's demand is not MQL-driven",
        }
    ]
    assert paid["window"]["offers_per_mql_months"] == ["2024-06", "2025-05"]
    assert (
        cell(
            funnel, "source_group-source-segment:Marketing/Paid", "mql_to_opportunity"
        )["evidence_scope"]
        == paid
    )
    assert (
        cell(funnel, "source-segment:Events", "mql_to_opportunity")["evidence_scope"][
            "excluded"
        ]
        == []
    )
    cycle = cell(funnel, "Enterprise/Marketing", "sales_cycle_median")[
        "evidence_scope"
    ]  # the two older orders have the same case
    assert (
        cycle["comparable"] is False
        and "different statistics" in cycle["comparable_reason"]
    )
    assert (
        cell(funnel, "group:Marketing/Enterprise", "sales_cycle_median")[
            "evidence_scope"
        ]
        == cycle
    )
    assert (
        cell(funnel, "Enterprise/Marketing", "win_rate")["evidence_scope"]["comparable"]
        is None
    )
    for r in funnel["rows"]:
        for c in r["cells"].values():
            assert (c["evidence_scope"] is None) == (c["evidence_id"] is None), r["id"]


def test_seed_one_win_rate_and_cycle_are_stated_at_every_row_the_floors_allow_and_the_lane_checks_pass(
    seed_one,
):
    funnel = seed_one["funnel"]
    names = [c for c in seed_one["checks"] if c["name"].startswith("funnel_lane")]
    assert {c["name"] for c in names} >= set(LANE_CHECKS)
    assert all(c["status"] == "ok" for c in names), [
        c for c in names if c["status"] != "ok"
    ]
    lanes = {x["lane"]: x for x in funnel["lanes"]}
    assert len(lanes) == 24 and sum(x["win"] is not None for x in lanes.values()) == 21
    assert all(
        x["win"] is None and x["cycle"] is None
        for x in lanes.values()
        if x["source"] == "Unknown"
    )
    assert funnel["evidence_floors"] == {"deals": 30, "won_deals_for_cycle": 5}
    total = cell(funnel, "total", "win_rate")
    assert (
        total["aggregate"]["deals"] == total["basis"]["count"] == 2572
        and 0.24 < total["modeled"] < 0.25
    )
    assert (
        total["aggregate"]["left_out"]["deals"] >= 0
        and total["aggregate"]["left_out"]["lanes"]
    )
    stated = [c for r in funnel["rows"] for k, c in r["cells"].items() if k in ("win_rate", "sales_cycle_median") and "aggregate" not in c and c["evidence_id"]]  # fmt: skip
    assert len(stated) == 36 and {c["evidence_id"] for c in stated} <= set(
        seed_one["evidence_by_item"]
    )  # 18 cells, each in the two orders that have a segment by source group row
    thin = cell(funnel, "Enterprise/Marketing/Inbound", "win_rate")
    assert thin["modeled"] is None and thin["modeled_note"].startswith(
        "Too few deals for an estimate: 1 of the 30"
    )
    assert (
        cell(funnel, "Enterprise/Marketing/Paid", "win_rate")["aggregate"]["deals"] == 0
    )
