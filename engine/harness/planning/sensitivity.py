"""How much the gap bridge depends on how much thin lanes borrow from their parents.

The likelihood pins a thin lane's prior strength down poorly (`pooling.py` records its 95% profile
interval), and the dollars attributed to one assumption move with it more than the forecast total does.
`bridge_sensitivity` runs the complete bridge three times: with every fitted strength at its best (the
ordinary bridge, itself), and with every fitted strength at the low end ("borrow least") and the high end
("borrow most") of its own interval. Item dollars need not be monotone in the strength, so each figure
is reported as its three values, never as a bound or a confidence interval.

The bridge runs are point runs (no replicate draws), so the alternates cost two more evidence estimates
and two more bridges, nothing more. The caller supplies `reestimate`, which returns a state's evidence
estimated with a given `PoolOptions.strength_choice`: the estimate is the caller's to read data for.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from .assumptions import AssumptionSet
from .bridge import GapBridge, Item, State, gap_bridge

BORROW_LEAST = "borrow_least"
BORROW_MOST = "borrow_most"
CHOICES = {  # the run's name, and the `strength_choice` that produced it
    "best": "best",
    BORROW_LEAST: "interval_low",
    BORROW_MOST: "interval_high",
}


@dataclass(frozen=True)
class Triple:
    """One figure, in cents, from the three runs; None where that run gave none."""

    best: int | None
    borrow_least: int | None
    borrow_most: int | None


@dataclass(frozen=True, eq=False)
class BridgeSensitivity:
    bridges: dict[str, GapBridge]  # by run name: best, borrow_least, borrow_most

    def _triple(self, read: Callable[[GapBridge], int | None]) -> Triple:
        return Triple(*(read(self.bridges[name]) for name in CHOICES))

    def forecast_total(self) -> Triple:
        return self._triple(lambda b: b.total.forecast_cents)

    def forecast_by_lane(self) -> dict[str, Triple]:
        lanes = dict.fromkeys(x.lane for b in self.bridges.values() for x in b.by_lane)

        def of(lane):
            return lambda b: next(
                (x.forecast_cents for x in b.by_lane if x.lane == lane), None
            )

        return {lane: self._triple(of(lane)) for lane in lanes}

    def items(self) -> dict[tuple[str, str], tuple[Triple, Triple]]:
        """(removal, add-back) by (metric, plan lane), across every run's items."""
        keys = dict.fromkeys(
            (i.metric, i.plan_lane) for b in self.bridges.values() for i in b.items
        )

        def of(key, measure):
            def read(b):
                found = next(
                    (i for i in b.items if (i.metric, i.plan_lane) == key), None
                )
                return None if found is None else _cents(found, measure)

            return read

        return {
            key: (self._triple(of(key, "removal")), self._triple(of(key, "add_back")))
            for key in keys
        }


def _cents(item: Item, measure: str) -> int | None:
    return (
        item.removal_dollars if measure == "removal" else item.add_back_dollars
    ).cents


def bridge_sensitivity(
    freeze: State,
    today: State,
    plan_lines,
    as_of: date,
    options,
    reestimate: Callable[[State, str], AssumptionSet],
    best: GapBridge | None = None,
) -> BridgeSensitivity:
    """The bridge as `gap_bridge` gives it, and again with each state's evidence re-estimated at the
    low and the high end of every fitted strength's interval (`reestimate(state, strength_choice)`).
    A `best` bridge the caller already ran on these states is taken as the best run, not run again."""
    bridges = {"best": best or gap_bridge(freeze, today, plan_lines, as_of, options)}
    for name, choice in CHOICES.items():
        if name != "best":
            f = replace(freeze, evidence=reestimate(freeze, choice))
            t = replace(today, evidence=reestimate(today, choice))
            bridges[name] = gap_bridge(f, t, plan_lines, as_of, options)
    return BridgeSensitivity(bridges)
