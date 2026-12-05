"""Decision 3 of the contract layer: a seat quantity and one unit price per customer."""

from fractions import Fraction

import pytest

from engine.harness.synth.contracts import (
    round_half_up,
    seat_value,
    seats_for,
    unit_price,
)
from engine.harness.synth.params import CompanyParams

SPECS = CompanyParams().contracts.segments
US = [0.0, 0.001, 0.25, 0.5, 0.75, 0.999]


def test_round_half_up_rounds_halves_away_from_zero_on_exact_integers():
    assert round_half_up(5, 2) == 3
    assert round_half_up(7, 2) == 4
    assert round_half_up(10_000, 3) == 3333
    assert round_half_up(20_000, 3) == 6667
    assert round_half_up(1_200_000 * 73, 365) == 240_000
    assert round_half_up(0, 365) == 0


def test_seat_value_prices_seats_at_the_customers_exact_fraction():
    assert unit_price(10_000, 3) == Fraction(10_000, 3)  # $100.00 for three seats
    assert seat_value(1, 10_000, 3) == 3333
    assert seat_value(2, 10_000, 3) == 6667
    assert seat_value(3, 10_000, 3) == 10_000  # all seats: the annual value itself
    assert seat_value(4, 10_000, 3) == 13_333


@pytest.mark.parametrize("segment", ["SMB", "Mid-Market", "Enterprise"])
@pytest.mark.parametrize("u", US)
def test_a_typical_deal_gets_a_believable_price_within_the_seat_bounds(segment, u):
    spec = SPECS[segment]
    median = {"SMB": 12_000, "Mid-Market": 34_000, "Enterprise": 140_000}[segment]
    cents = median * 100
    seats = seats_for(cents, spec, u)
    lo, hi = spec.seats
    assert lo <= seats <= hi
    price = cents / seats / 100
    assert spec.unit_price[0] * 0.95 <= price <= spec.unit_price[1] * 1.05


@pytest.mark.parametrize("u", US)
def test_the_three_million_dollar_whale_stays_inside_enterprise_seats_and_prices(u):
    spec = SPECS["Enterprise"]
    seats = seats_for(300_000_000, spec, u)
    assert spec.seats[0] <= seats <= spec.seats[1]
    assert spec.unit_price[0] * 0.95 <= 3_000_000 / seats <= spec.unit_price[1] * 1.05


def test_seats_are_clamped_to_the_segment_bounds_and_never_zero():
    spec = SPECS["SMB"]
    assert seats_for(100_000, spec, 0.5) == spec.seats[0]  # $1,000: the floor
    assert seats_for(10**10, spec, 0.5) == spec.seats[1]
    assert seats_for(1, spec, 0.5) >= 1
