"""What the quotas read from the plan: the target lines by segment and quarter, and the added hires."""

from datetime import date

from engine.harness.contract.keys import lane_key
from engine.harness.synth.quotas import (
    plan_year_quarters,
    quotas_from_plan,
    segment_quarter_targets,
)
from engine.harness.synth.rng import Streams
from engine.harness.tests.sales_org_support import small_company


def test_the_plan_year_is_the_fiscal_year_after_the_plan_date_in_four_quarters():
    q = plan_year_quarters(date(2025, 1, 24))  # before February 1: the plan is for FY25
    assert [(x.label, x.first, x.last) for x in q] == [
        ("FY25-Q1", date(2025, 2, 1), date(2025, 4, 30)),
        ("FY25-Q2", date(2025, 5, 1), date(2025, 7, 31)),
        ("FY25-Q3", date(2025, 8, 1), date(2025, 10, 31)),
        ("FY25-Q4", date(2025, 11, 1), date(2026, 1, 31)),
    ]
    assert plan_year_quarters(date(2025, 2, 10))[0].label == "FY26-Q1"


def line(metric, segment, period, value, role="target"):
    return {
        "metric": metric,
        "lane": lane_key({"segment": segment}) if segment else "*",
        "period": period,
        "value": value,
        "role": role,
    }


def test_targets_are_the_plans_bookings_target_lines_summed_by_segment_and_quarter():
    months = ["2025-02-01", "2025-03-01", "2025-04-01", "2025-05-01"]
    lines = [line("bookings", "SMB", m, 100 * (i + 1)) for i, m in enumerate(months)]
    lines += [
        line("bookings", "SMB", "2025-02-01", 999, role="input"),  # not the target
        line("won_deals", "SMB", "2025-02-01", 999),  # not bookings
        line("bookings", "Enterprise", "2025-02-01", 7),
        line("bookings", None, "2025-02-01", 999),  # no segment
    ]
    got = segment_quarter_targets(lines, plan_year_quarters(date(2025, 1, 24)))
    assert got == {
        ("SMB", "FY25-Q1"): 600,
        ("SMB", "FY25-Q2"): 400,
        ("Enterprise", "FY25-Q1"): 7,
    }


def test_a_company_gets_one_over_assignment_from_its_seed_and_a_plan_date_recording():
    company = small_company()
    months = ["2025-02-01", "2025-03-01", "2025-04-01"]
    lines = [
        line("bookings", s, m, 10_000_000)
        for s in ("SMB", "Mid-Market", "Enterprise")
        for m in months
    ]
    added = [{"role": "BDR", "segment": None, "planned_start": "2025-05-01"}]
    b = quotas_from_plan(company, lines, added)
    assert {p["OverAssignmentPct"] for p in b.plans} == {
        10 + int(Streams(company.seed).uniform("quota_over") * 21)
    }
    assert {p["RecordedAt"] for p in b.plans} == {"2025-01-24T18:00:00Z"}
    assert {p["FiscalQuarter"] for p in b.plans} == {
        "FY25-Q1",
        "FY25-Q2",
        "FY25-Q3",
        "FY25-Q4",
    }
    assert not any(s.source == "plan_added" for s in b.seats)  # a BDR has no quota seat
    q1 = [p for p in b.plans if p["FiscalQuarter"] == "FY25-Q1"]
    assert all(p["PlanTargetCents"] == 30_000_000 for p in q1)
    assert all(p["BaseQuotaCents"] is not None for p in q1)
