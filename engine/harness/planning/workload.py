"""The carrying ceiling: concurrent open deals one ramped AE can carry.

A stock of open deals only reveals the ceiling in months where the ceiling bound admissions.
A month is **admission-constrained** when demand was waiting or expired for capacity (a
non-empty queue at month end, or a capacity exit) AND admissions were positive: a team that
admitted nothing may simply be over its ceiling after a departure. Departure-overhang months
(the team's heads fell in this month or either of the two before) are excluded; a month with
no admissions is never constrained, which also drops months where the stock sits above the
running estimate while admissions have stopped. A team with no waiting demand and no capacity
exits is `unidentified` whatever its stock: congestion that only stretches durations is not a
ceiling.

In a constrained month the stock when the cap bound lies between the stock at month end
(`open_end`: a lower bound, the cap may have bound earlier) and the stock after admissions and
reopenings, before the month's exits (`open_start + admissions + reopened`: an upper bound).
Per ramped head, the medians of those two series over the constrained months are reported as
the interval, and the estimate is a declared upper-middle quantile of the lower-bound series
(the month-end stock is the cap whenever demand kept pressing to the end of the month), kept
inside the interval. With fewer than `min_constrained` such months the result is
`unidentified` and carries the highest stock per head seen (an observed floor).

Convention: ramped heads are counted at month end, like `Snapshot.heads` and `open_end`; from
the roster the weight of each AE at the last day of the month by a carry-ramp curve (separate
from the sourcing ramp). Teams are estimated alone, never shrunk toward one another.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import Snapshot

from . import priors
from .assumptions import CarryingCeiling
from .clock import check_clocks
from .roster import RampCurve, exposure, month_bounds, people_at, to_day

DEFAULT_CARRY_RAMP = RampCurve(priors.CARRY_RAMP_WEIGHTS)
NEEDED = ("open_end", "open_start", "admissions", "reopened")


@dataclass(frozen=True)
class CeilingOptions:
    quantile: float = 0.75  # of the lower-bound series, for the point estimate
    min_constrained: int = (
        3  # admission-constrained months needed to identify a ceiling
    )
    overhang_months: int = (
        2  # a fall in heads this many months back (or now) excludes a month
    )
    min_ramped_heads: float = 1.0
    capacity_reasons: tuple[str, ...] = ("capacity",)  # substrings of the exit reasons
    carry_ramp: RampCurve = DEFAULT_CARRY_RAMP
    role: str = "AE"


@dataclass(frozen=True)
class CeilingResult:
    team: str
    payload: CarryingCeiling
    ramped_source: str  # snapshot | roster | none
    completeness: str
    parent: str | None = None  # kept for provenance; teams are never pooled
    weight: float | None = None


def _unavailable(team: str, why: str, source: str = "none") -> CeilingResult:
    return CeilingResult(
        team, CarryingCeiling(None, "unavailable", why), source, "incomplete"
    )


def ramped_heads_by_month(
    snap: Snapshot, t: int, team: str, people, options: CeilingOptions
):
    """(ramped heads, all heads, source) by month at month end, or (None, None, reason)."""
    rm, hm = snap.ramped_heads, snap.heads
    if not rm.missing[t].any() and rm.bound == "exact" and not hm.missing[t].any():
        return rm.values[t].astype(float), hm.values[t].astype(float), "snapshot"
    if not any(p.role == options.role and p.team == team for p in people):
        return (
            None,
            None,
            f"ramped_heads is masked and the roster has no {options.role} on {team}",
        )
    ex = exposure(people, options.carry_ramp, (team,), snap.months, options.role)
    return ex.ramped_at_month_end[0], ex.heads()[0].astype(float), "roster"


def _estimate_team(snap: Snapshot, t: int, people, T, options: CeilingOptions, months):
    team = snap.teams[t]
    if any(getattr(snap, n).bound == "lower_bound" for n in NEEDED):
        return _unavailable(
            team, "the workload stock is a lower_bound, which cannot show a ceiling"
        )
    team_of = {n: snap.by_team(getattr(snap, n)) for n in NEEDED}
    gone = [n for n, m in team_of.items() if m.missing[t].all()]
    if gone:
        return _unavailable(team, f"{', '.join(gone)} masked: no workload stock")
    ramped, heads, source = ramped_heads_by_month(snap, t, team, people, options)
    if ramped is None:
        return _unavailable(team, source)
    n_months = len(snap.months)
    ended = np.array([month_bounds(m)[1] <= T for m in snap.months])
    known = ~np.any([team_of[n].missing[t] for n in NEEDED], axis=0)
    usable = ended & known & (ramped >= options.min_ramped_heads)
    if not usable.any():
        return _unavailable(
            team, "no month with ramped heads and a known stock", source
        )

    queue = snap.by_team(snap.queue_end)
    lanes = [i for i, x in enumerate(snap.lane_team) if x == team]
    reasons = [
        i
        for i, r in enumerate(snap.exit_reasons)
        if any(s in r for s in options.capacity_reasons)
    ]
    cut = np.ix_(lanes, range(n_months), reasons)
    exits_known = bool(reasons) and not snap.exits.missing[cut].any()
    queue_known = not queue.missing[t].any()
    floor = _floor(team_of["open_end"].values[t], ramped, heads, usable, options)
    if not (exits_known or queue_known):
        why = "queue_end and exits are masked: cannot tell whether demand pressed on capacity"
        return CeilingResult(
            team,
            CarryingCeiling(
                None,
                "unidentified",
                why,
                months_used=int(usable.sum()),
                observed_upper_tail=floor,
            ),
            source,
            "incomplete",
        )
    pressed = np.zeros(n_months, dtype=bool)
    if queue_known:
        pressed |= queue.values[t] > 0
    if exits_known:
        pressed |= snap.exits.values[cut].sum(axis=(0, 2)) > 0
    fell = np.zeros(n_months, dtype=bool)
    for k in range(1, n_months):
        if heads[k] < heads[k - 1]:
            fell[k : k + options.overhang_months + 1] = True
    admitted = (team_of["admissions"].values[t] + team_of["reopened"].values[t]) > 0
    constrained = usable & pressed & admitted & ~fell
    chosen = np.flatnonzero(constrained)
    if (
        months is not None
    ):  # a resample of months (with repeats): the same rule on those months
        chosen = np.array([m for m in months if constrained[m]], dtype=int)
    overhang = int((usable & pressed & fell).sum())
    used = int(usable.sum())
    if len(chosen) < options.min_constrained:
        why = (
            f"{len(chosen)} admission-constrained months ({options.min_constrained} needed): demand waiting or expired "
            f"for capacity while admissions were positive and no departure overhang; the stock reached {floor:.1f} per ramped AE, "
            "which may be below the ceiling or above it"
        )
        return CeilingResult(
            team,
            CarryingCeiling(
                None,
                "unidentified",
                why,
                months_used=used,
                constrained_months=len(chosen),
                excluded_overhang_months=overhang,
                observed_upper_tail=floor,
            ),
            source,
            "complete",
        )
    low_series = team_of["open_end"].values[t][chosen] / ramped[chosen]
    stock_after = (
        team_of["open_start"].values[t]
        + team_of["admissions"].values[t]
        + team_of["reopened"].values[t]
    )[chosen]
    low, high = (
        float(np.median(low_series)),
        float(np.median(stock_after / ramped[chosen])),
    )
    point = float(
        np.clip(np.quantile(low_series, options.quantile), low, max(low, high))
    )
    payload = CarryingCeiling(
        point,
        "estimated",
        "",
        low,
        high,
        options.quantile,
        used,
        len(chosen),
        overhang,
        floor,
    )
    return CeilingResult(team, payload, source, "complete")


def _floor(stock, ramped, heads, usable, options) -> float | None:
    """The highest month-end stock per ramped head seen outside a departure overhang."""
    fell = np.zeros(len(stock), dtype=bool)
    for k in range(1, len(stock)):
        if heads[k] < heads[k - 1]:
            fell[k : k + options.overhang_months + 1] = True
    ok = usable & ~fell
    return float((stock[ok] / ramped[ok]).max()) if ok.any() else None


def estimate_ceilings(
    snapshot: Snapshot,
    as_of,
    known_at,
    options: CeilingOptions = CeilingOptions(),
    months=None,
) -> dict[str, CeilingResult]:
    """One result per team, each from its own months. `months` (indices, repeats allowed) restricts
    the constrained months to a resample, for the bootstrap."""
    T = to_day(check_clocks(as_of, known_at)[0])
    people = people_at(snapshot.roster, as_of, known_at)
    return {
        team: _estimate_team(snapshot, t, people, T, options, months)
        for t, team in enumerate(snapshot.teams)
    }
