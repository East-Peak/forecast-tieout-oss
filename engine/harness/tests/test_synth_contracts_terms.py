"""Decision 2 of the contract layer: annual terms on half-open intervals, anchored to the first start."""

from datetime import date

from engine.harness.synth.contracts import display_end, term, term_days


def test_a_term_is_half_open_and_its_displayed_end_is_the_day_before_the_boundary():
    start, boundary = term(date(2025, 2, 1), 0)
    assert (start, boundary) == (date(2025, 2, 1), date(2026, 2, 1))
    assert display_end(boundary) == date(2026, 1, 31)
    assert term_days(date(2025, 2, 1), 0) == 365


def test_a_renewal_starts_on_the_boundary_so_no_day_is_counted_twice():
    first, second = term(date(2025, 1, 31), 0), term(date(2025, 1, 31), 1)
    assert first[1] == second[0] == date(2026, 1, 31)
    assert display_end(first[1]) < second[0]


def test_a_february_29_anchor_shows_as_february_28_and_returns_to_february_29():
    anchor = date(2024, 2, 29)
    boundaries = [term(anchor, k)[1] for k in range(4)]
    assert boundaries == [
        date(2025, 2, 28),
        date(2026, 2, 28),
        date(2027, 2, 28),
        date(2028, 2, 29),
    ]
    assert term(anchor, 3)[0] == date(2027, 2, 28)
    assert [term_days(anchor, k) for k in range(4)] == [365, 365, 365, 366]


def test_terms_across_a_leap_day_count_its_366_days():
    assert term_days(date(2023, 6, 15), 0) == 366
    assert term_days(date(2024, 6, 15), 0) == 365
