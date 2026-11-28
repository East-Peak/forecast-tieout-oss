"""The range: one simulated future per replicate assumption set.

Each replicate set (from `estimate_draws`, a clustered bootstrap that refits everything) carries
parameter uncertainty; on top of it each run adds outcome chance in whole counts: Poisson
arrivals, binomial screening, a categorical win, loss or still-open for every open deal and every
admitted cohort, sampled deal sizes (ordinary gamma plus the large-deal component), sampled
departures and start dates. The runs use the same engine as `forecast`, so capacity and the
contract's queue rules bind in exactly the same way, with the counts rounded to deals.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from .engine import run
from .forecast import (
    Flag,
    Forecast,
    ForecastOptions,
    _known_at,
    assemble,
    fiscal_year_bookings,
)
from .inputs import prepare
from .manifest import MODEL_VERSION, RunManifest, fingerprint, options_fingerprint
from .projection import make_periods

QUANTILES = (0.1, 0.5, 0.9)


@dataclass(frozen=True, eq=False)
class ForecastDistribution:
    fiscal_year: int
    fy_bookings: (
        np.ndarray
    )  # per replicate: measured closed months plus the simulated rest, dollars
    fy_open: np.ndarray  # the part of the forecast months from the open pipeline
    fy_new: np.ndarray  # ... from future production
    quantiles: dict[float, float]
    mean: float
    lanes: tuple[str, ...]
    months: tuple[str, ...]
    bookings: np.ndarray  # (replicate, lane, period) simulated dollars
    unavailable: dict[str, str]
    flags: tuple[Flag, ...]
    manifest: RunManifest
    runs: tuple[Forecast, ...] = field(default=())
    fy_supported: np.ndarray = field(
        default_factory=lambda: np.zeros(0)
    )  # per replicate, no fallback
    fills: tuple = ()  # every input a fallback stood in for, in any replicate
    complete: bool = True  # False when some lane had no future in any replicate

    def monthly_quantiles(self, q: float, lane: int | None = None) -> np.ndarray:
        arr = self.bookings if lane is None else self.bookings[:, lane : lane + 1]
        return np.quantile(np.nansum(arr, axis=1), q, axis=0)


def _seed_of(rng: np.random.Generator, options: ForecastOptions) -> int | None:
    if options.seed is not None:
        return options.seed
    entropy = getattr(getattr(rng.bit_generator, "seed_seq", None), "entropy", None)
    return int(entropy) if isinstance(entropy, int) else None


def simulate(
    snapshot,
    deals,
    roster,
    draws,
    as_of,
    horizon_months,
    rng,
    options: ForecastOptions | None = None,
    fiscal_year: int | None = None,
    keep_runs: bool = False,
) -> ForecastDistribution:
    options = options or ForecastOptions()
    draws = list(draws)
    if not draws:
        raise ValueError("simulate needs at least one replicate assumption set")
    T = date.fromisoformat(str(as_of))
    known = _known_at(draws[0], T, options)
    periods = make_periods(T, horizon_months)
    if fiscal_year is None:
        first = T.year * 12 + T.month  # the month after T's month
        y, m = divmod(first, 12)
        fiscal_year = y if m + 1 >= options.fiscal_year_start_month else y - 1
    manifest = RunManifest(
        "simulation", str(T), known, MODEL_VERSION,
        hashlib.sha256("".join(fingerprint(d) for d in draws).encode()).hexdigest()[:16],
        repr(options), options_fingerprint(options), _seed_of(rng, options),
        horizon_months, len(draws),
    )  # fmt: skip
    prep = prepare(snapshot, deals, roster, T, known, periods, options)
    totals, opened, new, books, kept = [], [], [], [], []
    last, supported, flag_seen, fills_seen = None, [], {}, {}
    unavailable_all: dict[str, str] = {}
    for assumptions in draws:
        fc = assemble(prep, run(prep, assumptions, rng), manifest, snapshot)
        fy = fiscal_year_bookings(fc, fiscal_year, options.fiscal_year_start_month)
        totals.append(fy.total)
        opened.append(fy.open_pipeline)
        new.append(fy.new_production)
        books.append(fc.bookings)
        supported.append(fy.supported)
        for f in fc.flags:
            key = (f.code, f.scope)
            n, first = flag_seen.get(key, (0, f))
            flag_seen[key] = (n + 1, first)
        for x in fc.fills:
            fills_seen.setdefault((x.kind, x.lane, x.source), x)
        unavailable_all.update(fc.unavailable)
        if keep_runs:
            kept.append(fc)
        last = fc
    fy_bookings = np.array(totals)
    return ForecastDistribution(
        fiscal_year, fy_bookings, np.array(opened), np.array(new),
        {q: float(np.quantile(fy_bookings, q)) for q in QUANTILES}, float(fy_bookings.mean()),
        snapshot.lanes, last.months, np.stack(books), unavailable_all,
        tuple(
            Flag(f.code, f.scope, f.message + (f" [in {n} of {len(draws)} replicates]" if n < len(draws) else ""))
            for n, f in flag_seen.values()
        ),
        manifest, tuple(kept), np.array(supported), tuple(fills_seen.values()), not unavailable_all,
    )  # fmt: skip
