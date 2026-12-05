"""The forecast category rule, on hand-built deals: what the rep could see at each image and nothing
else (stage, age, close-date pushes, the owner's habit), at the image's own timestamp."""

from itertools import pairwise
from types import SimpleNamespace

from engine.harness.synth.forecast_category import (
    BEST_CASE,
    CLOSED,
    COMMIT,
    OMITTED,
    PIPELINE,
    category_events,
    habit_of,
    owner_at,
)
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.rng import Streams

FC = CompanyParams().sales_org.forecast_category
STAGES = CompanyParams().stages  # Discovery, Evaluation, Proposal, Negotiation
S = Streams(1)
NEUTRAL, EARLY, LATE = "u-neutral", "u-early", "u-late"


def person(habit):
    """A uid whose drawn habit is `habit` (-1 early, 0 neutral, +1 late)."""
    return next(f"u{i}" for i in range(10_000) if habit_of(FC, S, f"u{i}") == habit)


def deal(images, owner0=None, owner_rows=(), seg="Mid-Market", created_day=738000):
    """images: (stage, day offset from creation, close offset from creation) in order."""
    imgs = [
        (
            i + 1,
            f"{_iso(created_day + d)}T10:00:00Z",
            stage,
            100,
            created_day + close,
        )
        for i, (stage, d, close) in enumerate(images)
    ]
    return SimpleNamespace(
        n=7,
        seg=seg,
        created_day=created_day,
        owner0=owner0 or person(0),
        owner_rows=list(owner_rows),
        images=imgs,
    )


def _iso(day):
    from datetime import date

    return date.fromordinal(day).isoformat()


def values(d):
    return [e.new for e in category_events(FC, S, STAGES, d)]


def test_the_first_row_initializes_with_a_null_old_value_and_each_row_chains_to_the_last():
    d = deal([("Discovery", 0, 60), ("Evaluation", 10, 60), ("Proposal", 20, 60)])
    ev = category_events(FC, S, STAGES, d)
    assert ev[0].old is None and len(ev) >= 2
    assert all(b.old == a.new for a, b in pairwise(ev))
    assert all(e.old != e.new for e in ev)  # a row is a change


def test_a_deal_whose_category_never_changes_still_has_its_initialization_row():
    ev = category_events(
        FC, S, STAGES, deal([("Discovery", 0, 60), ("Discovery", 5, 60)])
    )
    assert [(e.old, e.new) for e in ev] == [(None, PIPELINE)]


def test_neutral_stage_thresholds_pipeline_best_case_commit():
    d = deal(
        [
            ("Discovery", 0, 90),
            ("Evaluation", 5, 90),
            ("Proposal", 10, 90),
            ("Negotiation", 15, 90),
        ],
        owner0=person(0),
    )
    no_stale = _no_staleness()
    ev = category_events(no_stale, S, STAGES, d)
    assert [e.new for e in ev] == [PIPELINE, BEST_CASE, COMMIT]
    assert [e.when for e in ev] == [d.images[0][1], d.images[2][1], d.images[3][1]]


def _no_staleness(**kw):
    import dataclasses

    return dataclasses.replace(FC, p_stale=0.0, **kw)


def test_an_early_caller_is_one_stage_earlier_and_a_late_caller_one_stage_later():
    imgs = [("Evaluation", 0, 90), ("Proposal", 5, 90), ("Negotiation", 10, 90)]
    fc = _no_staleness()
    early = category_events(fc, S, STAGES, deal(imgs, owner0=person(-1)))
    late = category_events(fc, S, STAGES, deal(imgs, owner0=person(1)))
    assert [e.new for e in early] == [BEST_CASE, COMMIT]
    assert [e.new for e in late] == [PIPELINE, BEST_CASE]


def test_the_habit_is_one_draw_per_person_fixed_for_life_and_all_three_occur():
    assert habit_of(FC, S, "u1") == habit_of(FC, Streams(1), "u1")
    assert {habit_of(FC, S, f"u{i}") for i in range(200)} == {-1, 0, 1}


def test_the_owner_at_an_image_is_the_first_owner_plus_changes_up_to_and_including_its_time():
    rows = [
        (1, "2022-03-02T10:00:00Z", "a", "b", "x"),
        (2, "2022-03-09T10:00:00Z", "b", "c", "x"),
    ]
    assert owner_at("a", rows, "2022-03-01T10:00:00Z") == "a"
    assert owner_at("a", rows, "2022-03-02T10:00:00Z") == "b"  # same time: owner first
    assert owner_at("a", rows, "2022-03-20T10:00:00Z") == "c"
    assert owner_at("a", [], "2030-01-01T00:00:00Z") == "a"


def stamp(d, hour=10):
    return f"{_iso(738000 + d)}T{hour:02d}:00:00Z"


def test_the_habit_applied_is_that_of_the_owner_at_the_image_never_the_final_owner():
    fc = _no_staleness()
    e, l = person(-1), person(1)
    changes = [(1, stamp(2), e, l, "x")]
    d = deal([("Proposal", 0, 90), ("Proposal", 5, 90)], owner0=e, owner_rows=changes)
    # day 0 the owner is early (Proposal -> Commit); day 5, after the change, late (Pipeline)
    assert [x.new for x in category_events(fc, S, STAGES, d)] == [COMMIT, PIPELINE]
    assert not hasattr(d, "owner")  # the rule has no way to read a final owner


def test_a_handoff_alone_creates_no_event_until_the_next_image():
    fc = _no_staleness()
    e, l = person(-1), person(1)
    handoff = [(1, stamp(3), e, l, "x")]
    d = deal([("Proposal", 0, 90)], owner0=e, owner_rows=handoff)
    ev = category_events(fc, S, STAGES, d)
    assert [x.when for x in ev] == [stamp(0)]  # nothing at the handoff time
    d2 = deal([("Proposal", 0, 90), ("Proposal", 6, 90)], owner0=e, owner_rows=handoff)
    assert [x.new for x in category_events(fc, S, STAGES, d2)] == [COMMIT, PIPELINE]


def test_terminal_images_force_closed_and_omitted_at_their_own_timestamp():
    won = deal([("Negotiation", 0, 90), ("Closed Won", 30, 30)])
    lost = deal([("Proposal", 0, 90), ("Closed Lost", 40, 40)])
    assert values(won)[-1] == CLOSED and values(lost)[-1] == OMITTED
    for d in (won, lost):
        assert category_events(FC, S, STAGES, d)[-1].when == d.images[-1][1]


def test_two_pushes_between_open_images_drop_a_category_by_one():
    fc = _no_staleness()
    flat = deal([("Proposal", 0, 90), ("Negotiation", 5, 90)])
    pushed = deal([("Proposal", 0, 90), ("Proposal", 5, 100), ("Negotiation", 10, 110)])
    once = deal([("Proposal", 0, 90), ("Negotiation", 5, 100)])
    assert [e.new for e in category_events(fc, S, STAGES, flat)] == [BEST_CASE, COMMIT]
    assert [e.new for e in category_events(fc, S, STAGES, pushed)] == [
        BEST_CASE
    ]  # Commit -> Best Case
    assert [e.new for e in category_events(fc, S, STAGES, once)] == [BEST_CASE, COMMIT]


def test_a_correction_on_a_closed_image_is_not_a_push_and_reopening_does_not_reset_the_count():
    fc = _no_staleness()
    # closed-lost corrected later twice: not pushes; the deal then reopens at Negotiation
    corrected = deal(
        [("Negotiation", 0, 90), ("Closed Lost", 20, 20), ("Closed Lost", 22, 40),
         ("Closed Lost", 24, 60), ("Negotiation", 30, 90)]
    )  # fmt: skip
    assert values_of(fc, corrected)[-1] == COMMIT
    # two pushes before the loss still count after the reopening
    carried = deal(
        [("Proposal", 0, 90), ("Proposal", 5, 100), ("Proposal", 8, 110),
         ("Closed Lost", 20, 20), ("Negotiation", 30, 110)]
    )  # fmt: skip
    assert values_of(fc, carried)[-1] == BEST_CASE


def values_of(fc, d):
    return [e.new for e in category_events(fc, S, STAGES, d)]


def test_a_deal_older_than_twice_its_segments_cycle_drops_a_category_by_one_age_from_creation():
    fc = _no_staleness()
    cycle = fc.cycle_days["Mid-Market"]
    young = deal([("Negotiation", int(2 * cycle) - 1, 90)])
    old = deal([("Negotiation", int(2 * cycle) + 1, 90)])
    assert values_of(fc, young) == [COMMIT]
    assert values_of(fc, old) == [BEST_CASE]
    sm = deal([("Negotiation", int(2 * fc.cycle_days["SMB"]) + 1, 90)], seg="SMB")
    assert values_of(fc, sm) == [BEST_CASE]


def test_the_downgrade_is_one_step_not_two_and_the_result_is_clamped_at_pipeline():
    fc = _no_staleness()
    both = deal(
        [("Negotiation", 0, 90), ("Negotiation", 3, 100), ("Negotiation", 6, 110)]
    )
    assert values_of(fc, both) == [
        COMMIT,
        BEST_CASE,
    ]  # pushes and age together: one step
    low = deal([("Discovery", 0, 90), ("Discovery", 3, 100), ("Discovery", 6, 110)])
    assert values_of(fc, low) == [PIPELINE]  # nothing below Pipeline


def test_reopening_sets_a_fresh_open_value_never_stale_and_never_omitted():
    always_stale = _no_staleness()
    import dataclasses

    always_stale = dataclasses.replace(always_stale, p_stale=1.0)
    d = deal([("Negotiation", 0, 90), ("Closed Lost", 10, 10), ("Negotiation", 20, 90)])
    assert values_of(always_stale, d) == [COMMIT, OMITTED, COMMIT]
    assert OMITTED not in values_of(always_stale, d)[-1:]


def test_staleness_keeps_the_previous_open_value_only_between_open_images():
    import dataclasses

    stale = dataclasses.replace(FC, p_stale=1.0)
    d = deal([("Discovery", 0, 90), ("Negotiation", 5, 90), ("Negotiation", 9, 90)])
    # the first image is never stale; every later open image keeps the previous value
    assert values_of(stale, d) == [PIPELINE]
    fresh = dataclasses.replace(FC, p_stale=0.0)
    assert values_of(fresh, d) == [PIPELINE, COMMIT]
