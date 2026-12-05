"""Decision 11 of the contract layer: realism is checked, not tuned.

Two hand-built SMB customers, both signed 2024-03-01 for $12,000.00 (20 seats), boundary 2025-03-01:
- A takes a 5-seat upsell on 2024-12-16 and renews flat at $15,000.00, signed 2025-02-20;
- B is lost: the decision is entered 2025-03-31.
"""

from datetime import date

import pytest

from engine.harness.synth.contract_diagnostics import diagnose, fiscal_year
from engine.harness.synth.contracts import (
    Book,
    Ids,
    Renewal,
    TermFate,
    Upsell,
    Win,
    build_customer,
)

SIGNED = date(2024, 3, 1)


def owner(day):
    return "005SY0000000099"


def book() -> Book:
    out = Book()
    a = Win("001SY0000000001", "006SY0000000001", "SMB", SIGNED, "2024-03-01T15:00:00Z",
            (("2024-03-01T15:00:00Z", 1_200_000),))  # fmt: skip
    b = Win("001SY0000000002", "006SY0000000002", "SMB", SIGNED, "2024-03-01T15:00:00Z",
            (("2024-03-01T15:00:00Z", 1_200_000),))  # fmt: skip
    upsell = Upsell(date(2024, 12, 16), 5, date(2024, 11, 20), "2024-12-16T15:00:00Z")
    flat = Renewal(
        date(2024, 11, 15), "flat", 0, date(2025, 2, 20), "2025-02-20T15:00:00Z"
    )
    lost = Renewal(
        date(2024, 11, 15), "lost", 0, date(2025, 3, 31), "2025-03-31T15:00:00Z"
    )
    out.extend(
        build_customer(
            a, 20, [TermFate(upsell, flat), TermFate(None, None)], owner, Ids(1)
        )
    )
    out.extend(build_customer(b, 20, [TermFate(None, lost)], owner, Ids(2)))
    return out


def test_fiscal_years_start_february_1_and_are_named_by_their_starting_year():
    assert fiscal_year(date(2025, 1, 31)) == 2024
    assert fiscal_year(date(2025, 2, 1)) == 2025
    assert fiscal_year(date(2025, 3, 1)) == 2025


def test_matured_obligations_give_dollar_and_logo_renewal_rates_by_segment():
    d = diagnose(book(), date(2025, 6, 30), company_start=date(2022, 2, 1))
    smb = d["segments"]["SMB"]
    assert smb["active_customers"] == 1
    assert smb["active_revenue_cents"] == 1_500_000
    assert (smb["obligations_due"], smb["matured"], smb["unresolved"]) == (2, 2, 0)
    assert smb["due_matured_cents"] == 2_700_000
    assert smb["retained_cents"] == 1_500_000
    assert smb["dollar_renewal_rate"] == pytest.approx(1_500_000 / 2_700_000)
    assert smb["logo_renewal_rate"] == 0.5
    # one upsell over 486 + 365 customer-days in force
    assert smb["upsells_per_customer_year"] == pytest.approx(1 / (851 / 365))
    assert smb["largest_customer_share"] == 1.0
    assert smb["customer_age_years"]["median"] == pytest.approx(486 / 365)


def test_obligations_inside_their_30_day_window_are_unresolved_and_kept_out_of_the_rates():
    d = diagnose(book(), date(2025, 3, 15), company_start=date(2022, 2, 1))
    smb = d["segments"]["SMB"]
    assert (smb["obligations_due"], smb["matured"], smb["unresolved"]) == (2, 0, 1)
    assert smb["unresolved_cents"] == 1_200_000
    assert smb["dollar_renewal_rate"] is None and smb["logo_renewal_rate"] is None


def test_a_loss_already_entered_is_resolved_before_its_window_closes():
    ids, out = Ids(3), Book()
    win = Win("001SY0000000003", "006SY0000000003", "SMB", SIGNED, "2024-03-01T15:00:00Z",
              (("2024-03-01T15:00:00Z", 1_200_000),))  # fmt: skip
    early = Renewal(
        date(2024, 11, 15), "lost", 0, date(2025, 2, 20), "2025-02-20T15:00:00Z"
    )
    out.extend(build_customer(win, 20, [TermFate(None, early)], owner, ids))
    smb = diagnose(out, date(2025, 3, 15), company_start=date(2022, 2, 1))["segments"][
        "SMB"
    ]
    assert (smb["obligations_due"], smb["matured"], smb["unresolved"]) == (1, 0, 0)


def test_a_matured_obligation_whose_outcome_is_not_yet_entered_is_unresolved_not_lost():
    ids, out = Ids(4), Book()
    win = Win("001SY0000000004", "006SY0000000004", "SMB", SIGNED, "2024-03-01T15:00:00Z",
              (("2024-03-01T15:00:00Z", 1_200_000),))  # fmt: skip
    late = Renewal(
        date(2024, 11, 15), "flat", 0, date(2025, 3, 31), "2025-04-10T15:00:00Z"
    )
    out.extend(
        build_customer(
            win, 20, [TermFate(None, late), TermFate(None, None)], owner, ids
        )
    )
    smb = diagnose(out, date(2025, 4, 2), company_start=date(2022, 2, 1))["segments"][
        "SMB"
    ]
    assert (smb["matured"], smb["unresolved"], smb["unresolved_cents"]) == (
        1,
        1,
        1_200_000,
    )
    assert smb["dollar_renewal_rate"] is None and smb["logo_renewal_rate"] is None
    later = diagnose(out, date(2025, 4, 10), company_start=date(2022, 2, 1))[
        "segments"
    ]["SMB"]
    assert (later["unresolved"], later["dollar_renewal_rate"]) == (0, 1.0)


def test_segments_with_no_customers_are_not_applicable_rather_than_zero():
    d = diagnose(book(), date(2025, 6, 30), company_start=date(2022, 2, 1))
    ent = d["segments"]["Enterprise"]
    assert ent["active_customers"] == 0
    assert ent["dollar_renewal_rate"] is None
    assert ent["largest_customer_share"] is None


def test_cohorts_by_fiscal_year_are_labeled_startup_and_incomplete():
    d = diagnose(book(), date(2025, 6, 30), company_start=date(2024, 2, 1))
    rows = {r["fiscal_year"]: r for r in d["cohorts"]}
    fy25 = rows[2025]  # boundaries 2025-03-01: renewals of wins made in the first year
    assert fy25["labels"] == ["startup", "incomplete"]
    assert (fy25["obligations_due"], fy25["matured"]) == (2, 2)
    later = diagnose(book(), date(2026, 6, 30), company_start=date(2022, 2, 1))
    assert {r["fiscal_year"]: r["labels"] for r in later["cohorts"]}[2025] == []


def test_knowledge_time_defaults_to_the_business_date():
    early = diagnose(book(), date(2024, 12, 1), company_start=date(2022, 2, 1))
    assert early["segments"]["SMB"]["active_revenue_cents"] == 2_400_000
    assert early["segments"]["SMB"]["upsells"] == 0


@pytest.fixture(scope="module")
def development_company():
    from engine.harness.synth.contracts import build_book
    from engine.harness.synth.params import CompanyParams, Intervention
    from engine.harness.synth.sim import Simulation

    params = CompanyParams.for_variant("demand_limited")
    sim = Simulation(params, 1, Intervention()).run()
    return diagnose(build_book(sim), params.end, params.start)


def test_development_diagnostics_label_the_startup_and_incomplete_cohorts(
    development_company,
):
    labels = {r["fiscal_year"]: r["labels"] for r in development_company["cohorts"]}
    assert labels[2023] == ["startup"]
    assert labels[2026] == ["incomplete"]
    assert all(v == [] for fy, v in labels.items() if fy not in (2023, 2026))


def test_development_diagnostics_report_every_segment_as_drawn(development_company):
    for seg, x in development_company["segments"].items():
        assert x["active_customers"] > 0, seg
        assert 0 < x["dollar_renewal_rate"] <= 1 and 0 < x["logo_renewal_rate"] <= 1
        assert x["matured"] + x["unresolved"] <= x["obligations_due"]
        assert 0 < x["largest_customer_share"] <= 1
    # the whale stays a large share of a thin segment: reported, not tuned away
    assert development_company["segments"]["Enterprise"]["largest_customer_share"] > 0.1
