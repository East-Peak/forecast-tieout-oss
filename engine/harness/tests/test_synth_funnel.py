"""The default companies have a funnel a B2B reader believes.

Each realized rate (FY25, seeds 1 to 3, both variants) must sit inside the band declared here. The
bands were stated before the retune and are plausibility bands, not fits to any forecast."""

from functools import cache

import pytest

from engine.harness.synth.funnel import realized_funnel
from engine.harness.synth.params import VARIANTS, CompanyParams
from engine.harness.synth.run import run_company
from engine.harness.tests.generated_support import shared_value

BANDS = {
    "lead_to_mql": (0.15, 0.49),  # a minority of leads
    "mql_to_opportunity": (0.15, 0.25),
    "win_rate": (
        0.15,
        0.33,
    ),  # about 18 to 30 percent by segment, thin Enterprise sample
    "bdr_opportunities_per_ramped_month": (3.0, 10.0),
    "bookings_cents": (
        650_000_000,
        1_400_000_000,
    ),  # about $9M to $12M; seeds vary, and some are weak
}
COST_PER_MQL = {  # dollars, by the program's source
    "Paid": (80, 500),
    "Events": (100, 1200),
    "Inbound": (20, 300),
    "ABM": (500, 10000),
}
COST_PER_OPPORTUNITY = {
    "Paid": (600, 8000),
    "Events": (600, 8000),
    "Inbound": (100, 2500),
    "ABM": (1500, 60000),
}
FIT_REASONS = {"no_response", "not_a_fit", "no_budget", "timing"}


@cache
def funnel(variant: str, seed: int) -> dict:
    return shared_value(
        "funnel",
        (variant, seed),
        lambda: realized_funnel(run_company(CompanyParams.for_variant(variant), seed)),
    )


CASES = [(v, s) for v in VARIANTS for s in (1, 2, 3)]


@pytest.mark.parametrize(("variant", "seed"), CASES)
def test_overall_rates_are_inside_their_declared_bands(variant, seed):
    f = funnel(variant, seed)
    for name in (
        "lead_to_mql",
        "mql_to_opportunity",
        "bdr_opportunities_per_ramped_month",
        "bookings_cents",
    ):
        lo, hi = BANDS[name]
        assert lo <= f[name] <= hi, (variant, seed, name, f[name])
    for seg, row in f["win_rate_by_segment"].items():
        lo, hi = BANDS["win_rate"]
        assert lo <= row["rate"] <= hi, (variant, seed, seg, row)


@pytest.mark.parametrize(("variant", "seed"), CASES)
def test_conversion_varies_by_program_and_segment_the_way_a_b2b_funnel_does(
    variant, seed
):
    by = funnel(variant, seed)["mql_to_opportunity_by_source"]
    assert by["ABM"]["rate"] > by["Paid"]["rate"]
    assert by["Events"]["rate"] > by["Paid"]["rate"]
    seg = funnel(variant, seed)["mql_to_opportunity_by_segment"]
    assert (
        max(r["rate"] for r in seg.values()) - min(r["rate"] for r in seg.values())
        > 0.02
    )


@pytest.mark.parametrize(("variant", "seed"), CASES)
def test_cost_per_mql_and_per_opportunity_are_plausible_for_each_program(variant, seed):
    for name, row in funnel(variant, seed)["programs"].items():
        src = row["source"]
        per_mql, per_opp = (
            row["cost_per_mql_cents"] / 100,
            row["cost_per_opportunity_cents"] / 100,
        )
        assert COST_PER_MQL[src][0] <= per_mql <= COST_PER_MQL[src][1], (name, per_mql)
        assert (
            COST_PER_OPPORTUNITY[src][0] <= per_opp <= COST_PER_OPPORTUNITY[src][1]
        ), (
            name,
            per_opp,
        )


@pytest.mark.parametrize(("variant", "seed"), CASES)
def test_most_mqls_that_do_not_convert_are_turned_down_for_a_reason_not_expired_for_capacity(
    variant, seed
):
    out = funnel(variant, seed)["unconverted_mql_outcomes"]
    rejected = {k.split(":")[1]: n for k, n in out.items() if k.startswith("Rejected:")}
    assert set(rejected) == FIT_REASONS
    expired = out.get("Expired:no_capacity", 0)
    assert sum(rejected.values()) >= 4 * expired or variant == "capacity_constrained"
    assert sum(rejected.values()) > 0.65 * sum(out.values())
    assert max(rejected.values()) < 0.6 * sum(
        rejected.values()
    )  # no single reason dominates
    if variant == "demand_limited":
        assert expired < 0.05 * sum(out.values())


def test_the_default_seed_books_about_nine_to_twelve_million_in_fy25():
    for variant in VARIANTS:
        assert 850_000_000 <= funnel(variant, 1)["bookings_cents"] <= 1_250_000_000


def test_enterprise_wins_less_often_than_the_other_segments_across_seeds_1_to_3():
    for variant in VARIANTS:
        rows = [funnel(variant, s)["win_rate_by_segment"] for s in (1, 2, 3)]

        def pooled(seg, rows=rows):
            total = sum(r[seg]["decided"] for r in rows)
            return sum(r[seg]["rate"] * r[seg]["decided"] for r in rows) / total

        assert pooled("Enterprise") < min(pooled("SMB"), pooled("Mid-Market")), variant


def test_the_manifest_notes_carry_the_realized_funnel_rates():
    import json
    from datetime import date

    from engine.harness.tests.generated_support import generated_dir

    out = generated_dir(
        CompanyParams.for_variant("demand_limited"), 1, [date(2025, 1, 24)]
    )
    manifest = json.loads((out / "truth" / "manifest.json").read_text())
    rates = manifest["funnel_rates"]
    assert set(rates) == {"FY24", "FY25"}
    f = funnel("demand_limited", 1)
    assert rates["FY25"]["mql_to_opportunity"] == f["mql_to_opportunity"]
    assert (
        rates["FY25"]["mql_to_opportunity_by_source"]
        == f["mql_to_opportunity_by_source"]
    )
