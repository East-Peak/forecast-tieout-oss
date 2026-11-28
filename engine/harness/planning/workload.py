"""The carrying ceiling: concurrent open deals one ramped AE can carry.

Estimated from the workload stock of a Snapshot, per team: open deals at month
end over ramped AE heads, and the upper tail of that ratio across the team's
months (a declared quantile). A stock only reveals a ceiling if demand pressed
against it, so the estimator also needs months in which demand was waiting on, or
turned away by, capacity (a non-empty queue at month end or a capacity exit), and
those months must sit at the tail. Without that it says `unidentified`, and what
the stock reached; it never reports the tail of a stock that was never tested as a
ceiling. With a masked or lower-bound stock, or no way to count ramped heads, it
says `unavailable` and why.

Ramped heads come from the snapshot when it carries them, otherwise from the
roster with a carrying-ramp curve (separate from the sourcing ramp; the
default counts a new AE 0 in tenure month 1, half in month 2 and fully after).

A team with few usable months is shrunk toward the other identified teams'
month-weighted ceiling, with the declared strength `min_months`.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import Snapshot

from .assumptions import CarryingCeiling
from .clock import check_clocks
from .roster import RampCurve, exposure, month_bounds, people_at, to_day

DEFAULT_CARRY_RAMP = RampCurve((0.0, 0.5))


@dataclass(frozen=True)
class CeilingOptions:
    quantile: float = 0.9
    near: float = 0.8  # "at the ceiling": within this share of the estimate
    min_binding: int = (
        3  # months of demand pressing on capacity needed to identify a ceiling
    )
    min_months: int = (
        12  # fewer usable months than this are pooled toward the other teams
    )
    min_ramped_heads: float = 1.0
    capacity_reasons: tuple[str, ...] = ("capacity",)  # substrings of the exit reasons
    carry_ramp: RampCurve = DEFAULT_CARRY_RAMP
    role: str = "AE"


@dataclass(frozen=True)
class CeilingResult:
    team: str
    payload: CarryingCeiling
    parent: str | None
    weight: float | None  # weight on the parent when pooled
    ramped_source: str  # snapshot | roster | none
    completeness: str


def _unavailable(team: str, why: str, source: str = "none") -> CeilingResult:
    payload = CarryingCeiling(None, "unavailable", why)
    return CeilingResult(team, payload, None, None, source, "incomplete")


def _ramped_heads(snap: Snapshot, t: int, team: str, people, options: CeilingOptions):
    """(array by month, source) or (None, reason)."""
    m = snap.ramped_heads
    if not m.missing[t].any() and m.bound == "exact":
        return m.values[t].astype(float), "snapshot"
    if not any(p.role == options.role and p.team == team for p in people):
        return (
            None,
            f"ramped_heads is masked and the roster has no {options.role} on {team}",
        )
    ex = exposure(people, options.carry_ramp, (team,), snap.months, options.role)
    return ex.ramped_months()[0], "roster"


def _estimate_team(snap: Snapshot, t: int, people, T, options: CeilingOptions):
    team = snap.teams[t]
    stock = snap.by_team(snap.open_end)
    if snap.open_end.bound == "lower_bound":
        return _unavailable(
            team, "open_end is a lower_bound, which cannot show an upper tail"
        )
    if stock.missing[t].all():
        return _unavailable(team, "open_end is masked: no workload stock")
    heads, source = _ramped_heads(snap, t, team, people, options)
    if heads is None:
        return _unavailable(team, source)
    ended = np.array([month_bounds(m)[1] <= T for m in snap.months])
    usable = ended & ~stock.missing[t] & (heads >= options.min_ramped_heads)
    if not usable.any():
        return _unavailable(
            team, "no month with ramped heads and a known stock", source
        )
    ratio = stock.values[t][usable] / heads[usable]
    tail = float(np.quantile(ratio, options.quantile))
    used = int(usable.sum())

    queue = snap.by_team(snap.queue_end)
    lanes = [i for i, x in enumerate(snap.lane_team) if x == team]
    reasons = [
        i
        for i, r in enumerate(snap.exit_reasons)
        if any(s in r for s in options.capacity_reasons)
    ]
    exits = snap.exits
    exits_known = (
        bool(reasons)
        and not exits.missing[np.ix_(lanes, range(len(snap.months)), reasons)].any()
    )
    queue_known = not queue.missing[t].any()
    if not (exits_known or queue_known):
        why = "queue_end and exits are masked: cannot tell whether demand pressed on capacity"
        return CeilingResult(
            team,
            CarryingCeiling(
                None, "unidentified", why, options.quantile, used, 0, 0, tail
            ),
            None,
            None,
            source,
            "incomplete",
        )
    pressed = np.zeros(len(snap.months), dtype=bool)
    if queue_known:
        pressed |= queue.values[t] > 0
    if exits_known:
        pressed |= (
            exits.values[np.ix_(lanes, range(len(snap.months)), reasons)].sum(
                axis=(0, 2)
            )
            > 0
        )
    binding = int((pressed & usable).sum())
    near = int((ratio >= options.near * tail).sum())

    def unidentified(why: str) -> CeilingResult:
        payload = CarryingCeiling(
            None, "unidentified", why, options.quantile, used, near, binding, tail
        )
        return CeilingResult(team, payload, None, None, source, "complete")

    if binding < options.min_binding:
        return unidentified(
            f"demand never pressed on capacity ({binding} months with a waiting queue or capacity exits, "
            f"{options.min_binding} needed): the stock reached {tail:.1f} per ramped AE but that may be below any ceiling"
        )
    at_pressure = float(
        np.median(stock.values[t][pressed & usable] / heads[pressed & usable])
    )
    if at_pressure < options.near * tail:
        return unidentified(
            f"demand pressed on capacity while the stock sat at {at_pressure:.1f} per ramped AE, "
            f"well under its own {options.quantile:.0%} tail of {tail:.1f}: the tail is not a ceiling"
        )
    payload = CarryingCeiling(
        tail, "estimated", "", options.quantile, used, near, binding, tail
    )
    return CeilingResult(team, payload, None, None, source, "complete")


def estimate_ceilings(
    snapshot: Snapshot, as_of, known_at, options: CeilingOptions = CeilingOptions()
) -> dict[str, CeilingResult]:
    """One result per team, with teams of few months pooled toward the identified others."""
    T = to_day(check_clocks(as_of, known_at)[0])
    people = people_at(snapshot.roster, as_of, known_at)
    out = {
        team: _estimate_team(snapshot, t, people, T, options)
        for t, team in enumerate(snapshot.teams)
    }
    for team, res in list(out.items()):
        p = res.payload
        if p.status != "estimated" or p.months_used >= options.min_months:
            continue
        others = [
            r for k, r in out.items() if k != team and r.payload.status == "estimated"
        ]
        if not others:
            continue
        months = np.array([r.payload.months_used for r in others], dtype=float)
        pooled = float(np.average([r.payload.ceiling for r in others], weights=months))
        w = options.min_months / (p.months_used + options.min_months)
        shrunk = (1 - w) * p.ceiling + w * pooled
        parent = others[0].team if len(others) == 1 else "other teams"
        payload = CarryingCeiling(
            shrunk, "estimated", f"{p.months_used} months: pooled toward {parent}",
            p.quantile, p.months_used, p.months_at_ceiling, p.binding_months, p.observed_upper_tail,
        )  # fmt: skip
        out[team] = CeilingResult(
            team, payload, parent, w, res.ramped_source, res.completeness
        )
    return out
