"""The forecast by vintage: the full-year forecast as it would have run on each earlier date.

The pure parts (dates, checks, the flag) run on hand-made blocks. The two generated-company tests (seed 1,
demand_limited, the fixture the bridge tests share) pin that the as-of vintage is the document's own run to the
cent, and that a vintage reads nothing recorded after its date.
"""

import copy
import inspect
import shutil
from datetime import date
from functools import cache

from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.scripts import forecast_vintages as fv
from engine.harness.scripts import report_common as rc
from engine.harness.scripts import screen_data as sd
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.records import extract_folder
from engine.harness.tests.generated_support import generated_dir

PARTS = (
    "booked_cents",
    "open_deals_cents",
    "lost_reopening_cents",
    "future_pipeline_cents",
)


# ---- the dates ------------------------------------------------------------------------------------


def test_the_vintages_are_the_freeze_and_each_month_end_extract_from_the_fiscal_year_start_to_the_as_of_date():
    extracts = [date(2025, 1, 24), date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 15),
                date(2025, 3, 31), date(2025, 7, 31), date(2025, 8, 31)]  # fmt: skip
    got = fv.vintage_dates(
        extracts, date(2025, 1, 24), date(2025, 2, 1), date(2025, 7, 31)
    )
    assert got == [
        date(2025, 1, 24),
        date(2025, 2, 28),
        date(2025, 3, 31),
        date(2025, 7, 31),
    ]


def test_a_freeze_that_is_not_an_extract_still_leads_and_is_never_listed_twice():
    got = fv.vintage_dates(
        [date(2025, 2, 28)], date(2025, 1, 24), date(2025, 2, 1), date(2025, 2, 28)
    )
    assert got == [date(2025, 1, 24), date(2025, 2, 28)]
    got = fv.vintage_dates(
        [date(2025, 1, 24), date(2025, 2, 28)],
        date(2025, 1, 24),
        date(2025, 2, 1),
        date(2025, 2, 28),
    )
    assert got == [date(2025, 1, 24), date(2025, 2, 28)]


# ---- the checks -----------------------------------------------------------------------------------


def vintage_row(as_of, **seg):
    """A vintage whose segments hold the given parts (booked, open, lost, future); the total is their sum."""
    segments = {}
    for name, (b, o, l, f) in seg.items():
        segments[name] = {"forecast_cents": b + o + l + f, "booked_cents": b, "open_deals_cents": o,
                          "lost_reopening_cents": l, "future_pipeline_cents": f, "target_cents": 1000}  # fmt: skip
    total = {
        k: sum(s[k] for s in segments.values())
        for k in (*PARTS, "forecast_cents", "target_cents")
    }
    for s in segments.values():
        s["lanes_without_future"] = []
    return {"as_of": as_of, "total": total, "segments": segments,
            "lanes_without_future": [], "complete": True}  # fmt: skip


def hand_doc():
    """A document's grid and composition for two segments, and the block whose last vintage matches them."""
    last = vintage_row("2025-07-31", A=(100, 50, 5, 20), B=(10, 20, 1, 4))
    doc = {"grid": {}, "forecast_composition": {}}
    for name, row in (*last["segments"].items(), ("Total", last["total"])):
        doc["grid"][name] = {
            "forecast_cents": row["forecast_cents"],
            "target_cents": row["target_cents"],
        }
        doc["forecast_composition"][name] = {
            "closed_to_date_cents": row["booked_cents"] - 3
            if name != "B"
            else row["booked_cents"],
            "part_month_actual_cents": 3 if name != "B" else 0,
            "from_open_deals_cents": row["open_deals_cents"],
            "from_lost_deals_reopening_cents": row["lost_reopening_cents"],
            "from_future_pipeline_not_yet_created_cents": row["future_pipeline_cents"],
        }
    doc["forecast_composition"]["Total"]["closed_to_date_cents"] = 110 - 3
    doc["forecast_composition"]["Total"]["part_month_actual_cents"] = 3
    first = vintage_row("2025-01-24", A=(0, 90, 5, 40), B=(0, 25, 1, 8))
    return doc, {"basis": "x", "fiscal_year": 2025, "vintages": [first, last]}


def failing(checks):
    return sorted(c["name"] for c in checks if not c["ok"])


def test_a_consistent_block_passes_every_check():
    doc, block = hand_doc()
    checks = fv.vintage_checks(block, doc)
    assert checks and not failing(checks), failing(checks)


def test_parts_that_miss_their_total_fail_per_vintage_and_segment():
    doc, block = hand_doc()
    block["vintages"][0]["segments"]["A"]["open_deals_cents"] += 1
    assert any(
        n.startswith("vintage_parts_sum_to_forecast")
        and "2025-01-24" in n
        and n.endswith(":A")
        for n in failing(fv.vintage_checks(block, doc))
    )


def test_segments_that_miss_the_total_fail():
    doc, block = hand_doc()
    block["vintages"][0]["total"]["forecast_cents"] += 1
    assert any(
        n.startswith("vintage_segments_sum_to_total")
        for n in failing(fv.vintage_checks(block, doc))
    )


def test_a_last_vintage_that_differs_from_the_main_run_fails_by_segment_and_part():
    doc, block = hand_doc()
    block["vintages"][-1]["segments"]["B"]["open_deals_cents"] += 1
    block["vintages"][-1]["segments"]["B"]["forecast_cents"] += 1
    block["vintages"][-1]["total"]["open_deals_cents"] += 1
    block["vintages"][-1]["total"]["forecast_cents"] += 1
    names = failing(fv.vintage_checks(block, doc))
    assert "last_vintage_equals_main_run:B:open_deals_cents" in names
    assert "last_vintage_equals_main_run:B:forecast_cents" in names
    assert "last_vintage_equals_main_run:A:open_deals_cents" not in names


def test_dates_must_increase_strictly_and_never_pass_the_as_of_date():
    doc, block = hand_doc()
    block["vintages"][0]["as_of"] = "2025-07-31"
    assert "vintage_dates_strictly_increase" in failing(fv.vintage_checks(block, doc))
    doc, block = hand_doc()
    block["vintages"][-1]["as_of"] = "2025-08-31"
    names = failing(fv.vintage_checks(block, doc, as_of="2025-07-31"))
    assert "vintage_dates_never_pass_as_of" in names


def test_the_last_vintage_must_be_dated_the_documents_as_of_date():
    doc, block = hand_doc()
    assert "last_vintage_is_as_of_date" not in failing(
        fv.vintage_checks(block, doc, as_of="2025-07-31")
    )
    block["vintages"][-1]["as_of"] = "2025-06-30"
    assert "last_vintage_is_as_of_date" in failing(
        fv.vintage_checks(block, doc, as_of="2025-07-31")
    )


def test_a_completeness_flag_that_contradicts_the_lanes_fails():
    doc, block = hand_doc()
    block["vintages"][0]["complete"] = False
    names = failing(fv.vintage_checks(block, doc))
    assert "vintage_complete_matches_lanes:2025-01-24" in names
    doc, block = hand_doc()
    block["vintages"][0]["segments"]["A"]["lanes_without_future"] = [
        "segment=A;source=X"
    ]
    assert "vintage_complete_matches_lanes:2025-01-24" in failing(
        fv.vintage_checks(block, doc)
    )


def test_an_early_vintage_without_a_future_production_estimate_names_its_lanes_and_is_incomplete(
    monkeypatch,
):
    from types import SimpleNamespace

    import numpy as np

    lane_a, lane_b = "segment=A;source=Web", "segment=A;source=Paid"
    b = SimpleNamespace(
        fiscal_year=2025,
        by_lane=[SimpleNamespace(lane="segment=A", target_cents=1000)],
    )
    zero = {"open_cents": 5, "lost_reopening_cents": 1, "not_yet_created_cents": 0}

    def run(_b, _state, when, _horizon):
        gone = {lane_b: "no estimate"} if when < date(2025, 3, 1) else {}
        return SimpleNamespace(
            actual_bookings_cents=np.zeros((2, 1), dtype=int), actual_months=["2025-01"],
            lanes=[lane_b, lane_a], unavailable=gone,
        )  # fmt: skip

    def composition(_b, fc, _when):
        return {
            "A": {
                **zero,
                "lanes_without_future": [x for x in fc.lanes if x in fc.unavailable],
            }
        }

    monkeypatch.setattr(sd, "_fiscal_months", lambda _b: ["2025-01"])
    monkeypatch.setattr(sd, "_second_d_run", run)
    monkeypatch.setattr(sd, "_composition", composition)
    monkeypatch.setattr(sd, "_segment_rows", lambda lanes, lane: [0, 1])
    monkeypatch.setattr(fv, "_cell_cents", lambda fc, rows, m: 6)
    early = fv.vintage(None, date(2025, 1, 24), b, state=object())
    late = fv.vintage(None, date(2025, 5, 31), b, state=object())
    assert early["complete"] is False
    assert early["segments"]["A"]["lanes_without_future"] == [lane_b]
    assert early["lanes_without_future"] == [lane_b]
    assert late["complete"] is True
    assert late["segments"]["A"]["lanes_without_future"] == []
    assert late["lanes_without_future"] == []
    assert "missing from" in fv.BASIS


# ---- the flag -------------------------------------------------------------------------------------


def test_the_block_is_built_by_default_and_can_be_switched_off():
    assert inspect.signature(sd.assemble).parameters["vintages"].default is None
    assert inspect.signature(sd.build).parameters["vintages"].default is True
    parse = sd.parser().parse_args
    base = ["--variant", sd.VARIANTS[0], "--seed", "1", "--workdir", "w", "--out", "o"]
    assert parse(base).vintages is True
    assert parse([*base, "--vintages"]).vintages is True
    assert parse([*base, "--no-vintages"]).vintages is False


def test_assemble_adds_the_block_only_when_given_one():
    from engine.harness.tests.test_screen_data import small_doc

    assert "forecast_vintages" not in small_doc()
    from engine.harness.tests.test_document_blocks import vintages_matching

    block = vintages_matching(small_doc())
    doc = sd.assemble(*_small_args(), vintages=block)
    assert doc["forecast_vintages"] == block


def _small_args():
    from engine.harness.tests import test_screen_data as t

    return (
        t.meta(),
        t.small_bridge(),
        t.BOOK,
        t.evidence_input(),
        t.SOURCES,
        t.explore_input(),
    )


# ---- generated company ----------------------------------------------------------------------------

VARIANT, SEED = "demand_limited", 1


@cache
def company():
    return generated_dir(CompanyParams.for_variant(VARIANT), SEED)


@cache
def main_run():
    """The document's own run at mid-year: the bridge, the second D run and its composition."""
    root = company()
    freeze, mid, plan = (
        rc.build_state(root, rc.PLAN_DATE),
        rc.build_state(root, rc.MID_YEAR),
        rc.read_plan(root),
    )
    b = gap_bridge(freeze, mid, plan, rc.MID_YEAR, ForecastOptions())
    fc = sd._second_d_run(b, mid)
    return b, sd._composition(b, fc)


def main_doc_view(b, comp):
    """The grid and composition the document would hold for this run, from the document's own builders."""
    grid = sd.grid_blocks(
        b, {**{x.lane: _book(b, x.lane) for x in b.by_lane}, "Total": _book(b, None)}
    )
    return {"grid": grid, "forecast_composition": sd.composition_blocks(comp, grid)}


def _book(b, lane):
    closed = {p.lane: p.closed_cents for p in b.phasing}
    return {"closed_cents": sum(closed.values()) if lane is None else closed[lane],
            "open_count": 0, "open_amount_known_cents": 0, "open_missing_amount": 0}  # fmt: skip


def test_the_as_of_vintage_equals_the_documents_run_per_segment_and_part():
    b, comp = main_run()
    doc = main_doc_view(b, comp)
    block = {"basis": "x", "fiscal_year": b.fiscal_year,
             "vintages": [fv.vintage(company(), rc.MID_YEAR, b)]}  # fmt: skip
    assert block["vintages"][0]["as_of"] == str(rc.MID_YEAR)
    checks = [
        c
        for c in fv.vintage_checks(block, doc)
        if c["name"].startswith("last_vintage_equals_main_run")
    ]
    assert checks and not failing(checks), failing(checks)
    for seg, row in block["vintages"][0]["segments"].items():
        assert row["forecast_cents"] == doc["grid"][seg]["forecast_cents"]
        assert row["target_cents"] == doc["grid"][seg]["target_cents"]
    assert (
        block["vintages"][0]["total"]["forecast_cents"]
        == doc["grid"]["Total"]["forecast_cents"]
    )


def test_a_vintage_reads_nothing_recorded_after_its_date(tmp_path):
    b, _ = main_run()
    early = date(2025, 3, 31)
    clean = fv.vintage(company(), early, b)
    # a copy of the company whose every later extract is garbage, and another whose later extracts are gone
    garbled, removed = tmp_path / "garbled", tmp_path / "removed"
    for dest in (garbled, removed):
        shutil.copytree(company(), dest)
    later = [d for d in rc.extract_dates(company()) if d > early]
    assert later
    for d in later:
        for f in extract_folder(garbled, d).rglob("*"):
            if f.is_file():
                f.write_bytes(b"\x00corrupt\xff" * 8)
        shutil.rmtree(extract_folder(removed, d))
    assert fv.vintage(garbled, early, b) == clean
    assert fv.vintage(removed, early, b) == clean


def test_the_block_lists_vintages_oldest_first_in_integer_cents_and_passes_its_own_checks():
    b, comp = main_run()
    block = fv.forecast_vintages_block(company(), b)
    dates = [v["as_of"] for v in block["vintages"]]
    assert dates == sorted(set(dates)) and dates[0] == b.freeze and dates[-1] == b.as_of
    assert block["fiscal_year"] == b.fiscal_year and "re-estimation" in block["basis"]
    assert all(
        isinstance(x, int)
        for v in block["vintages"]
        for x in (*v["total"].values(),)
        if not isinstance(x, str)
    )
    checks = fv.vintage_checks(block, main_doc_view(b, comp), as_of=b.as_of)
    assert not failing(checks), failing(checks)
    assert copy.deepcopy(block) == block  # plain data
