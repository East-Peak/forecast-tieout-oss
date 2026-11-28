"""Past the reach of the evidence a deal still resolves: parent curve, then a flagged constant-hazard tail."""

import numpy as np
import pytest

from engine.harness.planning.assumptions import WinProbability
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.tests.forecast_support import (
    AS_OF,
    cell,
    evidence,
    incidence,
    win_probability,
    with_assumptions,
    world,
)


def run(ev, horizon=12):
    snap, deals, roster, _ = world()
    zero = ForecastOptions(
        arrivals={"Paid": [0.0] * horizon, "Partner": [0.0] * horizon}
    )
    return forecast(snap, deals, roster, ev, AS_OF, horizon, zero)


def test_twelve_open_deals_with_ten_day_support_keep_resolving_on_a_flagged_constant_tail():
    thin = win_probability(0.002, 0.002, support=10)
    ev = with_assumptions(
        evidence(), **{"win_probability|Paid": thin, "win_probability|Partner": thin}
    )
    fc = run(ev)
    days = 365  # twelve months from the as-of date
    assert fc.open_end[:, -1].sum() == pytest.approx(
        12 * np.exp(-0.004 * days), rel=0.01
    )
    assert fc.wins.sum() == pytest.approx(
        fc.losses.sum(), rel=0.01
    )  # equal rates: equal sides
    assert fc.wins_open[:, 1:].sum() > 0  # not a single month of wins and then nothing
    flag = next(f for f in fc.flags if f.code == "assumed_tail")
    assert "constant hazard" in flag.message


def test_beyond_a_cells_support_the_parent_curves_conditional_hazards_apply():
    short = incidence(0.005, 0.005, 10)  # the cell: 1% a day, then silence
    parent = incidence(
        0.01, 0.02, 400
    )  # the lane's creation curve: 3% a day, a third wins
    wp = WinProbability(
        tuple(
            cell(s, a, short)
            for s in ("Early", "Late")
            for a in ("0-90d", "91-180d", "181d+")
        ),
        cell(None, None, parent),
    )
    ev = with_assumptions(
        evidence(), **{"win_probability|Paid": wp, "win_probability|Partner": wp}
    )
    fc = run(ev)
    s10 = np.exp(-0.1)
    days = 365
    expected_wins = 12 * (
        0.5 * (1 - s10) + s10 * (1 / 3) * (1 - np.exp(-0.03 * (days - 10)))
    )
    assert fc.wins.sum() == pytest.approx(expected_wins, rel=0.01)
