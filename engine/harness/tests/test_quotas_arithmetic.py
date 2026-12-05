"""The quota arithmetic (gate 3): ramp, weights, base quota, rounding, the over-assignment draw."""

from fractions import Fraction

from engine.harness.synth.params import SalesOrgParams
from engine.harness.synth.quotas import (
    base_quota_cents,
    draw_over_assignment,
    ramp_pct,
    seat_quota_cents,
)
from engine.harness.synth.rng import QUOTA_KEYS, Streams

RAMP = SalesOrgParams().quota_ramp


def test_the_ramp_is_zero_then_half_then_full_by_tenure_day():
    assert RAMP == ((30, 0), (90, 50))
    assert [ramp_pct(n, RAMP) for n in (1, 30, 31, 90, 91, 400)] == [
        0,
        0,
        50,
        50,
        100,
        100,
    ]


def test_a_full_seat_for_a_whole_quarter_has_weight_one_and_the_base_is_the_scaled_target():
    # one fully ramped seat, 90 days: weighted days 9000 percent-days; target 1,000,000 dollars
    target = 100_000_000
    assert base_quota_cents(target, 20, 90, 9000, 500_000) == 120_000_000
    # two seats: each seat carries half
    assert base_quota_cents(target, 20, 90, 18000, 500_000) == 60_000_000


def test_the_base_is_rounded_to_five_thousand_dollars():
    # 1,000,000 x 1.13 / 3 seats = 376,666.67 dollars -> 375,000
    assert base_quota_cents(100_000_000, 13, 90, 27000, 500_000) == 37_500_000
    assert base_quota_cents(100_000_000, 13, 90, 27000, 500_000) % 500_000 == 0


def test_zero_weighted_seats_means_no_base_quota():
    assert base_quota_cents(100_000_000, 20, 90, 0, 500_000) is None


def test_a_seat_quarter_total_is_the_base_times_its_weight_in_whole_cents():
    # a seat at 50 percent for 45 of 90 days and 100 for 45: weighted days 7500
    assert seat_quota_cents(37_500_000, 7500, 90) == Fraction(37_500_000 * 7500, 9000)
    assert seat_quota_cents(37_500_000, 7500, 90) == 31_250_000
    assert seat_quota_cents(10_000_001, 4500, 90) == 5_000_001  # half-up to whole cents
    assert seat_quota_cents(None, 4500, 90) == 0


def test_over_assignment_is_one_whole_percent_from_its_own_stream_between_ten_and_thirty():
    assert QUOTA_KEYS == ("quota_over",)
    draws = {draw_over_assignment(SalesOrgParams(), Streams(s)) for s in range(1, 200)}
    assert (
        min(draws) == 10 and max(draws) == 30 and all(isinstance(d, int) for d in draws)
    )
    assert draw_over_assignment(SalesOrgParams(), Streams(7)) == draw_over_assignment(
        SalesOrgParams(), Streams(7, replicate=3, fork_day=1)
    )  # one parameter per company, whatever the replicate
