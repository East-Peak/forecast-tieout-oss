"""Offers per admission: a thin lane borrows from lanes of its own role in other teams before its team."""

import dataclasses

import numpy as np
import pytest

from engine.harness.contract.snapshot import Measure
from engine.harness.planning.inputs import THIN_ADMISSIONS, _offer_ratio
from engine.harness.tests.planning_support import make_snapshot

MONTHS = tuple(f"2025-{m:02d}" for m in range(1, 13))
ENDED = list(range(12))
# lane: (team, role, offers a month, admissions a month)
LANES = {
    "E-mql": ("T1", "mql", 100, 31),  # the marketing lane dominates its team
    "E-bdr": ("T1", "bdr", 6, 1),  # thin: 12 admissions a year
    "M-bdr": ("T2", "bdr", 14, 10),
    "S-bdr": ("T3", "bdr", 30, 20),
}


def build(spec=LANES):
    names = list(spec)
    n = len(MONTHS)
    arr = np.array([[spec[x][2]] * n for x in names], dtype=np.int64)
    adm = np.array([[spec[x][3]] * n for x in names], dtype=np.int64)
    teams = tuple(dict.fromkeys(spec[x][0] for x in names))
    snap = make_snapshot(
        MONTHS, [], lanes=names, teams=teams, lane_team=[spec[x][0] for x in names],
        arrivals=Measure(("lane", "month"), arr), admissions=Measure(("lane", "month"), adm),
    )  # fmt: skip
    roles = {i: spec[x][1] for i, x in enumerate(names)}
    return snap, roles


def test_a_thin_lane_borrows_from_lanes_of_its_role_in_other_teams_before_its_team():
    snap, roles = build()
    ratio, how = _offer_ratio(snap, ENDED, 12, roles)[1]
    # own 72 / 6 plus the other teams' bdr lanes 168 / 120 and 360 / 240: (72 + 168 + 360) / (12 + 120 + 240)
    assert ratio == pytest.approx(600 / 372)
    assert "other teams" in how and "BDR" in how and "12 months" in how


def test_without_roles_a_thin_lane_still_uses_its_team():
    snap, _ = build()
    ratio, how = _offer_ratio(snap, ENDED, 12)[1]
    assert ratio == pytest.approx((1200 + 72) / (372 + 12))
    assert how.startswith("its team's")


def test_a_lane_with_enough_admissions_keeps_its_own_ratio():
    snap, roles = build()
    ratio, how = _offer_ratio(snap, ENDED, 12, roles)[2]
    assert ratio == pytest.approx(14 / 10) and how.startswith("the lane's")


def test_with_no_same_role_lane_elsewhere_the_team_is_the_last_resort():
    spec = {
        **LANES,
        "M-bdr": ("T2", "ae_self", 14, 10),
        "S-bdr": ("T3", "run_rate", 30, 20),
    }
    snap, roles = build(spec)
    ratio, how = _offer_ratio(snap, ENDED, 12, roles)[1]
    assert ratio == pytest.approx((1200 + 72) / (372 + 12)) and how.startswith(
        "its team's"
    )


def test_other_teams_that_are_also_thin_together_fall_through_to_the_team():
    spec = {**LANES, "M-bdr": ("T2", "bdr", 2, 0), "S-bdr": ("T3", "bdr", 2, 0)}
    assert 12 < THIN_ADMISSIONS  # the pool holds only the lane's own 12
    snap, roles = build(spec)
    _ratio, how = _offer_ratio(snap, ENDED, 12, roles)[1]
    assert how.startswith("its team's")


def test_a_masked_lane_elsewhere_is_left_out_of_the_pool():
    snap, roles = build()
    arr = snap.arrivals
    mask = np.zeros_like(arr.missing)
    mask[3, 4] = True
    values = np.where(mask, 0, arr.values)
    snap = dataclasses.replace(snap, arrivals=Measure(arr.axes, values, mask))
    ratio, how = _offer_ratio(snap, ENDED, 12, roles)[1]
    assert ratio == pytest.approx((72 + 168) / (12 + 120)) and "other teams" in how


def test_marketing_and_run_rate_lanes_never_pool_across_teams():
    """Their admission share differs by team and channel, so another team's lanes say nothing of it."""
    for role in ("mql", "run_rate"):
        spec = {
            "A-thin": ("T1", role, 6, 1),
            "A-big": ("T1", "mql", 100, 31),
            "B": ("T2", role, 14, 10),
            "C": ("T3", role, 30, 20),
        }
        snap, roles = build(spec)
        ratio, how = _offer_ratio(snap, ENDED, 12, roles)[0]
        assert how.startswith("its team's"), role
        assert ratio == pytest.approx((72 + 1200) / (12 + 372))
