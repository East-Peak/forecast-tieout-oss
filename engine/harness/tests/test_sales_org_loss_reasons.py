"""OpportunityLossReason: a recorded reason per loss episode, from what was known at the loss."""

import json
from collections import Counter
from datetime import date

from engine.harness.contract.schema import validate_lines
from engine.harness.contract.schemas import SCHEMAS
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.rng import Streams
from engine.harness.synth.sales_org import (
    loss_episodes,
    loss_reason,
    loss_reason_rows,
)
from engine.harness.tests.sales_org_support import small_company

P = CompanyParams().sales_org
STAGES = CompanyParams().stages
END = "2030-01-01T00:00:00Z"


def sim():
    return small_company().sim


def image(n, day, stage):  # (n, ts, stage, cents, close_day)
    return (n, f"2022-{day}T10:00:00Z", stage, 100, 0)


def test_the_reasons_match_the_schema_and_every_stage_and_segment_has_weights():
    assert P.loss_reasons == SCHEMAS["OpportunityLossReason"].field("Reason").choices
    assert set(P.loss_by_stage) == set(STAGES)
    assert set(P.loss_segment_tilt) == {s.name for s in CompanyParams().segments}
    for w in (*P.loss_by_stage.values(), *P.loss_segment_tilt.values()):
        assert len(w) == len(P.loss_reasons) and min(w) > 0
    assert 0 < P.p_reason_blank < 0.5


def test_an_episode_starts_at_the_first_closed_lost_image_after_an_open_one():
    imgs = [
        image(1, "01-05", "Discovery"),
        image(2, "01-20", "Proposal"),
        image(3, "02-01", "Closed Lost"),
        image(4, "02-10", "Closed Lost"),  # a correction of the close: the same episode
        image(5, "03-01", "Evaluation"),  # reopened
        image(6, "03-20", "Negotiation"),
        image(7, "04-01", "Closed Lost"),  # lost again: a second episode
    ]
    eps = loss_episodes(imgs)
    assert [(e.episode, e.recorded, e.last_open) for e in eps] == [
        (1, "2022-02-01T10:00:00Z", "Proposal"),
        (2, "2022-04-01T10:00:00Z", "Negotiation"),
    ]
    assert loss_episodes(imgs[:4]) == eps[:1]  # corrections change nothing
    assert loss_episodes(imgs[:5]) == eps[:1]  # a reopened deal has no current loss
    assert loss_episodes(imgs[:2]) == []


def test_the_reason_depends_on_the_deal_the_episode_the_stage_and_the_segment_only():
    s = Streams(1)
    one = loss_reason(P, s, 12, 1, "Proposal", "SMB", 738000)
    assert one == loss_reason(P, Streams(1), 12, 1, "Proposal", "SMB", 738000)
    assert one is None or one in P.loss_reasons
    drawn = [loss_reason(P, s, n, 1, "Proposal", "SMB", 0) for n in range(400)]
    assert None in drawn and set(drawn) - {None} == set(P.loss_reasons)
    assert (
        0.08 < drawn.count(None) / len(drawn) < 0.22
    )  # some left null, about 15 percent
    # another episode of the same deal is drawn anew
    again = [loss_reason(P, s, n, 2, "Proposal", "SMB", 0) for n in range(400)]
    assert again != drawn


def test_late_losses_lean_to_price_and_competitor_and_early_ones_to_no_decision_and_went_dark():
    s = Streams(1)

    def share(stage, names):
        got = [loss_reason(P, s, n, 1, stage, "Mid-Market", 0) for n in range(3000)]
        return sum(g in names for g in got) / len(got)

    late = share("Negotiation", ("Price", "Competitor"))
    early = share("Discovery", ("Price", "Competitor"))
    assert late > early + 0.3
    assert (
        share("Discovery", ("No decision", "Went dark"))
        > share("Negotiation", ("No decision", "Went dark")) + 0.3
    )


def test_a_reason_ignores_everything_after_the_loss():
    imgs = [image(1, "01-05", "Evaluation"), image(2, "02-01", "Closed Lost")]
    later = [*imgs, image(3, "03-01", "Proposal"), image(4, "04-01", "Closed Won")]
    assert loss_episodes(later)[:1] == loss_episodes(imgs)
    assert loss_episodes(later) == loss_episodes(
        imgs
    )  # a won deal after it adds no episode


def test_rows_exist_only_while_a_deal_is_lost_and_keep_their_reason_through_corrections():
    s = sim()
    rows = loss_reason_rows(s, END)
    assert len({r["Id"] for r in rows}) == len(rows)
    assert (
        validate_lines(SCHEMAS["OpportunityLossReason"], [json.dumps(r) for r in rows])
        == []
    )
    by_opp = {r["OpportunityId"]: r for r in rows}
    for o in s.opps:
        lost = o.status == "lost" and not o.dead
        assert (f"006SY{o.n:010d}" in by_opp) == lost, o.n
    assert any(r["Reason"] is None for r in rows) and any(r["Reason"] for r in rows)
    corrected = [
        o
        for o in s.opps
        if sum(i[2] == "Closed Lost" for i in o.images) > 1
        and o.status == "lost"
        and not o.dead
    ]
    assert corrected
    o = corrected[0]
    first_loss = next(i[1] for i in o.images if i[2] == "Closed Lost")
    got = by_opp[f"006SY{o.n:010d}"]
    assert (
        got["CreatedDate"] == first_loss
    )  # the correction later did not make a new row
    mid = loss_reason_rows(s, first_loss)
    assert {r["Id"]: r for r in mid}[got["Id"]] == got  # nor change the reason


def test_a_reopened_deal_has_no_row_and_a_second_loss_is_episode_two():
    s = sim()
    reopened = [o for o in s.opps if o.reopened and not o.dead]
    assert reopened
    lost_twice = [o for o in reopened if o.status == "lost"]
    assert lost_twice
    o = lost_twice[0]
    rows = {r["Id"]: r for r in loss_reason_rows(s, END)}
    assert rows[f"a1LSX{o.n * 100 + 2:010d}"]["Episode"] == 2
    first = next(i[1] for i in o.images if i[2] == "Closed Lost")
    reopened_at = next(i[1] for i in o.images if i[1] > first and i[2] != "Closed Lost")
    assert not [
        r
        for r in loss_reason_rows(s, reopened_at)
        if r["OpportunityId"] == f"006SY{o.n:010d}"
    ]


def test_the_loss_reason_is_new_business_only_and_the_simulation_is_not_changed():
    s = sim()
    before = s.fingerprint()
    rows = loss_reason_rows(s, END)
    assert s.fingerprint() == before
    assert len(rows) <= sum(o.status == "lost" for o in s.opps)


def test_a_later_outcome_cannot_change_an_earlier_annotation():
    """The counterfactual pair of the spec: a deal lost late is instead won (or reopened and
    lost again) afterwards; every row dated before that change is identical."""
    s = sim()
    at = "2022-06-30T23:00:00Z"
    before = loss_reason_rows(s, at)
    assert before
    lost = [o for o in s.opps if o.status == "lost" and o.images[-1][1] > at]
    assert lost
    o = lost[0]
    keep = (o.status, list(o.images))
    try:
        o.status = "won"
        o.images.append((10**9, "2022-12-01T09:00:00Z", "Closed Won", 1, 0))
        assert loss_reason_rows(s, at) == before
        o.images[:] = keep[1]
        o.images.append((10**9, "2022-12-01T09:00:00Z", "Evaluation", 1, 0))
        o.images.append((10**9 + 1, "2022-12-20T09:00:00Z", "Closed Lost", 1, 0))
        assert loss_reason_rows(s, at) == before
    finally:
        o.status, o.images[:] = keep


def test_the_salesforce_extract_carries_loss_reasons_and_validates(tmp_path):
    from engine.harness.contract.manifest import validate_extract
    from engine.harness.synth.records import write_extracts

    folder = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])[0]
    assert validate_extract(folder / "salesforce") == []
    path = folder / "salesforce" / "OpportunityLossReason.jsonl"
    written = [json.loads(x) for x in path.read_text().splitlines()]
    assert written == loss_reason_rows(sim(), "2022-08-31T23:00:00Z")
    assert Counter(r["Episode"] for r in written)[1] > 0


def test_unsupported_loss_histories_fail_loudly_naming_the_deal():
    import pytest

    with pytest.raises(ValueError, match="deal 77.*Closed Lost"):
        loss_episodes([image(1, "01-05", "Closed Lost")], deal=77)
    won_then_lost = [
        image(1, "01-05", "Evaluation"),
        image(2, "02-01", "Closed Won"),
        image(3, "03-01", "Closed Lost"),
    ]
    with pytest.raises(ValueError, match="deal 78.*Closed Won"):
        loss_episodes(won_then_lost, deal=78)
    # won, reopened to an open stage, then lost is an ordinary second episode
    ok = [
        *won_then_lost[:2],
        image(3, "03-01", "Proposal"),
        image(4, "04-01", "Closed Lost"),
    ]
    assert [e.last_open for e in loss_episodes(ok, deal=79)] == ["Proposal"]


def test_a_deal_whose_first_image_is_lost_stops_the_rows_with_the_deal_named():
    import pytest

    s = sim()
    o = next(o for o in s.opps if o.status == "lost" and not o.dead)
    keep = list(o.images)
    try:
        o.images[:] = [(1, o.images[0][1], "Closed Lost", 1, 0)]
        with pytest.raises(ValueError, match=f"deal {o.n}"):
            loss_reason_rows(s, END)
    finally:
        o.images[:] = keep


def test_the_id_of_a_loss_reason_cannot_collide_across_episodes():
    import pytest

    s = sim()
    o = next(o for o in s.opps if o.status == "lost" and not o.dead)
    keep = list(o.images)
    try:
        flips = []
        for k in range(100):  # 100 losses, each reopened but the last
            flips += [
                (
                    1,
                    f"2022-12-01T{k // 4:02d}:{k % 4 * 10:02d}:00Z",
                    "Evaluation",
                    1,
                    0,
                ),
                (
                    1,
                    f"2022-12-01T{k // 4:02d}:{k % 4 * 10 + 5:02d}:00Z",
                    "Closed Lost",
                    1,
                    0,
                ),
            ]
        o.images[:] = [i for i in keep if i[2] != "Closed Lost"] + flips
        with pytest.raises(ValueError, match=f"deal {o.n}.*100"):
            loss_reason_rows(s, END)
    finally:
        o.images[:] = keep
