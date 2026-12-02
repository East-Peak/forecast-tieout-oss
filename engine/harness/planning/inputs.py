"""What the forecast reads from the snapshot, the roster and the deals that no assumption carries.

Everything here is history at (T, K): the open deals, the queue as it stands, the share of arrivals
that left for fit, the load the baseline was fitted at, and the trailing seasonal level of MQLs.
`prepare` computes it once so that a simulation's replicates do not repeat it.
"""

from dataclasses import dataclass, field

import numpy as np

from engine.harness.contract.snapshot import DealObservations, Snapshot

from .admission import age_days, expiry_wait, step_days_of, wait_steps_of
from .pipeline import OpenBook, open_book
from .priors import INCIDENCE_INTERVAL_DAYS, REOPEN_INTERVALS
from .projection import Period
from .reopen import LostBook, lost_book
from .roster import assignments_at, month_bounds
from .workload import CeilingOptions, ramped_heads_by_month

Flag = tuple[str, str, str]  # (code, scope, message)


@dataclass
class Prepared:
    snapshot: Snapshot
    deals: DealObservations
    as_of: object  # date
    known_at: str
    periods: tuple[Period, ...]
    options: object
    book: OpenBook
    people: tuple
    lane_team: np.ndarray  # team index of each lane
    queue0: np.ndarray  # (wait, lane): outstanding demand by age
    hist_load: dict[
        str, np.ndarray
    ]  # team -> month-end load (open deals per ramped head) in the window
    screen: dict[
        int, tuple[np.ndarray, str | None]
    ]  # lane -> (share by exit reason, why unknown)
    mql_level: dict[
        int, tuple[np.ndarray | None, str]
    ]  # lane -> (monthly MQLs by period, how or why not)
    created_level: dict[int, float | None] = field(
        default_factory=dict
    )  # lane -> opportunities created a month over the window, None without history
    capacity_reasons: list[int] = field(default_factory=list)
    other_reasons: list[int] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    step_days: int = 0  # admission sub-step in days; 0: one round a month
    wait_steps: int = (
        1  # queue rows: steps (or periods, when monthly) demand waits after arriving
    )
    lost: LostBook | None = (
        None  # deals lost shortly before T that had not reopened by T
    )


def _ended(snapshot: Snapshot, as_of) -> list[int]:
    return [i for i, m in enumerate(snapshot.months) if month_bounds(m)[1] <= as_of]


def _screen(snapshot, ended, window, other):
    """Share of arrivals that left by each non-capacity exit reason, over the trailing window."""
    idx = ended[-window:]
    out = {}
    for i in range(len(snapshot.lanes)):
        if not idx:
            out[i] = (None, "no closed month in the window")
            continue
        exits = snapshot.exits.missing[i][np.ix_(idx, other)].any() if other else False
        if snapshot.arrivals.missing[i, idx].any() or exits:
            out[i] = (None, "arrivals or exits are masked in the window")
            continue
        arrivals = float(snapshot.arrivals.values[i, idx].sum())
        shares = np.zeros(len(snapshot.exit_reasons))
        if arrivals > 0:
            for r in other:
                shares[r] = (
                    float(snapshot.exits.values[i][np.ix_(idx, [r])].sum()) / arrivals
                )
        out[i] = (shares, None)
    return out


THIN_ADMISSIONS = 20.0  # fewer admissions than this in the window: pool beyond the lane


# Roles whose lanes run one process in every team, so an admission share measured in one team
# carries to another: outbound BDR offers are admitted at about 70% in every segment. Marketing
# lanes (about 31% in Enterprise, 19% in SMB) and run-rate lanes (a different channel each) differ
# by team, so they never pool across teams: pooling them put a run-rate lane in Mid-Market at 0.66x
# of its true offers where its own team's ratio gave 0.85x.
POOLED_ROLES = {"bdr": "BDR"}


def _offer_ratio(snapshot, ended, window, roles=None):
    """Offers per admission over the trailing window: arrivals (the offers) over admissions, so a
    rate measured on created opportunities can be raised to offers. A thin lane pools first with
    the lanes of its own role in other teams (`roles`: lane index -> role), whose admission share
    is the one that applies to it, and only then with its team. Masked or empty evidence gives None."""
    idx = ended[-window:]
    out = {}
    if not idx:
        return {
            i: (None, "no closed month in the window")
            for i in range(len(snapshot.lanes))
        }
    arr, adm = snapshot.arrivals, snapshot.admissions
    team_of = snapshot.lane_team
    clear = [
        not (arr.missing[j, idx].any() or adm.missing[j, idx].any())
        for j in range(len(snapshot.lanes))
    ]
    for i in range(len(snapshot.lanes)):
        team = [j for j, t in enumerate(team_of) if t == team_of[i]]
        peers = []
        if roles is not None and roles.get(i) in POOLED_ROLES:
            peers = [
                j
                for j in range(len(snapshot.lanes))
                if team_of[j] != team_of[i] and roles.get(j) == roles[i] and clear[j]
            ]
        label = POOLED_ROLES.get(roles.get(i)) if roles else None
        groups = [([i], "the lane's")]
        if peers:
            groups.append(
                (
                    [i, *peers],
                    f"other teams' {label} lanes together with the lane:",
                )
            )
        groups.append((team, "its team's"))
        for k, (group, how) in enumerate(groups):
            if not all(clear[j] for j in group):
                continue
            a, d = (
                float(arr.values[group][:, idx].sum()),
                float(adm.values[group][:, idx].sum()),
            )
            if d >= THIN_ADMISSIONS or (k == len(groups) - 1 and d > 0):
                out[i] = (
                    max(a / d, 1.0),
                    f"{how} arrivals over admissions, trailing {len(idx)} months",
                )
                break
        else:
            out[i] = (None, "arrivals or admissions are masked or empty in the window")
    return out


def _created_level(snapshot, ended, window):
    """Opportunities created a month over the trailing window, for a lane that has created any.
    The level of last resort for a per-person rate the evidence could not estimate: it is the lane's
    own history, but it does not move with headcount. A masked window or none created gives None."""
    idx = ended[-window:]
    out = {}
    for i in range(len(snapshot.lanes)):
        opp = snapshot.opportunities_created
        total = float(opp.values[i, idx].sum()) if idx else 0.0
        masked = not idx or opp.missing[i, idx].any()
        out[i] = None if masked or total <= 0 else total / len(idx)
    return out


def _seasonal_levels(snapshot, ended, options, periods):
    """Monthly MQLs by period per lane: the trailing level times a seasonal factor when two full
    years show one. The level is the mean of the last `recent_months` months that are mature
    (the newest `level_lag_months` are left out: MQL dates arrive late). This is the fallback for a
    lane whose assumption set carries no `demand_trend` (see `demand`)."""
    mature = ended[: max(0, len(ended) - options.level_lag_months)]
    window = mature[-options.recent_months :]
    out = {}
    total = snapshot.mqls.values.sum(axis=0).astype(float)
    factor = np.ones(12)
    note = "trailing level, no seasonal factor (fewer than two full years)"
    if len(mature) >= 24:
        blocks = [
            mature[len(mature) - 12 * (k + 1) : len(mature) - 12 * k]
            for k in range(len(mature) // 12)
        ]
        sums = np.zeros(12)
        for b in blocks:
            mean = total[b].mean()
            if mean <= 0:
                continue
            for i in b:
                sums[int(snapshot.months[i][5:7]) - 1] += total[i] / mean
        factor = sums / len(blocks)
        factor = factor / factor.mean() if factor.mean() > 0 else np.ones(12)
        note = "trailing level times a seasonal factor from the full years of history; no growth trend"
    for i in range(len(snapshot.lanes)):
        if not window or snapshot.mqls.missing[i, window].any():
            out[i] = (None, "mqls are masked in the window")
            continue
        level = float(snapshot.mqls.values[i, window].mean())
        # the factor is relative to the level of the window's own seasonal mix
        base = np.mean([factor[int(snapshot.months[j][5:7]) - 1] for j in window])
        monthly = np.array(
            [level * factor[int(p.label[5:7]) - 1] / base for p in periods]
        )
        out[i] = (monthly, note)
    return out


def _queue0(snapshot, wait, flags, as_of=None, step_days=0):
    """Outstanding demand by age: whole months, or in sub-steps from the episodes' offer dates."""
    queue = np.zeros((max(wait, 0), len(snapshot.lanes)))
    clipped = 0
    for ep in snapshot.outstanding_episodes:
        age = ep.age_months if not step_days else age_days(ep, as_of) // step_days
        row = min(age, wait - 1) if wait > 0 else 0
        clipped += age > row
        if wait > 0:
            queue[row, snapshot.lanes.index(ep.lane)] += 1
    if clipped:
        flags.append(
            (
                "queue_older_than_wait",
                "*",
                f"{clipped} outstanding demand episodes are older than the configured wait; treated as on their last retry",
            )
        )
    return queue


def prepare(snapshot, deals, roster, as_of, known_at, periods, options) -> Prepared:
    from .clock import check_clocks

    T, _ = check_clocks(as_of, known_at)
    flags: list[Flag] = []
    ended = _ended(snapshot, as_of)
    people = assignments_at(
        roster if roster is not None else snapshot.roster, as_of, known_at
    )
    capacity = [
        i
        for i, r in enumerate(snapshot.exit_reasons)
        if any(s in r for s in options.capacity_reasons)
    ]
    other = [i for i in range(len(snapshot.exit_reasons)) if i not in capacity]
    teams = {t: i for i, t in enumerate(snapshot.teams)}
    hist: dict[str, np.ndarray] = {}
    stock = snapshot.by_team(snapshot.open_end)
    ceiling_opt = CeilingOptions(carry_ramp=options.carry_ramp)
    for t, team in enumerate(snapshot.teams):
        ramped, _, _ = ramped_heads_by_month(snapshot, t, team, people, ceiling_opt)
        if ramped is None or stock.missing[t].any():
            continue
        ok = np.zeros(len(snapshot.months), dtype=bool)
        ok[ended[-options.incidence.recency_months :]] = True
        ok &= ramped >= 1.0
        hist[team] = stock.values[t][ok] / ramped[ok]
    step_days = step_days_of(options)
    wait = options.queue_max_wait
    if step_days:
        wait_days, how = expiry_wait(snapshot.outstanding_episodes, as_of, options)
        wait = wait_steps_of(wait_days, step_days)
        flags.append(
            (
                "admission_steps",
                "*",
                f"admission runs in {step_days}-day steps; demand expires after {wait_days:.0f} days ({how})",
            )
        )
    book = open_book(deals, as_of, known_at, snapshot.lanes, options.incidence)
    if book.dropped_lane:
        flags.append(
            (
                "open_deals_without_lane",
                "*",
                f"{book.dropped_lane} open deals have no lane the snapshot knows and are not forecast",
            )
        )
    return Prepared(
        snapshot, deals, T.astype(object), known_at, periods, options, book, people,
        np.array([teams[x] for x in snapshot.lane_team]),
        _queue0(snapshot, wait, flags, as_of, step_days), hist,
        _screen(snapshot, ended, options.recent_months, other),
        _seasonal_levels(snapshot, ended, options, periods),
        _created_level(snapshot, ended, options.recent_months), capacity, other, flags,
        step_days, wait,
        lost_book(deals, T, known_at, snapshot.lanes, REOPEN_INTERVALS * INCIDENCE_INTERVAL_DAYS),
    )  # fmt: skip
