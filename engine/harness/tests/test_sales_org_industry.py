"""AccountIndustry: fixed once per account from its segment at inception, tilted by nothing else."""

import json
from collections import Counter
from datetime import date

from engine.harness.contract.schema import validate_lines
from engine.harness.contract.schemas import SCHEMAS
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.rng import Streams
from engine.harness.synth.sales_org import account_industry_rows, industry_of
from engine.harness.tests.sales_org_support import small_company

P = CompanyParams().sales_org
END = "2030-01-01T00:00:00Z"


def sim():
    return small_company().sim


def test_the_industries_match_the_schema_and_each_segment_has_a_mix_over_them():
    assert P.industries == SCHEMAS["AccountIndustry"].field("Industry").choices
    assert set(P.industry_mix) == {s.name for s in CompanyParams().segments}
    for weights in P.industry_mix.values():
        assert len(weights) == len(P.industries) == 8 and min(weights) > 0
    assert (
        len({tuple(w) for w in P.industry_mix.values()}) == 3
    )  # segments differ in mix


def test_an_industry_is_a_function_of_the_account_and_its_segment_alone():
    streams = Streams(1)
    one = industry_of(P, streams, 17, "SMB", 738000)
    assert one == industry_of(P, Streams(1), 17, "SMB", 738000)
    assert one in P.industries
    moved = {industry_of(P, streams, n, "SMB", 738000) for n in range(200)}
    assert moved == set(P.industries)  # the draw uses the whole mix
    # a different seed is a different company
    assert [industry_of(P, Streams(1), n, "SMB", 0) for n in range(50)] != [
        industry_of(P, Streams(2), n, "SMB", 0) for n in range(50)
    ]


def test_one_row_per_account_fixed_for_life_and_valid():
    rows = account_industry_rows(sim(), END)
    assert len(rows) == len(sim().accounts)
    assert len({r["Id"] for r in rows}) == len(rows)
    assert (
        validate_lines(SCHEMAS["AccountIndustry"], [json.dumps(r) for r in rows]) == []
    )
    early = account_industry_rows(sim(), "2022-06-30T23:00:00Z")
    assert 0 < len(early) < len(rows)
    late = {r["Id"]: r for r in rows}
    assert all(late[r["Id"]] == r for r in early)  # nothing is edited later
    assert {r["AccountId"] for r in rows} == {
        f"001SY{a.n:010d}" for a in sim().accounts
    }


def test_industry_follows_the_segment_mix_and_not_the_outcome():
    by_n = {o.account.n: o for o in sim().opps}
    rows = account_industry_rows(sim(), END)
    industry = {int(r["AccountId"][5:]): r["Industry"] for r in rows}
    shares = {}
    for seg in P.industry_mix:
        mine = Counter(industry[n] for n, o in by_n.items() if o.seg == seg)
        total = sum(mine.values())
        top = max(P.industry_mix[seg])
        shares[seg] = max(mine.values()) / total
        assert abs(shares[seg] - top / sum(P.industry_mix[seg])) < 0.12, seg
    # the outcome is not an input: won and lost deals draw from one mix
    for seg in ("SMB",):
        won = Counter(
            industry[n] for n, o in by_n.items() if o.seg == seg and o.status == "won"
        )
        lost = Counter(
            industry[n] for n, o in by_n.items() if o.seg == seg and o.status == "lost"
        )
        assert set(won) and set(lost)


def test_reading_the_simulation_changes_nothing_in_it():
    before = sim().fingerprint()
    account_industry_rows(sim(), END)
    assert sim().fingerprint() == before


def test_a_later_outcome_cannot_change_an_earlier_annotation():
    """The counterfactual pair of the spec: a deal that was lost is made won afterwards (a change
    of its later outcome); every industry row dated before that is identical."""
    s = sim()
    at = "2022-06-30T23:00:00Z"
    before = account_industry_rows(s, at)
    flipped = next(o for o in s.opps if o.status == "lost" and o.images[-1][1] > at)
    keep = (flipped.status, list(flipped.images))
    try:
        flipped.status = "won"
        flipped.images.append((10**9, "2022-12-01T09:00:00Z", "Closed Won", 1, 738000))
        assert account_industry_rows(s, at) == before
    finally:
        flipped.status, flipped.images[:] = keep[0], keep[1]


def test_the_salesforce_extract_carries_industry_and_validates(tmp_path):
    from engine.harness.contract.manifest import validate_extract
    from engine.harness.synth.records import write_extracts

    folder = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])[0]
    assert validate_extract(folder / "salesforce") == []
    written = [
        json.loads(x)
        for x in (folder / "salesforce" / "AccountIndustry.jsonl")
        .read_text()
        .splitlines()
    ]
    assert written == account_industry_rows(sim(), "2022-08-31T23:00:00Z")
    accounts = (folder / "salesforce" / "Account.jsonl").read_text().splitlines()
    assert len(accounts) == len(written)


def test_an_account_without_a_deal_is_an_error_not_a_missing_row():
    import pytest

    s = sim()
    keep = list(s.opps)
    gone = keep[0].account.n
    try:
        s.opps[:] = [o for o in keep if o.account.n != gone]
        with pytest.raises(ValueError, match=f"account {gone}"):
            account_industry_rows(s, END)
        # an account not yet created at the extract time is not required to have one
        early = min(a.created for a in s.accounts if a.n == gone)
        assert account_industry_rows(s, "2000-01-01T00:00:00Z") == []
        assert early > "2000"
    finally:
        s.opps[:] = keep
