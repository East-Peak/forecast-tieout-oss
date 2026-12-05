"""Quotas for AE seats (spec "Forecast tieout: sales-org data", gate 3).

A quota is a plan-date assignment of a segment's new-business target to AE seats by fiscal quarter.
Everything here is an annotation: it reads the finished roster only through what was knowable on
each recording day, draws only from its own keyed stream, and gives no existing object a field or a
row. The over-assignment, the ramp and the departure relief are synthetic assumptions of ours.
"""

from fractions import Fraction

from .params import SalesOrgParams
from .rng import Streams


def ramp_pct(tenure_day: int, ramp: tuple[tuple[int, int], ...]) -> int:
    """Percent of quota carried on a tenure day (day 1 is the start day); 100 past the last step."""
    for through, pct in ramp:
        if tenure_day <= through:
            return pct
    return 100


def _half_up(x: Fraction) -> int:
    return (2 * x.numerator + x.denominator) // (2 * x.denominator)


def base_quota_cents(
    target: int, over_pct: int, quarter_days: int, weighted_pct_days: int, step: int
) -> int | None:
    """Quota of one fully ramped seat for a quarter: the target times (1 + over-assignment) over the
    weighted seat-quarters (the sum of each seat's ramp-weighted days over the quarter's days),
    rounded to `step` cents. `weighted_pct_days` is that sum in percent-days. None when no seat has
    any weight: the segment-quarter has no base quota."""
    if weighted_pct_days <= 0:
        return None
    exact = Fraction(target * (100 + over_pct) * quarter_days, weighted_pct_days)
    return _half_up(exact / step) * step


def seat_quota_cents(
    base: int | None, weighted_pct_days: int, quarter_days: int
) -> int:
    """A seat's quota for a quarter: the base times its weight, in whole cents (half up)."""
    if base is None:
        return 0
    return _half_up(Fraction(base * weighted_pct_days, 100 * quarter_days))


def draw_over_assignment(p: SalesOrgParams, streams: Streams) -> int:
    """The company's over-assignment in whole percent: one draw from the `quota_over` stream."""
    lo, hi = p.over_assignment_pct
    return lo + int(streams.uniform("quota_over") * (hi - lo + 1))
