"""The deal registry: every deal of the as-of state once, with its current attributes, the cohort fields the lane
counts come from, its recorded history and its canonical events.

The pure parts (cohort rows, rows, checks, the flag) run on hand-made inputs. Two generated-company tests (seed 1,
demand_limited, the fixture the forecast-vintage tests share) pin the block against the real record and the real lane
counts.
"""

import copy
import inspect
import json
from datetime import date, datetime
from functools import cache
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.planning.incidence import CREATION, Observations
from engine.harness.scripts import deal_registry as dr
from engine.harness.scripts import overview_data as od
from engine.harness.scripts import screen_data as sd
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

AS_OF = date(2025, 7, 31)
A, B = "segment=Ent;source=Paid", "segment=Mid;source=Web"


def failing(checks):
    return sorted(c["name"] for c in checks if c["status"] == "failed")


# ---- the cohort -----------------------------------------------------------------------------------


def hand_observations():
    """Three creation-cohort rows (won, lost, censored) and a landmark row that is not part of the cohort."""
    ids = np.array(["d1", "d2", "d3", "d4"], dtype=object)
    created = np.array(
        ["2025-01-10", "2025-02-01", "2025-03-05", "2025-01-01"], dtype="datetime64[D]"
    )
    labels = ("Discovery", "unknown", CREATION)
    return (
        SimpleNamespace(deal_ids=ids, created=created),
        Observations(
            deal=np.array([0, 1, 2, 3]), seq=np.array([1, 1, 1, 1]), lane=np.array([0, 1, 1, 0]),
            stage=np.array([2, 2, 2, 0]), age_group=np.array([-1, -1, -1, 0]),
            landmark=np.array(["2025-01-10", "2025-02-01", "2025-03-05", "2025-02-28"], dtype="datetime64[D]"),
            time=np.array([30, 12, 100, 5]), event=np.array([1, 2, 0, 1]),
            lanes=(A, B), stage_labels=labels, age_labels=("0-30",),
            censor_date=np.datetime64("2025-07-31"),
        ),
    )  # fmt: skip


def test_the_cohort_is_the_creation_rows_with_their_outcome_and_end_date():
    deals, obs = hand_observations()
    assert dr.creation_cohort(obs, deals) == {
        "d1": (A, "won", date(2025, 2, 9)),
        "d2": (B, "lost", date(2025, 2, 13)),
        "d3": (B, "unresolved", date(2025, 6, 13)),
    }


def test_the_cohort_counts_are_the_counts_the_funnel_reads_back():
    deals, obs = hand_observations()
    counted = {}
    for lane, outcome, _ in dr.creation_cohort(obs, deals).values():
        row = counted.setdefault(
            lane, dict.fromkeys(("deals", "won", "lost", "unresolved"), 0)
        )
        row["deals"] += 1
        row[outcome] += 1
    assert counted == sd._lane_cohorts(obs)


# ---- the rows -------------------------------------------------------------------------------------


def deal(id, lane, events, points=()):
    return od.Deal(id, tuple(events), tuple(points), (), lane)


def at(day, hour=0):
    return datetime(2025, *day, hour)


def hand_sources():
    latest = [
        od.Latest("d3", "Closed Won", date(2025, 6, 1), 120000),
        od.Latest("d1", "Proposal", date(2025, 9, 30), 50000),
        od.Latest("d2", "Closed Lost", date(2025, 3, 1), None),
        od.Latest("d4", "Discovery", None, None),
    ]
    deals = {
        "d1": deal("d1", A, [(date(2025, 1, 10), "admission")], [(date(2025, 1, 10), 50000, date(2025, 9, 30))]),
        "d2": deal("d2", B, [(date(2025, 2, 1), "admission"), (date(2025, 2, 13), "loss")], [(date(2025, 2, 1), None, date(2025, 3, 1))]),
        "d3": deal("d3", A, [(date(2025, 3, 5), "admission"), (date(2025, 6, 3), "win")], [(date(2025, 3, 5), 100000, date(2025, 6, 1)), (date(2025, 6, 3), 120000, date(2025, 6, 1))]),
    }  # fmt: skip
    flow = [
        ("d3", "win", date(2025, 6, 3), -1, at((6, 4), 9), []),
        ("d3", "admission", date(2025, 3, 5), 1, at((3, 5), 9), []),
        ("d2", "loss", date(2025, 2, 13), -1, at((2, 14), 9), []),
        ("d2", "reopened", date(2025, 2, 20), 1, at((2, 20), 9), []),
        ("d2", "deleted", date(2025, 3, 2), 0, at((3, 3), 9), ["deletion_time_upper_bound"]),
        ("d2", "reopened", date(2025, 3, 9), 1, at((3, 9), 9), ["restored"]),
        ("d2", "loss", date(2025, 3, 20), -1, at((3, 21), 9), []),
        ("zz", "win", date(2025, 3, 20), -1, at((3, 21), 9), []),  # not a deal of the state
    ]  # fmt: skip
    images = [
        ("d1", "h2", at((2, 3), 11), "Proposal", 500.0, date(2025, 9, 30)),
        ("d1", "h1", at((1, 10), 11), "Discovery", None, date(2025, 8, 31)),
        ("d3", "h5", at((6, 4), 9), "Closed Won", 1200.0, date(2025, 6, 1)),
        ("d3", "h4", at((6, 4), 9), "Negotiation", 1200.0, date(2025, 6, 1)),  # the same instant: the row id orders
        ("d2", "h3", at((2, 1), 9), "Discovery", 0.29, date(2025, 3, 1)),
        ("d2", "h6", at((2, 13), 9), "Closed Lost", None, date(2025, 3, 1)),
        ("d9", "hx", at((2, 1), 9), "Discovery", 1.0, None),  # not a deal of the state
    ]  # fmt: skip
    cohort = {
        "d1": (A, "unresolved", date(2025, 7, 31)),
        "d3": (A, "won", date(2025, 6, 1)),
    }
    return latest, deals, flow, images, cohort


@cache
def hand_block():
    latest, deals, flow, images, cohort = hand_sources()
    window = {
        "created_after": "2025-01-01",
        "created_through": "2025-07-31",
        "recency_months": 7,
    }
    return dr.registry_block(AS_OF, latest, deals, flow, images, cohort, window)


def rows():
    return {r["id"]: r for r in dr.deal_rows(hand_block())}


def test_every_state_deal_appears_once_in_id_order_and_nothing_else_does():
    ids = [r[0] for r in hand_block()["deals"]]
    assert ids == ["d1", "d2", "d3", "d4"]


def test_current_attributes_are_the_record_at_the_as_of_date():
    d1, d2, d4 = rows()["d1"], rows()["d2"], rows()["d4"]
    assert (d1["status"], d1["stage"], d1["amount_cents"], d1["created"]) == (
        "open",
        "Proposal",
        50000,
        "2025-01-10",
    )
    assert d1["close_date"] == "2025-09-30" and d1["closed_on"] is None
    assert (d2["status"], d2["amount_cents"]) == ("lost", None)
    assert (
        d4["status"] == "open"
        and d4["lane_at_creation"] is None
        and d4["created"] is None
    )  # no history of its own


def test_a_closed_deal_carries_the_recorded_close_date_and_the_effective_close_apart():
    d3 = rows()["d3"]
    assert d3["status"] == "won"
    assert d3["close_date"] == "2025-06-01"  # the CloseDate field as recorded
    assert (
        d3["closed_on"] == "2025-06-03"
    )  # the day the closing counts, from the canonical event


def test_the_lane_table_names_each_lane_once_and_deals_point_at_it():
    block = hand_block()
    lanes = block["lanes"]
    assert [x["lane"] for x in lanes] == sorted({x["lane"] for x in lanes}) and len(
        lanes
    ) == 2
    by_lane = {x["lane"]: x for x in lanes}
    assert (
        by_lane[A]["segment"] == "Ent"
        and by_lane[A]["source"] == "Paid"
        and "source_group" in by_lane[A]
    )
    assert (
        lanes[rows()["d1"]["lane_at_creation"]]["lane"] == A
        and lanes[rows()["d2"]["lane_at_creation"]]["lane"] == B
    )


def test_the_lane_is_the_lane_at_creation_and_is_the_cohort_lane_for_a_cohort_deal():
    block = hand_block()
    assert "lane" not in block["columns"] and "lane_at_creation" in block["columns"]
    assert "creation" in block["definitions"]["lane_at_creation"]
    assert "cohort_lane" in block["definitions"]["lane_at_creation"]
    assert "current lane" not in json.dumps(block["definitions"]) + block["basis"]
    for r in rows().values():
        if r["cohort_lane"] is not None:
            assert r["lane_at_creation"] == r["cohort_lane"]
    assert rows()["d2"]["lane_at_creation"] is not None
    assert (
        rows()["d2"]["cohort_lane"] is None
    )  # a non-cohort deal keeps its creation lane


def test_cohort_fields_are_apart_from_current_attributes():
    d3, d4 = rows()["d3"], rows()["d4"]
    assert (d3["cohort_outcome"], d3["cohort_end"]) == ("won", "2025-06-01")
    assert (
        rows()["d1"]["cohort_outcome"] == "unresolved"
        and rows()["d1"]["cohort_end"] == "2025-07-31"
    )
    assert (d4["cohort_lane"], d4["cohort_outcome"], d4["cohort_end"]) == (
        None,
        None,
        None,
    )  # not in the cohort


def test_recorded_history_keeps_the_full_timestamp_the_row_id_and_orders_by_both():
    d1, d3 = rows()["d1"], rows()["d3"]
    assert d1["images"] == [
        ["2025-01-10T11:00:00", "h1", "Discovery", None, "2025-08-31"],
        ["2025-02-03T11:00:00", "h2", "Proposal", 50000, "2025-09-30"],
    ]  # fmt: skip
    assert [i[1] for i in d3["images"]] == ["h4", "h5"]
    assert (
        rows()["d2"]["images"][0][3] == 29
    )  # dollars become whole cents, rounded not truncated
    assert rows()["d4"]["images"] == []


def test_canonical_events_are_the_flows_closings_reopenings_deletions_and_restorations():
    assert [(e[0], e[1]) for e in rows()["d2"]["events"]] == [
        ("close_lost", "2025-02-13"), ("reopen", "2025-02-20"), ("delete", "2025-03-02"),
        ("restore", "2025-03-09"), ("close_lost", "2025-03-20"),
    ]  # fmt: skip
    assert rows()["d2"]["events"][2] == [
        "delete",
        "2025-03-02",
        "2025-03-03T09:00:00",
        0,
        ["deletion_time_upper_bound"],
    ]
    assert (
        rows()["d1"]["events"] == []
    )  # an admission is the creation, not an event of its own
    assert [e[0] for e in rows()["d3"]["events"]] == ["close_won"]


@pytest.mark.parametrize(
    "event, flags, kind",
    [("win", [], "close_won"), ("loss", [], "close_lost"), ("reopened", [], "reopen"),
     ("reopened", ["restored"], "restore"), ("deleted", ["deletion_time_upper_bound"], "delete")],
)  # fmt: skip
def test_event_names(event, flags, kind):
    assert dr.event_kind(event, flags) == kind


def test_the_block_is_plain_json_data_with_its_columns_named_once():
    block = hand_block()
    assert json.loads(json.dumps(block)) == block
    assert all(len(r) == len(block["columns"]) for r in block["deals"])
    assert block["as_of"] == "2025-07-31" and block["basis"] and block["definitions"]


def test_closed_on_is_the_last_counted_closing_not_a_zero_delta_repeat():
    latest, deals, _flow, _images, cohort = hand_sources()
    deals["d3"] = deal(
        "d3", A, [(date(2025, 3, 5), "admission"), (date(2025, 2, 1), "win")]
    )
    flow = [
        ("d3", "win", date(2025, 2, 1), -1, at((2, 2), 9), []),
        ("d3", "win", date(2025, 3, 1), 0, at((3, 2), 9), ["contradictory_boundary"]),
    ]  # fmt: skip
    block = dr.registry_block(AS_OF, latest, deals, flow, [], cohort, {})
    d3 = {r["id"]: r for r in dr.deal_rows(block)}["d3"]
    assert d3["status"] == "won" and d3["closed_on"] == "2025-02-01"
    assert [e[:2] for e in d3["events"]] == [["close_won", "2025-02-01"], ["close_won", "2025-03-01"]]  # fmt: skip
    assert d3["events"][1][4] == ["contradictory_boundary"]


# ---- the checks -----------------------------------------------------------------------------------


def hand_doc(block=None):
    block = block or hand_block()
    counts = {}
    for r in dr.deal_rows(block):
        if r["cohort_lane"] is not None:
            lane = block["lanes"][r["cohort_lane"]]["lane"]
            c = counts.setdefault(
                lane, dict.fromkeys(("deals", "won", "lost", "unresolved"), 0)
            )
            c["deals"] += 1
            c[r["cohort_outcome"]] += 1
    return {
        "meta": {"as_of": block["as_of"]},
        "funnel": {"lanes": [{"lane": k, **v} for k, v in counts.items()]},
        "deals": {"closed_won": [{"id": "d3"}], "open": [{"id": "d1"}]},
        "history": {"deal_index": [{"id": "d2"}]},
    }


STATE = ["d1", "d2", "d3", "d4"]


def test_a_consistent_registry_passes_every_check():
    checks = dr.registry_checks(hand_block(), hand_doc(), STATE)
    assert checks and not failing(checks), failing(checks)


def test_a_deal_missing_from_or_extra_to_the_state_fails():
    assert "registry_has_every_state_deal_once" in failing(
        dr.registry_checks(hand_block(), hand_doc(), [*STATE, "d5"])
    )
    assert "registry_has_every_state_deal_once" in failing(
        dr.registry_checks(hand_block(), hand_doc(), STATE[:3])
    )
    assert "registry_count_equals_state_count" in failing(
        dr.registry_checks(hand_block(), hand_doc(), STATE[:3])
    )


def test_a_repeated_or_misordered_id_fails():
    block = copy.deepcopy(hand_block())
    block["deals"].append(list(block["deals"][0]))
    names = failing(dr.registry_checks(block, hand_doc(), STATE))
    assert (
        "registry_has_every_state_deal_once" in names
        and "registry_deals_in_id_order" in names
    )


def test_a_cohort_that_misses_a_lanes_published_count_fails_for_that_lane_only():
    doc = hand_doc()
    doc["funnel"]["lanes"][0]["won"] += 1
    bad = failing(dr.registry_checks(hand_block(), doc, STATE))
    assert bad == [
        f"registry_cohort_equals_lane_count:{doc['funnel']['lanes'][0]['lane']}"
    ]


def test_a_published_lane_with_no_cohort_rows_fails_unless_it_published_none():
    doc = hand_doc()
    doc["funnel"]["lanes"].append(
        {"lane": "segment=X;source=Y", "deals": 2, "won": 1, "lost": 0, "unresolved": 1}
    )
    assert failing(dr.registry_checks(hand_block(), doc, STATE)) == [
        "registry_cohort_equals_lane_count:segment=X;source=Y"
    ]
    doc["funnel"]["lanes"][-1].update(deals=0, won=0, unresolved=0)
    assert not failing(dr.registry_checks(hand_block(), doc, STATE))


def test_the_last_image_must_equal_the_current_stage_amount_and_close_date_each_on_its_own():
    block = copy.deepcopy(hand_block())
    d1 = next(r for r in block["deals"] if r[0] == "d1")
    cols = {c: i for i, c in enumerate(block["columns"])}
    d1[cols["stage"]] = "Negotiation"
    assert failing(dr.registry_checks(block, hand_doc(block), STATE)) == [
        "registry_last_image_equals_current:stage"
    ]
    d1[cols["amount_cents"]] += 1
    d1[cols["close_date"]] = "2025-10-01"
    assert failing(dr.registry_checks(block, hand_doc(block), STATE)) == [
        "registry_last_image_equals_current:amount_cents",
        "registry_last_image_equals_current:close_date",
        "registry_last_image_equals_current:stage",
    ]


def test_the_status_is_not_compared_with_the_stage_by_the_image_checks():
    block = copy.deepcopy(hand_block())
    cols = {c: i for i, c in enumerate(block["columns"])}
    d2 = next(r for r in block["deals"] if r[0] == "d2")
    d2[cols["status"]] = (
        "open"  # a closed-lost stage under an open commercial status (the closing is not yet effective)
    )
    assert not failing(dr.registry_checks(block, hand_doc(block), STATE))


def test_history_must_be_strictly_ordered_and_never_pass_the_as_of_date():
    block = copy.deepcopy(hand_block())
    cols = {c: i for i, c in enumerate(block["columns"])}
    d1 = next(r for r in block["deals"] if r[0] == "d1")
    d1[cols["images"]].reverse()
    assert "registry_history_strictly_ordered" in failing(
        dr.registry_checks(block, hand_doc(block), STATE)
    )
    block = copy.deepcopy(hand_block())
    d1 = next(r for r in block["deals"] if r[0] == "d1")
    d1[cols["images"]][-1][0] = "2025-08-01T00:00:00"
    names = failing(dr.registry_checks(block, hand_doc(block), STATE))
    assert "registry_history_never_passes_as_of" in names
    block = copy.deepcopy(hand_block())
    d1 = next(r for r in block["deals"] if r[0] == "d1")
    d1[cols["images"]][1][:2] = d1[cols["images"]][0][
        :2
    ]  # the same instant and the same id twice
    assert "registry_history_strictly_ordered" in failing(
        dr.registry_checks(block, hand_doc(block), STATE)
    )


def test_every_deal_of_the_deals_block_and_the_deal_index_must_be_in_the_registry():
    doc = hand_doc()
    doc["deals"]["open"].append({"id": "d7"})
    doc["history"]["deal_index"].append({"id": "d8"})
    names = failing(dr.registry_checks(hand_block(), doc, STATE))
    assert names == [
        "registry_has_every_deal_block_deal",
        "registry_has_every_deal_index_deal",
    ]


def test_an_unavailable_deals_block_or_index_is_skipped_not_passed():
    doc = hand_doc()
    doc["deals"] = {"status": "unavailable", "reason": "x"}
    doc["history"] = {"status": "unavailable", "reason": "x"}
    by = {c["name"]: c for c in dr.registry_checks(hand_block(), doc, STATE)}
    assert by["registry_has_every_deal_block_deal"]["status"] == "skipped"
    assert by["registry_has_every_deal_index_deal"]["status"] == "skipped"


def test_the_block_states_every_cohort_deal_per_lane_and_in_total_even_one_outside_the_state():
    latest, deals, flow, images, cohort = hand_sources()
    other = "segment=Z;source=Q"
    cohort = {
        **cohort,
        "d9": (other, "lost", date(2025, 2, 2)),
    }  # a cohort deal the state does not hold
    window = {
        "created_after": "2025-01-01",
        "created_through": "2025-07-31",
        "recency_months": 7,
    }
    block = dr.registry_block(AS_OF, latest, deals, flow, images, cohort, window)
    assert block["cohort"]["deals"] == 3
    assert block["cohort"]["deals_by_lane"] == {A: 2, other: 1}
    assert {k: v for k, v in block["cohort"].items() if k in window} == window


def test_every_cohort_deal_must_be_placed_on_a_registry_row():
    block = copy.deepcopy(hand_block())
    block["cohort"]["deals"] += 1
    block["cohort"]["deals_by_lane"][A] += 1  # a cohort deal with no row
    assert "registry_cohort_total_equals_rows" in failing(
        dr.registry_checks(block, hand_doc(block), STATE)
    )
    block = copy.deepcopy(hand_block())
    block["cohort"]["deals"] += 1  # the by-lane figures no longer add up to the total
    assert "registry_cohort_by_lane_sums_to_total" in failing(
        dr.registry_checks(block, hand_doc(block), STATE)
    )


def test_cohort_deals_in_a_lane_the_funnel_does_not_list_are_counted_explicitly():
    block = copy.deepcopy(hand_block())
    doc = hand_doc(block)
    doc["funnel"]["lanes"] = []  # the funnel lists no lane at all
    checks = {c["name"]: c for c in dr.registry_checks(block, doc, STATE)}
    assert checks["registry_cohort_outside_listed_lanes_equals_rows"]["status"] == "ok"
    assert not failing(checks.values()), failing(checks.values())
    block["cohort"]["deals_by_lane"][A] += 1
    block["cohort"]["deals"] += 1
    assert "registry_cohort_outside_listed_lanes_equals_rows" in failing(
        dr.registry_checks(block, doc, STATE)
    )


def test_a_listed_lane_is_not_double_counted_by_the_outside_check():
    block = copy.deepcopy(hand_block())
    doc = hand_doc(block)
    names = failing(dr.registry_checks(block, doc, STATE))
    assert names == []


def test_a_cohort_deal_whose_lane_at_creation_is_not_its_cohort_lane_fails():
    block = copy.deepcopy(hand_block())
    cols = {c: i for i, c in enumerate(block["columns"])}
    d1 = next(r for r in block["deals"] if r[0] == "d1")
    d1[cols["lane_at_creation"]] = 1 - d1[cols["cohort_lane"]]
    assert failing(dr.registry_checks(block, hand_doc(block), STATE)) == [
        "registry_lane_at_creation_equals_cohort_lane"
    ]


def edited(change):
    block = copy.deepcopy(hand_block())
    cols = {c: i for i, c in enumerate(block["columns"])}
    change(next(r for r in block["deals"] if r[0] == "d1"), cols)
    return failing(dr.registry_checks(block, hand_doc(hand_block()), STATE))


def test_the_blocks_as_of_must_be_the_documents_own():
    block = copy.deepcopy(hand_block())
    block["as_of"] = "2025-07-30"
    assert failing(dr.registry_checks(block, hand_doc(hand_block()), STATE)) == [
        "registry_as_of_is_document_as_of"
    ]


def test_no_event_date_or_image_time_may_pass_the_documents_as_of_date():
    def late_record(r, c):
        r[c["events"]].append(
            ["close_won", "2025-07-01", "2025-08-01T09:00:00", -1, []]
        )

    def late_business(r, c):
        r[c["events"]].append(
            ["close_won", "2025-08-01", "2025-07-01T09:00:00", -1, []]
        )

    def late_image(r, c):
        r[c["images"]][-1][0] = "2025-08-01T00:00:00"

    assert edited(late_record) == ["registry_events_never_pass_as_of"]
    assert edited(late_business) == ["registry_events_never_pass_as_of"]
    assert edited(late_image) == ["registry_history_never_passes_as_of"]
    # the image check reads the document's date, not the block's own
    block = copy.deepcopy(hand_block())
    block["as_of"] = "2025-12-31"
    assert "registry_history_never_passes_as_of" not in failing(
        dr.registry_checks(block, hand_doc(hand_block()), STATE)
    )


def test_only_checks_against_separately_read_values_are_independent():
    names = {
        c["name"]: c["kind"]
        for c in dr.registry_checks(hand_block(), hand_doc(), STATE)
    }
    independent = {n for n, k in names.items() if k == sd.INDEPENDENT}
    assert independent == {
        "registry_has_every_state_deal_once",
        "registry_count_equals_state_count",
        *(n for n in names if n.startswith("registry_cohort_equals_lane_count:")),
    }
    assert names["registry_cohort_total_equals_rows"] == sd.CONSISTENCY
    assert names["registry_last_image_equals_current:stage"] == sd.CONSISTENCY


# ---- the flag -------------------------------------------------------------------------------------


def test_the_block_is_built_by_default_and_can_be_switched_off():
    assert inspect.signature(sd.assemble).parameters["registry"].default is None
    assert inspect.signature(sd.build).parameters["registry"].default is True
    parse = sd.parser().parse_args
    base = ["--variant", sd.VARIANTS[0], "--seed", "1", "--workdir", "w", "--out", "o"]
    assert parse(base).registry is True
    assert parse([*base, "--registry"]).registry is True
    assert parse([*base, "--no-registry"]).registry is False


def test_assemble_adds_the_block_only_when_given_one():
    from engine.harness.tests import test_screen_data as t
    from engine.harness.tests.test_screen_data import small_doc

    assert "deal_registry" not in small_doc()
    from engine.harness.tests.test_document_blocks import registry_matching

    block = registry_matching(small_doc())
    args = (
        t.meta(),
        t.small_bridge(),
        t.BOOK,
        t.evidence_input(),
        t.SOURCES,
        t.explore_input(),
    )
    assert sd.assemble(*args, registry=block)["deal_registry"] == block


# ---- generated company ----------------------------------------------------------------------------

VARIANT, SEED = "demand_limited", 1


@cache
def company():
    return generated_dir(CompanyParams.for_variant(VARIANT), SEED)


@cache
def real():
    """The registry's inputs and block for the company at mid-year, built from the extracts and the deal
    observations alone (no evidence estimate, no document)."""
    from datetime import datetime as dt

    from engine.harness.catalog import load_catalog
    from engine.harness.evidence import load
    from engine.harness.evidence.deal_observations import build_deal_observations
    from engine.harness.evidence.snapshot_builder import build_snapshot
    from engine.harness.planning.incidence import observe
    from engine.harness.scripts import report_common as rc

    when, root = rc.MID_YEAR, company()
    store, catalog = load(od.extract_folders(root, when)), load_catalog(rc.CATALOG_PATH)
    snap = build_snapshot(store, catalog, when, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, when, mode="contemporaneous", lanes=snap.lanes
    )
    options = sd._estimate_options().incidence
    obs = observe(deals, when, f"{when}T23:59:59Z", options)
    inputs = dr.read_inputs(store, when, deals)
    block = dr.deal_registry_block(store, when, deals, obs, options)
    return SimpleNamespace(
        deals=deals, obs=obs, inputs=inputs, block=block, when=when, dt=dt
    )


def test_the_real_registry_holds_every_state_deal_once_and_its_cohort_reproduces_the_lane_counts():
    r = real()
    latest = r.inputs[0]
    state = [x.opp for x in latest]
    counts = sd._lane_cohorts(
        r.obs
    )  # the very read the funnel's lane counts are checked against
    doc = {
        "meta": {"as_of": str(r.when)},
        "funnel": {"lanes": [{"lane": k, **v} for k, v in counts.items()]},
    }
    checks = dr.registry_checks(r.block, doc, state)
    assert len(r.block["deals"]) == len(state) == len(set(state))
    assert not failing(checks), failing(checks)
    assert any(rw["cohort_lane"] is not None for rw in dr.deal_rows(r.block))


def test_the_real_registry_is_plain_data_in_a_compact_size_with_events_and_ordered_history():
    block = real().block
    text = json.dumps(block, separators=(",", ":"))
    assert json.loads(text) == block
    assert len(text) < 2_500_000, len(text)
    kinds = {e[0] for r in dr.deal_rows(block) for e in r["events"]}
    assert (
        kinds <= {"close_won", "close_lost", "reopen", "delete", "restore"}
        and "close_won" in kinds
    )
    assert any(r["images"] for r in dr.deal_rows(block))
