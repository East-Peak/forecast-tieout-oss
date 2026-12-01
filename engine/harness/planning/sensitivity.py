"""How much the gap bridge depends on how much thin lanes borrow from their parents, one family at a time.

The likelihood pins a thin lane's prior strength down poorly (`pooling.py` records its 95% profile
interval), and the dollars attributed to one assumption move with it more than the forecast total does.
Moving every strength at once would confound an item's own softness with a changed background, so the
strengths move one pooling FAMILY at a time (`estimate.FAMILIES`: win and timing, deal size, reopening,
offers per MQL, BDR output, AE self-sourcing, run rate). For each family that has a fitted strength the
complete bridge is run twice more, with every strength of that family fitted at the low end ("borrow
least") and at the high end ("borrow most") of its own 95% profile interval; everything else stays at its
best. The best run is the ordinary bridge, itself.

Inside a family the choice is applied top down: a descendant's endpoint is that of the interval fitted
around its already-moved parent, which is not the endpoint its best run recorded (`pooling._strength_fit`).

An item's three values come from the runs of the family that feeds its own estimate (`plan_assumptions.
MAPPING`: the assumption kind its metric reads). An item whose own estimate has no fitted strength to move
is `not_varied`, with the reason, never three equal numbers. Item dollars need not be monotone in the
strength, so every figure is its three values, never a bound or a confidence interval. The runs are point
runs (no replicate draws): the cost is two more evidence estimates (freeze and today) and one more bridge
per family and end. The caller supplies `reestimate(state, {family: choice})`, which returns the state's
evidence and the strength fits it made, by family, so the alternates can be told apart from the best.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date

from .assumptions import AssumptionSet
from .bridge import GapBridge, Item, State, gap_bridge
from .estimate import FAMILIES
from .plan_assumptions import MAPPING

BORROW_LEAST = "borrow_least"
BORROW_MOST = "borrow_most"
CHOICES = {  # the run's name, and the strength choice that produced it
    "best": "best",
    BORROW_LEAST: "interval_low",
    BORROW_MOST: "interval_high",
}
ALTERNATES = (BORROW_LEAST, BORROW_MOST)


@dataclass(frozen=True)
class Triple:
    """One figure, in cents, from the three runs; None where that run gave none. `coverage_differs` says
    what differs between the runs in which lanes each could forecast ("" when nothing does)."""

    best: int | None
    borrow_least: int | None
    borrow_most: int | None
    coverage_differs: str = ""


@dataclass(frozen=True)
class Witness:
    """What one evidence estimate made with `requested` choices reports it did: for each family, the
    distinct choices of the strengths it fitted (a family with none fitted is absent)."""

    state: str  # freeze | today
    requested: tuple[tuple[str, str], ...]
    observed: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class ItemSensitivity:
    """An item's removal and add-back from the runs of its own family, or why it is not varied."""

    family: str | None
    removal: Triple | None
    add_back: Triple | None
    not_varied: str = ""


@dataclass(frozen=True, eq=False)
class FamilyRuns:
    family: str
    skipped: str  # why no bridge was run for the family, or ""
    counts: dict  # state -> fitted, open_high, moved_borrow_least, moved_borrow_most
    bridges: dict[str, GapBridge] = field(default_factory=dict)
    unchanged: tuple[
        str, ...
    ] = ()  # runs whose bridge is the best one: no strength moved
    witnesses: dict[str, tuple[Witness, ...]] = field(default_factory=dict)


def _witness(state: str, requested: dict, fits: dict) -> Witness:
    return Witness(
        state,
        tuple(sorted(requested.items())),
        tuple(
            (family, tuple(sorted({f.choice for f in made})))
            for family, made in sorted(fits.items())
            if made
        ),
    )


def _fitted(fits: dict, family: str) -> list:
    return [f for f in fits.get(family, ()) if f.source == "empirical_bayes"]


def _moved(fits: dict, family: str) -> int:
    """Fitted strengths that are not at their best: the best is the largest strength of the plateau."""
    return sum(
        f.choice != "best" and f.strength != f.plateau[1] for f in _fitted(fits, family)
    )


def _signature(b: GapBridge, lane: str | None) -> dict:
    """Which lanes the runs C and D could forecast (and which rest on a fallback), on a top lane or in total."""
    sig = {
        (s.run, s.lane): (s.unavailable, s.filled)
        for s in b.run_status
        if s.run in ("C", "D") and (lane is None or s.lane == lane)
    }
    for x in b.by_lane:
        if lane is None or x.lane == lane:
            sig[("comparable", x.lane)] = (x.comparable, x.not_comparable)
    return sig


def _coverage_differs(bridges: list[GapBridge], lane: str | None) -> str:
    base = _signature(bridges[0], lane)
    out = []
    for b in bridges[1:]:
        other = _signature(b, lane)
        out += [
            f"{'/'.join(k)}: {base.get(k)} against {other.get(k)}"
            for k in sorted(set(base) | set(other))
            if base.get(k) != other.get(k)
        ]
    return "; ".join(dict.fromkeys(out))


@dataclass(frozen=True, eq=False)
class BridgeSensitivity:
    best: GapBridge
    families: dict[
        str, FamilyRuns
    ]  # every family, in `FAMILIES` order; skipped ones carry the reason
    best_witnesses: tuple[Witness, ...] | None = (
        None  # the best run's own estimates (freeze, today), if recorded
    )

    def varied(self) -> dict[str, FamilyRuns]:
        return {k: f for k, f in self.families.items() if not f.skipped}

    def _triple(self, family: str, read, lane: str | None) -> Triple:
        runs = self.families[family].bridges
        b = [self.best, runs[BORROW_LEAST], runs[BORROW_MOST]]
        return Triple(*(read(x) for x in b), _coverage_differs(b, lane))

    def forecast_total(self) -> dict[str, Triple]:
        return {
            k: self._triple(k, lambda b: b.total.forecast_cents, None)
            for k in self.varied()
        }

    def forecast_by_lane(self) -> dict[str, dict[str, Triple]]:
        def of(lane):
            return lambda b: next(
                (x.forecast_cents for x in b.by_lane if x.lane == lane), None
            )

        return {
            k: {x.lane: self._triple(k, of(x.lane), x.lane) for x in self.best.by_lane}
            for k in self.varied()
        }

    def items(self) -> dict[tuple[str, str], ItemSensitivity]:
        keys = dict.fromkeys(
            (i.metric, i.plan_lane) for b in self._all() for i in b.items
        )
        return {key: self._item(*key) for key in keys}

    def _all(self) -> list[GapBridge]:
        return [
            self.best,
            *(b for f in self.families.values() for b in f.bridges.values()),
        ]

    def _item(self, metric: str, lane: str) -> ItemSensitivity:
        kind = MAPPING.get(metric, (None,))[0]
        family = kind if kind in FAMILIES else None
        if family is None:
            return ItemSensitivity(
                None, None, None,
                f"its estimate ({kind or metric}) is not pooled, so it has no prior strength to vary",
            )  # fmt: skip
        if self.families[family].skipped:
            return ItemSensitivity(
                family, None, None, f"{family}: {self.families[family].skipped}"
            )

        def read(measure):
            def of(b):
                found = next(
                    (i for i in b.items if (i.metric, i.plan_lane) == (metric, lane)),
                    None,
                )
                return None if found is None else _cents(found, measure)

            return of

        return ItemSensitivity(
            family,
            self._triple(family, read("removal"), None),
            self._triple(family, read("add_back"), None),
        )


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
    reestimate: Callable[[State, dict], tuple[AssumptionSet, dict]],
    best: GapBridge | None = None,
    best_fits: dict | None = None,
) -> BridgeSensitivity:
    """The bridge as `gap_bridge` gives it, and for each pooling family with a fitted strength, again with
    each state's evidence re-estimated with that family alone at the low and at the high end of its
    intervals (`reestimate(state, {family: choice})` returns the evidence and its fits by family). A family
    with no fitted strength gets no run; an end at which no strength moves reuses the best bridge. A
    `best` bridge already run on these states is taken as the best run; `best_fits` are the fits
    ({"freeze": ..., "today": ...}) of the estimates that built the two states, kept as the best run's witness."""
    best = best or gap_bridge(freeze, today, plan_lines, as_of, options)
    states = (("freeze", freeze), ("today", today))
    families: dict[str, FamilyRuns] = {}
    for family in FAMILIES:
        counts = {}
        bridges, witnesses, unchanged = {}, {}, []
        for name in ALTERNATES:
            requested = {family: CHOICES[name]}
            made = [(label, *reestimate(state, requested)) for label, state in states]
            witnesses[name] = tuple(
                _witness(label, requested, f) for label, _, f in made
            )
            for label, _, fits in made:
                row = counts.setdefault(label, {})
                row["fitted"] = len(_fitted(fits, family))
                row["open_high"] = sum(
                    f.interval_open[1] for f in _fitted(fits, family)
                )
                row[f"moved_{name}"] = _moved(fits, family)
            if not any(counts[label]["fitted"] for label, _ in states):
                break
            if not any(counts[label][f"moved_{name}"] for label, _ in states):
                unchanged.append(name)
                bridges[name] = best
                continue
            f, t = (
                replace(s, evidence=e)
                for (_, s), (_, e, _) in zip(states, made, strict=True)
            )
            bridges[name] = gap_bridge(f, t, plan_lines, as_of, options)
        if not any(counts[label]["fitted"] for label, _ in states):
            families[family] = FamilyRuns(
                family, "no fitted strength: every strength is given or a fallback",
                counts, witnesses=witnesses,
            )  # fmt: skip
        elif len(unchanged) == len(ALTERNATES):
            families[family] = FamilyRuns(
                family, "no fitted strength moves from its best at either end of its interval",
                counts, witnesses=witnesses,
            )  # fmt: skip
        else:
            families[family] = FamilyRuns(
                family, "", counts, bridges, tuple(unchanged), witnesses
            )
    recorded = None
    if best_fits is not None:
        recorded = tuple(_witness(label, {}, best_fits[label]) for label, _ in states)
    return BridgeSensitivity(best, families, recorded)
