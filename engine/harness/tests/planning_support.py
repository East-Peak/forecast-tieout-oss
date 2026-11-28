"""Small simulated populations for the planning tests, built from known latent times.

Not a test module. Every deal has a latent win time and a latent loss time (days);
the earlier one is its outcome. A world has an end date: nothing after it has
been recorded. Transitions and closings are recorded `rec_lag` / `close_lag`
days after they take effect.
"""

import json
import tempfile
from functools import cache
from pathlib import Path

import numpy as np

from engine.harness.contract.snapshot import (
    DELETED,
    LOST,
    OPEN,
    WON,
    DealObservations,
    Measure,
    RosterObservation,
    RosterObservations,
    Snapshot,
)
from engine.harness.synth.cli import generate
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.truth import load_truth

STAGES = ("Early", "Late", "Closed Won", "Closed Lost")
D = np.timedelta64(1, "D")


def make_deals(
    *,
    created,
    lane,
    win_t,
    loss_t,
    world_end,
    late_t=None,
    delete_t=None,
    lanes=("A", "B"),
    rec_lag=0,
    close_lag=0,
    amount_cents=None,
):
    """DealObservations as the world stood on `world_end`."""
    created = np.asarray(created, dtype="datetime64[D]")
    n = len(created)
    end_day = np.datetime64(world_end, "D")
    dur = np.maximum(1, np.ceil(np.minimum(win_t, loss_t))).astype(np.int64)
    won = np.asarray(win_t) < np.asarray(loss_t)
    gone = np.zeros(n, dtype=bool)
    if delete_t is not None:
        gone = np.ceil(np.asarray(delete_t)) < dur
        dur = np.where(gone, np.maximum(1, np.ceil(delete_t)).astype(np.int64), dur)
    ends = created + dur * D
    closed = (ends <= end_day) & ((ends + close_lag * D) <= end_day)
    tr_deal, tr_stage, tr_eff, tr_rec = [], [], [], []
    for i in range(n):
        rows = [(0, created[i])]
        if late_t is not None:
            when = created[i] + int(np.ceil(late_t[i])) * D
            if when < ends[i]:
                rows.append((1, when))
        if closed[i] and not gone[i]:
            rows.append((2 if won[i] else 3, ends[i]))
        for stage, when in rows:
            lag = close_lag if stage >= 2 else (rec_lag if stage else 0)
            if when + lag * D > end_day:
                continue
            tr_deal.append(i)
            tr_stage.append(stage)
            tr_eff.append(when)
            tr_rec.append(when + lag * D)
    outcome = np.where(
        ~closed, OPEN, np.where(gone, DELETED, np.where(won, WON, LOST))
    ).astype(np.int8)
    nat_d = np.datetime64("NaT", "D")
    nat_s = np.datetime64("NaT", "s")
    return DealObservations(
        lanes=tuple(lanes),
        stages=STAGES,
        deal_ids=np.array([f"d{i}" for i in range(n)]),
        created=created,
        observed_from=created,
        observed_to=np.full(n, end_day),
        stage_history_complete=np.ones(n, dtype=bool),
        lane_deal=np.arange(n),
        lane_index=np.asarray(lane, dtype=np.int64),
        lane_valid_from=created,
        lane_recorded_at=created.astype("datetime64[s]"),
        transition_deal=np.array(tr_deal, dtype=np.int64),
        transition_stage=np.array(tr_stage, dtype=np.int64),
        transition_effective=np.array(tr_eff, dtype="datetime64[D]").astype(
            "datetime64[s]"
        ),
        transition_recorded=np.array(tr_rec, dtype="datetime64[D]").astype(
            "datetime64[s]"
        ),
        amount_deal=np.arange(n),
        amount_cents=(
            np.full(n, 1_000_000, dtype=np.int64)
            if amount_cents is None
            else np.asarray(amount_cents, dtype=np.int64)
        ),
        amount_effective=created.astype("datetime64[s]"),
        amount_recorded=created.astype("datetime64[s]"),
        spell_deal=np.arange(n),
        spell_seq=np.ones(n, dtype=np.int64),
        spell_start=created,
        spell_end=np.where(closed, ends, nat_d),
        spell_outcome=outcome,
        spell_close_date=np.where(closed & ~gone, ends, nat_d),
        spell_end_recorded_at=np.where(
            closed, (ends + close_lag * D).astype("datetime64[s]"), nat_s
        ),
    )


def gamma_exp_latents(rng, n, win_mean=90.0, win_shape=3.0, loss_mean=40.0):
    """Slow wins (gamma), quick losses (exponential): censoring bias is visible."""
    win = rng.gamma(win_shape, win_mean / win_shape, n)
    loss = rng.exponential(loss_mean, n)
    return win, loss


# ---- snapshots ------------------------------------------------------------------------


def person_rows(
    pid, role, team, start, end=None, planned=None, segment="SMB", learned=None
):
    """The roster observations of one person: the start, and the departure once it has happened.

    `learned` is when the departure was recorded, if later than it took effect."""
    at = f"{start}T00:00:00Z"
    rows = [RosterObservation(pid, role, team, segment, start, None, planned, at, at)]
    if end:
        done = f"{end}T00:00:00Z"
        known = f"{learned}T00:00:00Z" if learned else done
        rows.append(
            RosterObservation(
                pid, role, team, segment, start, end, planned, done, known
            )
        )
    return rows


def make_snapshot(
    months, rows, persons=(), sourced=None, lanes=("lane",), teams=("AE-X",), lane_team=None,
    pending=(), **measures,
):  # fmt: skip
    """A Snapshot with every measure zero unless overridden (a Measure per name)."""
    n_l, n_t, n_m, n_p = len(lanes), len(teams), len(months), len(persons)
    zeros = {
        name: Measure(axes, np.zeros(shape, dtype=np.float64 if name in FLOATS else np.int64))
        for name, axes, shape in (
            *((m, ("lane", "month"), (n_l, n_m)) for m in LANE_MEASURES),
            ("exits", ("lane", "month", "reason"), (n_l, n_m, 1)),
            ("sourced_by_person", ("person", "month"), (n_p, n_m)),
            *((m, ("team", "month"), (n_t, n_m)) for m in TEAM_MEASURES),
        )
    }  # fmt: skip
    if sourced is not None:
        zeros["sourced_by_person"] = Measure(
            ("person", "month"), np.asarray(sourced, dtype=np.int64)
        )
    zeros.update(measures)
    return Snapshot(
        lanes=tuple(lanes), teams=tuple(teams), months=tuple(months), exit_reasons=("expired_no_capacity",),
        lane_team=tuple(lane_team or (teams[0],) * n_l), persons=tuple(persons),
        roster=RosterObservations(tuple(rows)), outstanding_episodes=(),
        pending_requisitions=tuple(pending), **zeros,
    )  # fmt: skip


FLOATS = ("bdr_exposure", "ramp_exposure")
LANE_MEASURES = [
    "leads",
    "mqls",
    "arrivals",
    "queue_start",
    "admissions",
    "reopened",
    "queue_end",
    "opportunities_created",
    "open_start",
    "wins",
    "losses",
    "deleted",
    "open_end",
    "bookings_cents",
    "spend_cents",
    "bdr_exposure",
]
TEAM_MEASURES = ["heads", "ramped_heads", "ramp_exposure", "carrying_capacity"]


@cache
def observable(variant, seed=1):
    """(observable Snapshot, manifest) of the generated company, built once per process."""
    out = Path(tempfile.mkdtemp(prefix="planning_obs_"))
    generate(CompanyParams.for_variant(variant), seed, out)
    manifest = json.loads((out / "truth" / "manifest.json").read_text())
    return load_truth(out / "truth" / "observable_snapshot.json"), manifest
