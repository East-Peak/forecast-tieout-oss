"""The plan as a typed input: its lines, and the reader that returns one plan version as the store
knew it by a knowledge time."""

from datetime import date, datetime

import pytest

from engine.harness.contract.plan import PlanLine, PlanLines
from engine.harness.evidence import load
from engine.harness.evidence.plan_reader import read_plan_lines
from engine.harness.synth.plan import write_plan_files
from engine.harness.tests.test_synth_plan import plan_lines
from engine.harness.tests.tieout_support import plan_folders, world

END_OF_PLAN_DAY = datetime(2025, 1, 24, 23, 59, 59)


def line(**over):
    base = {
        "plan_version": "FY25-v1", "metric": "win_rate", "lane": "segment=SMB", "period": "2025-02-01",
        "value": 0.3, "unit": "ratio", "role": "input", "author": "a", "recorded_at": "2025-01-24T14:00:00Z",
    }  # fmt: skip
    return PlanLine(**(base | over))


def test_a_plan_line_names_its_role_and_unit():
    with pytest.raises(ValueError, match="role"):
        line(role="promise")
    with pytest.raises(ValueError, match="unit"):
        line(unit="dollars")
    assert line(value=0.3).value == 0.3


@pytest.mark.parametrize(
    "over, message",
    [
        ({"metric": "mql_to_opportunity", "unit": "cents", "value": 0.2}, "mql_to_opportunity"),
        ({"metric": "average_deal", "unit": "ratio", "value": 0.5}, "average_deal"),
        ({"value": 1.4}, "win_rate"),
        ({"value": -0.1}, "win_rate"),
        ({"metric": "sales_cycle_median", "unit": "days", "value": -3}, "sales_cycle_median"),
        ({"metric": "average_deal", "unit": "cents", "value": 1250.5}, "average_deal"),
        ({"metric": "average_deal", "unit": "cents", "value": float("nan")}, "average_deal"),
        ({"metric": "never_heard_of_it", "unit": "count", "value": float("inf")}, "never_heard_of_it"),
        ({"role": "target", "metric": "bookings", "unit": "count", "value": 5}, "bookings"),
        ({"role": "check", "metric": "won_deals", "unit": "count", "value": -1}, "won_deals"),
    ],
)  # fmt: skip
def test_a_line_with_the_wrong_unit_or_a_value_out_of_bounds_is_rejected_by_name(
    over, message
):
    with pytest.raises(ValueError, match=message):
        line(**over)


def test_an_unknown_metric_is_accepted_when_its_value_is_finite():
    assert line(metric="never_heard_of_it", unit="count", value=-2).value == -2.0


def test_plan_lines_hold_one_version_and_split_by_role():
    lines = PlanLines(
        "FY25-v1",
        "2025-01-24T23:59:59Z",
        (line(), line(role="target", metric="bookings", unit="cents", value=5)),
    )
    assert [x.metric for x in lines.by_role("target")] == ["bookings"]
    assert lines.frozen_on.isoformat() == "2025-01-24"
    with pytest.raises(ValueError, match="version"):
        PlanLines("FY25-v1", "2025-01-24T23:59:59Z", (line(plan_version="FY25-v2"),))


def test_the_reader_returns_every_stated_line_of_the_version():
    w = world()
    got = read_plan_lines(w.store, "FY25-v1", END_OF_PLAN_DAY)
    stated = plan_lines(w.out)
    assert len(got.lines) == len(stated) == 1483
    first = {(x["metric"], x["lane"], x["period"], x["role"]): x for x in stated}
    for x in got.lines:
        s = first[x.metric, x.lane, x.period, x.role]
        assert (x.value, x.unit, x.author, x.recorded_at) == (
            s["value"], s["unit"], s["author"], s["recorded_at"],
        )  # fmt: skip


def test_a_line_is_known_from_the_moment_it_was_recorded():
    w = world()
    by_hour = {
        hour: read_plan_lines(w.store, "FY25-v1", datetime(2025, 1, 24, hour, 30))
        for hour in (11, 13, 15, 17)
    }
    assert [{x.role for x in by_hour[h].lines} for h in (11, 13, 15, 17)] == [
        set(),
        {"target"},
        {"target", "input"},
        {"target", "input", "check"},
    ]  # targets 12:00, inputs 14:00, checks 16:00
    assert (
        read_plan_lines(w.store, "FY25-v1", datetime(2025, 1, 23, 23, 59, 59)).lines
        == ()
    )


def test_a_line_recorded_after_the_knowledge_time_is_not_returned(tmp_path):
    w = world()
    stated = plan_lines(w.out)
    changed = stated[0] | {"recorded_at": "2025-03-31T09:00:00Z", "value": 99.0}
    write_plan_files(tmp_path, [date(2025, 3, 31)], date(2025, 3, 31), [changed])
    store = load(
        [
            *plan_folders(w.out),
            tmp_path / "extracts" / "extract_2025-03-31" / "plan_file",
        ]
    )
    key = lambda x: (x.metric, x.lane, x.period, x.role)
    at_freeze = {
        key(x): x.value
        for x in read_plan_lines(store, "FY25-v1", END_OF_PLAN_DAY).lines
    }
    restated = {
        key(x): x.value
        for x in read_plan_lines(
            store, "FY25-v1", datetime(2025, 3, 31, 23, 59, 59)
        ).lines
    }
    k = (stated[0]["metric"], stated[0]["lane"], stated[0]["period"], stated[0]["role"])
    assert at_freeze[k] == stated[0]["value"] and restated[k] == 99.0
    assert len(at_freeze) == len(restated) == len(stated)


def test_a_conflicting_copy_of_a_line_in_a_later_extract_is_an_error_not_a_rewrite(
    tmp_path,
):
    w = world()
    stated = plan_lines(w.out)
    same_time = stated[0] | {"value": 99.0}  # same key and recorded_at, other content
    write_plan_files(tmp_path, [date(2025, 3, 31)], date(2025, 3, 31), [same_time])
    store = load(
        [
            *plan_folders(w.out),
            tmp_path / "extracts" / "extract_2025-03-31" / "plan_file",
        ]
    )
    with pytest.raises(
        ValueError,
        match=f"{stated[0]['metric']} on {stated[0]['lane']}.*plan_file-.* and plan_file-",
    ):
        read_plan_lines(store, "FY25-v1", END_OF_PLAN_DAY)


def test_identical_repeats_of_a_line_across_extracts_are_one_line(tmp_path):
    w = world()
    stated = plan_lines(w.out)
    write_plan_files(tmp_path, [date(2025, 3, 31)], date(2025, 3, 31), [stated[0]])
    store = load(
        [
            *plan_folders(w.out),
            tmp_path / "extracts" / "extract_2025-03-31" / "plan_file",
        ]
    )
    assert read_plan_lines(store, "FY25-v1", END_OF_PLAN_DAY) == read_plan_lines(
        w.store, "FY25-v1", END_OF_PLAN_DAY
    )


def test_a_later_plan_version_does_not_change_the_earlier_one(tmp_path):
    w = world()
    stated = plan_lines(w.out)
    v2 = [
        x
        | {
            "plan_version": "FY25-v2",
            "recorded_at": "2025-03-31T14:00:00Z",
            "value": 1.0,
        }
        for x in stated
    ]
    write_plan_files(tmp_path, [date(2025, 3, 31)], date(2025, 3, 31), v2)
    store = load(
        [
            *plan_folders(w.out),
            tmp_path / "extracts" / "extract_2025-03-31" / "plan_file",
        ]
    )
    before = read_plan_lines(w.store, "FY25-v1", END_OF_PLAN_DAY)
    after = read_plan_lines(store, "FY25-v1", END_OF_PLAN_DAY)
    assert after == before
    with pytest.raises(ValueError, match="FY25-v1, FY25-v2"):
        read_plan_lines(store, None, datetime(2025, 3, 31, 23, 59, 59))
    assert read_plan_lines(w.store, None, END_OF_PLAN_DAY) == before
    assert {
        x.plan_version
        for x in read_plan_lines(
            store, "FY25-v2", datetime(2025, 3, 31, 23, 59, 59)
        ).lines
    } == {"FY25-v2"}


def test_repeated_extracts_of_one_plan_give_one_line_each():
    w = world(through_end=True)
    got = read_plan_lines(w.store, "FY25-v1", datetime(2025, 6, 30, 23, 59, 59))
    keys = [(x.metric, x.lane, x.period, x.role) for x in got.lines]
    assert len(keys) == len(set(keys)) == 1483
