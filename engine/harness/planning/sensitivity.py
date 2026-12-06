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

import os
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from multiprocessing import get_context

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
END = {BORROW_LEAST: 0, BORROW_MOST: 1}  # the index of the interval end each run takes
NOT_RUN = "feeds no plan assumption"
FEEDING = frozenset(
    kind for kind, _ in MAPPING.values()
)  # the assumption kinds a plan metric reads


@dataclass(frozen=True)
class Triple:
    """One figure, in cents, from the three runs; None where that run gave none. `coverage_differs` says
    what differs between the runs in which lanes each could forecast ("" when nothing does)."""

    best: int | None
    borrow_least: int | None
    borrow_most: int | None
    coverage_differs: str = ""
    unchanged: tuple[
        str, ...
    ] = ()  # the ends where no strength of the family moved: equal to best by reuse


@dataclass(frozen=True)
class Witness:
    """What one evidence estimate made with `requested` choices reports it did: for each family, the
    distinct choices of the strengths it fitted (a family with none fitted is absent)."""

    state: str  # freeze | today
    requested: tuple[tuple[str, str], ...]
    observed: tuple[tuple[str, tuple[str, ...]], ...]
    reused: bool = (
        False  # the best state was kept: nothing of this family could move in it
    )


@dataclass(frozen=True)
class ItemSensitivity:
    """An item's removal and add-back from the runs of its own family, or why it is not varied."""

    family: str | None
    removal: Triple | None
    add_back: Triple | None
    not_varied: str = ""
    bound_counts: dict = field(
        default_factory=dict
    )  # end -> (moved strengths at the search bound, moved), over the family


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
    not_run: str = ""  # why the family was not run at all


def _witness(state: str, requested: dict, fits: dict, reused: bool = False) -> Witness:
    return Witness(
        state,
        tuple(sorted(requested.items())),
        tuple(
            (family, tuple(sorted({f.choice for f in made})))
            for family, made in sorted(fits.items())
            if made
        ),
        reused,
    )


def _fitted(fits: dict, family: str) -> list:
    return [f for f in fits.get(family, ()) if f.source == "empirical_bayes"]


def _moved(fits: dict, family: str) -> int:
    """Fitted strengths that are not at their best: the best is the largest strength of the plateau."""
    return sum(
        f.choice != "best" and f.strength != f.plateau[1] for f in _fitted(fits, family)
    )


def _at_bound(fits: dict, family: str, end: int) -> int:
    """Moved strengths whose chosen end of the interval is the search bound (an open end), not an estimate."""
    return sum(
        f.interval_open[end]
        for f in _fitted(fits, family)
        if f.choice != "best" and f.strength != f.plateau[1]
    )


def _can_move(fits: dict, family: str, end: int) -> bool:
    """Whether any fitted strength of the family could move to that end: if none of the best fits has an
    interval end other than its best, no strength moves, nor does any below it (their parents stay put)."""
    return any(f.interval[end] != f.plateau[1] for f in _fitted(fits, family))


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
        return {
            k: f for k, f in self.families.items() if not f.skipped and not f.not_run
        }

    def _triple(self, family: str, read, lane: str | None) -> Triple:
        runs = self.families[family].bridges
        b = [self.best, runs[BORROW_LEAST], runs[BORROW_MOST]]
        unchanged = tuple(self.families[family].unchanged)
        return Triple(*(read(x) for x in b), _coverage_differs(b, lane), unchanged)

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
                f"its estimate ({(kind or metric).replace('_', ' ')}) is not pooled, so it has no prior strength to vary",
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

        counts = self.families[family].counts
        bound = {
            name: (
                sum(c.get(f"at_bound_{name}", 0) for c in counts.values()),
                sum(c.get(f"moved_{name}", 0) for c in counts.values()),
            )
            for name in ALTERNATES
        }
        return ItemSensitivity(
            family,
            self._triple(family, read("removal"), None),
            self._triple(family, read("add_back"), None),
            bound_counts=bound,
        )


def _cents(item: Item, measure: str) -> int | None:
    return (
        item.removal_dollars if measure == "removal" else item.add_back_dollars
    ).cents


@dataclass(frozen=True)
class _Alternate:
    """One rerun, everything it reads, so a worker process needs nothing but this (and the module): the
    family and end, both states, the plan, and the best fits when they are known."""

    family: str
    name: str
    freeze: State
    today: State
    plan_lines: object
    as_of: date
    options: object
    reestimate: Callable[[State, dict], tuple[AssumptionSet, dict]]
    best_fits: dict | None


@dataclass(frozen=True, eq=False)
class _Made:
    """What one rerun reports: what each estimate said it did, the counts per state, and the bridge (None
    when nothing was fitted or nothing moved, where the caller keeps or skips as the serial path does)."""

    witnesses: tuple[Witness, ...]
    rows: dict  # state label -> the counts this run sets
    fitted: bool
    moved: bool
    bridge: GapBridge | None


def _rerun(job: _Alternate) -> _Made:
    """One family at one end of its intervals, in both states: the body of the serial loop. Pure in its
    arguments (a fresh estimate and bridge from them; no random draws), so reruns do not depend on each other."""
    family, name, best_fits = job.family, job.name, job.best_fits
    states = (("freeze", job.freeze), ("today", job.today))
    known = best_fits is not None
    requested = {family: CHOICES[name]}
    end, made = END[name], []
    for label, state in states:
        if known and not _can_move(best_fits[label], family, end):
            made.append((label, state.evidence, best_fits[label], True))
        else:
            evidence, fits = job.reestimate(state, requested)
            made.append((label, evidence, fits, False))
    witnesses = tuple(
        _witness(label, requested, f, reused) for label, _, f, reused in made
    )
    rows = {}
    for label, _, fits, reused in made:
        rows[label] = {
            "fitted": len(_fitted(fits, family)),
            "open_high": sum(f.interval_open[1] for f in _fitted(fits, family)),
            f"moved_{name}": 0 if reused else _moved(fits, family),
            f"at_bound_{name}": 0 if reused else _at_bound(fits, family, end),
        }
    fitted = any(rows[label]["fitted"] for label, _ in states)
    moved = any(rows[label][f"moved_{name}"] for label, _ in states)
    bridge = None
    if fitted and moved:
        f, t = (
            replace(s, evidence=e)
            for (_, s), (_, e, _, _) in zip(states, made, strict=True)
        )
        bridge = gap_bridge(f, t, job.plan_lines, job.as_of, job.options)
    return _Made(witnesses, rows, fitted, moved, bridge)


BLAS_THREADS = (  # one thread per worker: the workers are the parallelism, not the linear algebra in each
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


@contextmanager
def _single_threaded_blas():
    """Workers are spawned with these set (they must be set before numpy loads in the child); restored after."""
    saved = {k: os.environ.get(k) for k in BLAS_THREADS}
    os.environ.update(dict.fromkeys(BLAS_THREADS, "1"))
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _run_ordered(
    fn, items: list, wanted: Callable[[int, list], bool], jobs: int
) -> list:
    """`fn` over `items`, results in `items` order whatever order they finish in. `wanted(i, results)` says,
    from the results before item i, whether the serial path would run it; an unwanted item's result (and
    any exception it raised) is dropped, as if it had not run. With one job this IS the serial loop: no
    pool, items run in order, an exception propagates at once. With more, at most `jobs` items are in
    flight in spawned worker processes; the first wanted item (in order) that failed raises its own
    exception; if a failure stopped submission, items never submitted run here when they are wanted."""
    results: list = []
    if jobs <= 1:
        for i, item in enumerate(items):
            results.append(fn(item) if wanted(i, results) else None)
        return results
    outcomes: dict[int, tuple[object, BaseException | None]] = {}
    with (
        _single_threaded_blas(),
        ProcessPoolExecutor(
            max_workers=min(jobs, len(items)), mp_context=get_context("spawn")
        ) as pool,
    ):
        pending, nxt = {}, 0
        while pending or (
            nxt < len(items) and not any(e for _, e in outcomes.values())
        ):
            while (
                nxt < len(items)
                and len(pending) < jobs
                and not any(e for _, e in outcomes.values())
            ):
                pending[pool.submit(fn, items[nxt])] = nxt
                nxt += 1
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                error = future.exception()
                outcomes[pending.pop(future)] = (
                    None if error else future.result(),
                    error,
                )
    for i, item in enumerate(items):
        if not wanted(i, results):
            results.append(None)
        elif i not in outcomes:
            results.append(fn(item))
        elif outcomes[i][1] is not None:
            raise outcomes[i][1]
        else:
            results.append(outcomes[i][0])
    return results


def bridge_sensitivity(
    freeze: State,
    today: State,
    plan_lines,
    as_of: date,
    options,
    reestimate: Callable[[State, dict], tuple[AssumptionSet, dict]],
    best: GapBridge | None = None,
    best_fits: dict | None = None,
    jobs: int = 1,
) -> BridgeSensitivity:
    """The bridge as `gap_bridge` gives it, and for each pooling family with a fitted strength, again with
    each state's evidence re-estimated with that family alone at the low and at the high end of its
    intervals (`reestimate(state, {family: choice})` returns the evidence and its fits by family). A family
    with no fitted strength gets no run; an end at which no strength moves reuses the best bridge. A
    `best` bridge already run on these states is taken as the best run; `best_fits` are the fits
    ({"freeze": ..., "today": ...}) of the estimates that built the two states, kept as the best run's witness.

    The reruns are independent of each other, so with `jobs` > 1 they run in that many worker processes
    (`reestimate` must then be picklable: a module-level function or an object, not a closure). The result is
    assembled here in the serial order and is the same for any `jobs`."""
    best = best or gap_bridge(freeze, today, plan_lines, as_of, options)
    states = (("freeze", freeze), ("today", today))
    feeding = [family for family in FAMILIES if family in FEEDING]
    items = [
        _Alternate(
            family,
            name,
            freeze,
            today,
            plan_lines,
            as_of,
            options,
            reestimate,
            best_fits,
        )
        for family in feeding
        for name in ALTERNATES
    ]  # the serial order: a family's low end, then its high end
    first = len(ALTERNATES)

    def wanted(i: int, done: list) -> bool:
        """A family's later end is not run once its first end found nothing fitted (the serial `break`)."""
        k = i % first
        return k == 0 or all(done[i - j].fitted for j in range(1, k + 1))

    runs = iter(_run_ordered(_rerun, items, wanted, jobs))
    families: dict[str, FamilyRuns] = {}
    for family in FAMILIES:
        if family not in FEEDING:
            families[family] = FamilyRuns(family, "", {}, not_run=NOT_RUN)
            continue
        counts: dict = {label: {} for label, _ in states}
        bridges, witnesses, unchanged = {}, {}, []
        if best_fits is not None:  # the best estimates already say what is fitted
            for label, _ in states:
                fitted = _fitted(best_fits[label], family)
                counts[label]["fitted"] = len(fitted)
                counts[label]["open_high"] = sum(f.interval_open[1] for f in fitted)
        mine = [next(runs) for _ in ALTERNATES]
        for name, got in zip(ALTERNATES, mine, strict=True):
            if got is None:  # not run: an earlier end found nothing fitted
                break
            witnesses[name] = got.witnesses
            for label, _ in states:
                counts[label].update(got.rows[label])
            if not got.fitted:
                break
            if not got.moved:
                unchanged.append(name)
                bridges[name] = best
                continue
            bridges[name] = got.bridge
        if not any(counts[label].get("fitted") for label, _ in states):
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
