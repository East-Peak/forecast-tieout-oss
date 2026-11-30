"""The forward evaluation: the expected pipeline by lane and month, from the month after T through
the fiscal year end plus four quarters.

`forecast` is deterministic. Open deals follow the incidence curve of the cell they sit in; future
demand follows its drivers (MQLs times offers per MQL, sourcing rate times ramp-weighted people, or
a run rate) through the team's carrying capacity by the contract's queue rules; admitted deals
follow the creation-cohort incidence. The two sources of bookings are kept apart (`*_open` and
`*_new`), unresolved mass beyond what the evidence supports is its own line, and measured actuals
for closed months pass through unchanged as integer cents.

Conventions. Periods are whole months after T, preceded by a stub for the rest of T's month when T
is not a month end. Capacity and heads are counted at the period's last day. A lane whose future
production cannot be forecast is listed in `Forecast.unavailable` with the reason; its arrival,
admission, queue and new-production arrays are NaN, and its wins, losses and bookings are the open
pipeline's alone. Nothing is replaced by zero.
"""

from dataclasses import dataclass, field
from datetime import date

import numpy as np

from .engine import Fill, OpenDealExpectation, Run, run, stretch_factor
from .incidence import IncidenceOptions
from .inputs import Prepared, prepare
from .manifest import MODEL_VERSION, RunManifest, fingerprint, options_fingerprint
from .projection import make_periods
from .roster import RampCurve
from .workload import DEFAULT_CARRY_RAMP

__all__ = [
    "Fill",
    "FiscalYear",
    "Flag",
    "Forecast",
    "ForecastOptions",
    "OpenDealExpectation",
    "check_flow",
    "default_horizon_months",
    "fiscal_year_bookings",
    "forecast",
    "stretch_factor",
]


@dataclass(frozen=True)
class Flag:
    code: str
    scope: str  # a lane, a team or "*"
    message: str


@dataclass(frozen=True)
class ForecastOptions:
    """Everything a run reads besides the data and the assumptions (all of it is in the manifest).

    `mql_schedule` and `arrivals` map a lane to monthly levels, one per forecast month (a stub
    month takes its share): MQLs for an MQL-driven lane, demand episodes for `arrivals`, which
    replaces whatever drives the lane. `demand_scale` multiplies a lane's demand (and its MQLs) by a
    factor after the drivers have produced it: the one free variable of the required-demand solve."""

    incidence: IncidenceOptions = field(default_factory=IncidenceOptions)
    queue_max_wait: int = (
        1  # periods demand waits after its arrival period (fixture B's rule)
    )
    carry_ramp: RampCurve = DEFAULT_CARRY_RAMP
    fiscal_year_start_month: int = 2
    mql_schedule: dict | None = None
    arrivals: dict | None = None
    demand_scale: dict | None = (
        None  # lane -> factor (one number, or one per period) on the lane's demand and MQLs
    )
    recent_months: int = 12
    level_lag_months: int = (
        1  # newest months left out of the default MQL level (dates arrive late)
    )
    capacity_reasons: tuple[str, ...] = ("capacity",)
    gross_attrition: bool = False  # labeled stress run: departures are never replaced
    ceiling_at_floor: bool = False  # labeled sensitivity: an unidentified ceiling is set at the observed floor
    step_days: int = (
        7  # admission sub-step in days inside each month; 0: one round a month
    )
    expiry_wait_days: float | None = (
        None  # days queued demand waits before it expires; None: the evidence (admission.py)
    )
    known_at: str | None = None
    seed: int | None = None


@dataclass(frozen=True, eq=False)
class Forecast:
    lanes: tuple[str, ...]
    teams: tuple[str, ...]
    months: tuple[str, ...]  # forecast periods (the first may be a stub)
    exit_reasons: tuple[str, ...]
    arrivals: np.ndarray  # (lane, period); NaN where the lane's future is unavailable
    admissions: np.ndarray
    queue_start: np.ndarray
    queue_end: np.ndarray
    exits: np.ndarray  # (lane, period, reason)
    open_start: np.ndarray
    open_end: np.ndarray
    wins: np.ndarray  # open pipeline plus new production
    losses: np.ndarray
    bookings: np.ndarray  # dollars, modeled
    wins_open: np.ndarray
    bookings_open: np.ndarray
    wins_new: np.ndarray
    bookings_new: np.ndarray
    unidentified: (
        np.ndarray
    )  # deals unresolved at the limit of the evidence, never a loss
    unidentified_dollars: np.ndarray  # their amounts: at stake, not expected
    capacity: np.ndarray  # (team, period)
    ramped_heads: np.ndarray
    heads: np.ndarray
    utilization: np.ndarray  # open stock over capacity
    unavailable: dict[str, str]
    actual_months: tuple[str, ...]
    actual_bookings_cents: np.ndarray  # (lane, month) as measured
    flags: tuple[Flag, ...]
    manifest: RunManifest
    period_days: tuple[int, ...] = ()
    open_book_deals: int = 0
    lane_team: tuple[str, ...] = ()
    fills: tuple[Fill, ...] = ()  # every input a fallback stood in for
    filled_new: np.ndarray | None = (
        None  # (lane, period) new production resting on a fallback
    )
    filled_open: np.ndarray | None = None  # (lane,) open pipeline resting on a fallback
    ceiling_floor: dict = field(
        default_factory=dict
    )  # team -> floor of an unidentified ceiling
    complete: bool = True  # every lane has a future; False names `unavailable` lanes missing from totals
    mqls: np.ndarray | None = (
        None  # (lane, period): MQLs driving an MQL lane, NaN elsewhere
    )
    open_deal_expectation: OpenDealExpectation | None = (
        None  # the expectation run's chance and dollars by open deal and period
    )
    bookings_reopen_of_open: np.ndarray | None = (
        None  # (lane, period): the part of bookings_open from open deals lost in the run that reopen and win
    )
    bookings_reopen_of_lost: np.ndarray | None = (
        None  # (lane, period): the part of bookings_new from deals lost before T that reopen and win
    )

    @property
    def bookings_reopen(self) -> np.ndarray | None:
        """The part of `bookings_open` from reopening (open deals lost in the run that win after it)."""
        return self.bookings_reopen_of_open

    @property
    def supported_bookings(self) -> np.ndarray:
        """Bookings of the lanes and months resting on evidence alone (no fallback anywhere)."""
        new = np.where(self.filled_new, 0.0, np.nan_to_num(self.bookings_new))
        return np.where(self.filled_open[:, None], 0.0, self.bookings_open) + new


def default_horizon_months(as_of, fiscal_year_start_month: int = 2) -> int:
    """Whole months after T's month: through the end of the fiscal year the next month falls in, plus four quarters."""
    d = date.fromisoformat(str(as_of))
    first = d.year * 12 + d.month  # index of the month after T's month
    y, m = divmod(first, 12)
    m += 1
    fy = y if m >= fiscal_year_start_month else y - 1
    end = fy * 12 + fiscal_year_start_month - 1 + 11
    return end - first + 1 + 12


def _known_at(assumptions, as_of: date, options: ForecastOptions) -> str:
    if options.known_at:
        return options.known_at
    for a in assumptions.resolve().assumptions.values():
        return a.provenance.known_at
    return f"{as_of}T23:59:59Z"


def assemble(prep: Prepared, r: Run, manifest: RunManifest, snapshot) -> Forecast:
    wins = r.wins_open + np.nan_to_num(r.wins_new)
    bookings = r.bookings_open + np.nan_to_num(r.bookings_new)
    flags = [Flag(*f) for f in r.flags]
    flags += [
        Flag("future_unavailable", lane, why) for lane, why in r.unavailable.items()
    ]
    team_open = np.zeros((len(snapshot.teams), len(prep.periods)))
    for i, team in enumerate(snapshot.lane_team):
        team_open[snapshot.teams.index(team)] += r.open_end[i]
    with np.errstate(invalid="ignore", divide="ignore"):
        util = np.where(
            np.isfinite(r.capacity) & (r.capacity > 0), team_open / r.capacity, np.nan
        )
    start = np.array([snapshot.open_end.values[:, -1]]).T.astype(float)
    have = ~snapshot.open_end.missing[:, -1]
    book = np.array([r.open_start[i, 0] for i in range(len(snapshot.lanes))])
    for i, lane in enumerate(snapshot.lanes):
        if (
            have[i]
            and abs(start[i, 0] - book[i]) > 0.5
            and snapshot.open_end.bound != "lower_bound"
        ):
            flags.append(
                Flag(
                    "open_stock_differs",
                    lane,
                    f"the snapshot's open stock at T is {start[i, 0]:.0f}; the deals open at (T, K) number {book[i]:.0f}: the forecast starts from the deals",
                )
            )
    return Forecast(
        snapshot.lanes, snapshot.teams, tuple(p.label for p in prep.periods), snapshot.exit_reasons,
        r.arrivals, r.admissions, r.queue_start, r.queue_end, r.exits, r.open_start, r.open_end,
        wins, r.losses, bookings, r.wins_open, r.bookings_open, r.wins_new, r.bookings_new,
        r.unidentified, r.unidentified_dollars, r.capacity, r.ramped, r.heads, util,
        dict(r.unavailable), snapshot.months, snapshot.bookings_cents.values.copy(), tuple(flags),
        manifest, tuple(p.days for p in prep.periods), len(prep.book), snapshot.lane_team,
        tuple(r.fills), r.filled_new, r.filled_open, dict(r.floors), not r.unavailable, r.mqls,
        r.open_deals, r.bookings_reopen_of_open, r.bookings_reopen_of_lost,
    )  # fmt: skip


def forecast(
    snapshot,
    deals,
    roster,
    assumptions,
    as_of,
    horizon_months,
    options: ForecastOptions | None = None,
) -> Forecast:
    options = options or ForecastOptions()
    T = date.fromisoformat(str(as_of))
    known = _known_at(assumptions, T, options)
    periods = make_periods(T, horizon_months)
    prep = prepare(snapshot, deals, roster, T, known, periods, options)
    manifest = RunManifest(
        "forecast", str(T), known, MODEL_VERSION, fingerprint(assumptions), repr(options),
        options_fingerprint(options), options.seed, horizon_months,
    )  # fmt: skip
    return assemble(prep, run(prep, assumptions), manifest, snapshot)


@dataclass(frozen=True)
class FiscalYear:
    total: float  # dollars: actual closed months plus the forecast
    actual: float
    forecast: float
    open_pipeline: float
    new_production: float
    unavailable_lanes: tuple[
        str, ...
    ]  # no fallback existed: their new production is not in the total
    supported: float = 0.0  # the evidence-supported subtotal: actuals plus lanes and months with no fallback


def fiscal_year_bookings(
    fc: Forecast, fiscal_year: int, start_month: int = 2
) -> FiscalYear:
    """Bookings of the fiscal year named by its start year: measured months as cents, then forecast months."""
    first = fiscal_year * 12 + start_month - 1
    labels = [f"{(first + k) // 12:04d}-{(first + k) % 12 + 1:02d}" for k in range(12)]
    cols = [i for i, m in enumerate(fc.actual_months) if m in labels]
    actual = int(fc.actual_bookings_cents[:, cols].sum()) / 100.0 if cols else 0.0
    idx = [i for i, m in enumerate(fc.months) if m in labels]
    open_p = float(fc.bookings_open[:, idx].sum())
    new_p = float(np.nansum(fc.bookings_new[:, idx]))
    return FiscalYear(
        actual + open_p + new_p,
        actual,
        open_p + new_p,
        open_p,
        new_p,
        tuple(fc.unavailable),
        actual + float(fc.supported_bookings[:, idx].sum()),
    )


def check_flow(fc: Forecast) -> dict:
    """The forecast's own identities to floating tolerance, on the lanes that have a future:
    the largest violation of each, and how many cells were checked."""
    ok = [i for i, lane in enumerate(fc.lanes) if lane not in fc.unavailable]
    out = {"open": 0.0, "queue": 0.0, "capacity": 0.0, "continuity": 0.0, "cells": 0}
    if not ok:
        return out
    a = lambda x: x[ok]
    gap = (
        a(fc.open_start) + a(fc.admissions) - a(fc.wins) - a(fc.losses) - a(fc.open_end)
    )
    out["open"] = float(np.abs(gap).max())
    qgap = (
        a(fc.queue_start)
        + a(fc.arrivals)
        - a(fc.admissions)
        - a(fc.exits).sum(axis=2)
        - a(fc.queue_end)
    )
    out["queue"] = float(np.abs(qgap).max())
    cont = [
        np.abs(a(fc.open_end)[:, :-1] - a(fc.open_start)[:, 1:]),
        np.abs(a(fc.queue_end)[:, :-1] - a(fc.queue_start)[:, 1:]),
    ]
    out["continuity"] = float(max(c.max() if c.size else 0.0 for c in cont))
    worst = 0.0
    for t, team in enumerate(fc.teams):
        members = [i for i in ok if fc.lane_team[i] == team]
        if not members or not np.isfinite(fc.capacity[t]).all():
            continue
        adm = fc.admissions[members].sum(axis=0)
        room = np.maximum(
            0.0,
            fc.capacity[t]
            - fc.open_start[members].sum(axis=0)
            + fc.wins[members].sum(axis=0)
            + fc.losses[members].sum(axis=0),
        )
        worst = max(worst, float((adm - room).max()))
    out["capacity"] = worst
    out["cells"] = int(gap.size + qgap.size)
    return out
