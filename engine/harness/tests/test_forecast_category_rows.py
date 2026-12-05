"""OpportunityForecastCategory and its history on a small company: one row per new-business deal,
events only at image times, the current value equal to the replay of the history at every extract
date, and nothing dated before a later outcome able to change with it."""

import json
from collections import Counter
from datetime import date

from engine.harness.contract.schema import validate_lines
from engine.harness.contract.schemas import SCHEMAS
from engine.harness.synth.forecast_category import (
    CLOSED,
    OMITTED,
    category_events,
    forecast_category_rows,
)
from engine.harness.tests.sales_org_support import small_company

END = "2030-01-01T00:00:00Z"
DATES = [f"2022-{m:02d}-28T23:00:00Z" for m in range(2, 13)] + [
    "2023-02-28T23:00:00Z",
    "2023-03-31T23:00:00Z",
]


def sim():
    return small_company().sim


def rows(at):
    return forecast_category_rows(sim(), at)


def test_every_row_validates_and_there_is_one_current_row_per_visible_deal():
    current, history = rows(END)
    for name, data in (
        ("OpportunityForecastCategory", current),
        ("OpportunityForecastCategoryHistory", history),
    ):
        assert data
        text = "".join(json.dumps(r) + "\n" for r in data).splitlines()
        assert validate_lines(SCHEMAS[name], text) == []
    visible = {o.n for o in sim().opps if o.type == "New Business" and not o.dead}
    assert len(current) == len({r["OpportunityId"] for r in current})
    assert {int(r["OpportunityId"][-10:]) for r in current} == visible
    assert len({r["Id"] for r in history}) == len(history)


def test_the_current_value_is_the_replay_of_the_history_at_every_extract_date():
    for at in DATES:
        current, history = rows(at)
        replay: dict = {}
        for r in sorted(history, key=lambda r: (r["CreatedDate"], r["Id"])):
            prior = replay.get(r["OpportunityId"])
            assert r["OldValue"] == (prior["NewValue"] if prior else None)
            replay[r["OpportunityId"]] = r
        assert {r["OpportunityId"] for r in current} == set(replay), at
        for r in current:
            last = replay[r["OpportunityId"]]
            assert (r["Category"], r["SetDate"]) == (
                last["NewValue"],
                last["CreatedDate"],
            )
        assert all(r["CreatedDate"] <= at for r in history)


def test_every_event_is_at_an_image_timestamp_of_its_deal_and_the_first_is_the_first_image():
    for o in sim().opps:
        if o.type != "New Business":
            continue
        times = {i[1] for i in o.images}
        ev = category_events(o_params(), sim().streams, sim().p.stages, o)
        assert ev and ev[0].old is None and ev[0].when == min(times)
        assert {e.when for e in ev} <= times


def o_params():
    return sim().p.sales_org.forecast_category


def test_terminal_values_sit_at_the_terminal_images_own_timestamp():
    seen = Counter()
    for o in sim().opps:
        ev = category_events(o_params(), sim().streams, sim().p.stages, o)
        by_time = {e.when: e.new for e in ev}
        for _, when, stage, *_ in o.images:
            if stage == "Closed Won" and when in by_time:
                assert by_time[when] == CLOSED
                seen["won"] += 1
            if stage == "Closed Lost" and when in by_time:
                assert by_time[when] == OMITTED
                seen["lost"] += 1
        last = o.images[-1][2]
        if last == "Closed Won":
            assert ev[-1].new == CLOSED
        if last == "Closed Lost":
            assert ev[-1].new == OMITTED
    assert seen["won"] and seen["lost"]


def test_reading_the_simulation_changes_nothing_in_it():
    before = sim().fingerprint()
    rows(END)
    assert sim().fingerprint() == before


def test_a_later_outcome_cannot_change_an_earlier_category_event():
    """The counterfactual pair: a deal that was lost is made won afterwards (and extra later images
    are added); every row dated before that is identical."""
    s = sim()
    at = "2022-06-30T23:00:00Z"
    before = rows(at)
    assert before[1]
    flipped = next(o for o in s.opps if o.status == "lost" and o.images[-1][1] > at)
    keep = (flipped.status, list(flipped.images), flipped.owner)
    try:
        flipped.status = "won"
        flipped.images.append((10**9, "2022-12-01T09:00:00Z", "Closed Won", 1, 738000))
        assert rows(at) == before
        flipped.images[:] = keep[1]
        flipped.images.append((10**9, "2022-12-01T09:00:00Z", "Negotiation", 1, 738500))
        assert rows(at) == before
        flipped.owner = next(o.owner for o in s.opps if o.owner is not keep[2])
        assert rows(at) == before  # the final owner is never read
    finally:
        flipped.status, flipped.images[:] = keep[0], keep[1]
        flipped.owner = keep[2]


def test_a_deal_deleted_by_the_extract_is_absent_with_its_history():
    from engine.harness.synth.sim import sfid

    s = sim()
    victim = next(o for o in s.opps if o.images[-1][1] > "2022-09-01")
    name = sfid("opp", victim.n)
    assert name in {r["OpportunityId"] for r in rows("2022-09-30T23:00:00Z")[0]}
    try:
        victim.dead = "2022-09-01T09:00:00Z"
        current, history = rows("2022-09-30T23:00:00Z")
        assert name not in {r["OpportunityId"] for r in current + history}
        early = rows("2022-08-31T23:00:00Z")  # before the deletion it is still there
        assert name in {r["OpportunityId"] for r in early[0] + early[1]}
    finally:
        victim.dead = None


def test_the_salesforce_extract_carries_both_objects_and_validates(tmp_path):
    from engine.harness.contract.manifest import validate_extract
    from engine.harness.synth.records import write_extracts

    folder = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])[0]
    assert validate_extract(folder / "salesforce") == []
    current, history = rows("2022-08-31T23:00:00Z")
    for name, expected in (
        ("OpportunityForecastCategory", current),
        ("OpportunityForecastCategoryHistory", history),
    ):
        written = [
            json.loads(x)
            for x in (folder / "salesforce" / f"{name}.jsonl").read_text().splitlines()
        ]
        assert written == expected
    opps = (folder / "salesforce" / "Opportunity.jsonl").read_text().splitlines()
    kinds = Counter(json.loads(x)["Type"] for x in opps)
    assert len(current) == kinds["New Business"]


def test_no_existing_object_gained_a_row_for_it():
    from engine.harness.synth.records import Writer

    objects = Writer(sim()).salesforce(END)
    assert {"OpportunityForecastCategory", "OpportunityForecastCategoryHistory"} <= set(
        objects
    )
    renewals = {r["Id"] for r in objects["Opportunity"] if r["Type"] != "New Business"}
    assert renewals  # the contract layer's renewals exist, and none has a category
    assert not renewals & {
        r["OpportunityId"] for r in objects["OpportunityForecastCategory"]
    }


def test_events_after_the_cutoff_cannot_block_an_earlier_extract():
    """A deal with more than 999 category events after the cutoff still yields its earlier rows."""
    s = sim()
    at = "2022-06-30T23:00:00Z"
    before = rows(at)
    deal = next(o for o in s.opps if o.type == "New Business" and o.images[-1][1] <= at)
    keep = list(deal.images)
    stage = s.p.stages[1]
    try:
        for k in range(1100):
            when = f"2022-08-{1 + k // 100:02d}T{k % 100 // 5:02d}:{k % 5:02d}:00Z"
            deal.images.append(
                (10**9 + k, when, "Closed Won" if k % 2 else stage, 1, 738000)
            )
        assert rows(at) == before
    finally:
        deal.images[:] = keep
