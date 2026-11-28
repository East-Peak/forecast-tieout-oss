"""`build_deal_observations`: per-deal history for the competing-risk fit, from the evidence alone.

One row per new-business deal known by K and created by T. Stage transitions and amounts carry both
clocks (effective and recorded), so a fit at a past landmark filters to what was known then.
Lane membership is a history read through the catalog's attribute time: an `at_creation` lane is a
single row valid from the deal's creation (recorded when the deal was first known). Spells are the
shared reading in `spells.py`; a won or lost spell without a known CloseDate is dated by its closing.
"""

from datetime import date, datetime

import numpy as np

from ..catalog import Catalog
from ..contract.snapshot import DELETED, LOST, OPEN, WON, DealObservations
from . import spells as sp
from .lanes import MetricNames, hashed_once, lane_order, make_asof, record_lanes
from .store import Store

OUTCOME = {sp.OPEN: OPEN, sp.WON: WON, sp.LOST: LOST, sp.DELETED: DELETED}
NAT_D, NAT_S = np.datetime64("NaT", "D"), np.datetime64("NaT", "s")


def _s(moment: datetime | None):
    return NAT_S if moment is None else np.datetime64(moment, "s")


def _d(day) -> np.datetime64:
    return NAT_D if day is None else np.datetime64(day, "D")


def stage_order(sequences: dict[str, list[str]]) -> tuple[str, ...]:
    """Stages in pipeline order: by mean position in the observed sequences, closed stages last."""
    positions: dict[str, list[int]] = {}
    for stages in sequences.values():
        for i, stage in enumerate(stages):
            positions.setdefault(stage, []).append(i)
    return tuple(
        sorted(
            positions,
            key=lambda s: (
                s.startswith("Closed"),
                0 if s.startswith("Closed") else sum(positions[s]) / len(positions[s]),
                s,
            ),
        )
    )


def build_deal_observations(
    store: Store,
    catalog: Catalog,
    as_of: date,
    known_at: datetime | None = None,
    mode: str | None = None,
    lanes: tuple[str, ...] | None = None,
    metrics: MetricNames | None = None,
    lane_overrides: dict[str, str] | None = None,
) -> DealObservations:
    """Deals as known at K and observed to T. `lanes` fixes the lane axis (a Snapshot's, say)."""
    catalog, metrics = hashed_once(catalog), metrics or MetricNames()
    asof = make_asof(store, as_of, known_at, mode)
    opp_lane = record_lanes(store, catalog, asof, metrics.opportunities)
    opp_lane.update({r: v for r, v in (lane_overrides or {}).items() if r in opp_lane})
    lanes = (
        tuple(lanes) if lanes else tuple(lane_order(catalog, set(opp_lane.values())))
    )
    lane_ix = {lane: i for i, lane in enumerate(lanes)}
    known = asof._rows(
        """SELECT id, created_at, known_since FROM records_known('Opportunity', 'CreatedDate', ?)
           WHERE created_at <= ? ORDER BY id""",
        asof.k,
        asof.day_end,
    )
    rows = [r for r in known if r[0] in opp_lane and opp_lane[r[0]] in lane_ix]
    ids = [r[0] for r in rows]
    row_of = {opp: i for i, opp in enumerate(ids)}

    last_extract = asof._rows(
        "SELECT max(extracted_at) FROM extract WHERE source_system = 'salesforce' AND extracted_at <= ?",
        asof.k,
    )[0][0]
    horizon = min(as_of, last_extract.date()) if last_extract else as_of

    spells = [s for s in sp.read_spells(asof) if s.opp in row_of]
    observed_to = {opp: horizon for opp in ids}
    for s in spells:  # the last spell decides: a deletion censors at the first extract lacking the record
        observed_to[s.opp] = s.end.date() if s.outcome == sp.DELETED else horizon

    stage_rows = asof._rows(
        """SELECT id, value, effective_at, recorded_at FROM assertion
           WHERE entity = 'Opportunity' AND field = 'StageName' AND recorded_at <= ? AND effective_at <= ?
             AND NOT COALESCE(assumed_since_creation, FALSE) ORDER BY id, effective_at, recorded_at""",
        asof.k,
        asof.day_end,
    )
    sequences: dict[str, list[str]] = {}
    for opp, stage, *_ in stage_rows:
        if opp in row_of:
            sequences.setdefault(opp, []).append(stage)
    stages = stage_order(sequences)
    stage_ix = {s: i for i, s in enumerate(stages)}
    amount_rows = asof._rows(
        """SELECT id, cents(value), effective_at, recorded_at FROM assertion
           WHERE entity = 'Opportunity' AND field = 'Amount' AND value IS NOT NULL
             AND recorded_at <= ? AND effective_at <= ? ORDER BY id, effective_at, recorded_at""",
        asof.k,
        asof.day_end,
    )
    transitions = [
        (row_of[o], stage_ix[v], e, r) for o, v, e, r in stage_rows if o in row_of
    ]
    amounts = [(row_of[o], c, e, r) for o, c, e, r in amount_rows if o in row_of]
    first_stage = {}
    for d, _, e, _r in transitions:
        first_stage.setdefault(d, e)

    def col(table, i, dtype):
        return np.array([x[i] for x in table], dtype=dtype)

    return DealObservations(
        lanes=lanes,
        stages=stages,
        deal_ids=np.array(ids, dtype=object),
        created=np.array([_d(r[1].date()) for r in rows], dtype="datetime64[D]"),
        observed_from=np.array([_d(r[1].date()) for r in rows], dtype="datetime64[D]"),
        observed_to=np.array([_d(observed_to[o]) for o in ids], dtype="datetime64[D]"),
        stage_history_complete=np.array(
            [
                i in first_stage and first_stage[i].date() <= rows[i][1].date()
                for i in range(len(rows))
            ],
            dtype=bool,
        ),
        lane_deal=np.arange(len(rows), dtype=np.int64),
        lane_index=np.array([lane_ix[opp_lane[o]] for o in ids], dtype=np.int64),
        lane_valid_from=np.array(
            [_d(r[1].date()) for r in rows], dtype="datetime64[D]"
        ),
        lane_recorded_at=np.array([_s(r[2]) for r in rows], dtype="datetime64[s]"),
        transition_deal=col(transitions, 0, np.int64),
        transition_stage=col(transitions, 1, np.int64),
        transition_effective=np.array(
            [_s(t[2]) for t in transitions], dtype="datetime64[s]"
        ),
        transition_recorded=np.array(
            [_s(t[3]) for t in transitions], dtype="datetime64[s]"
        ),
        amount_deal=col(amounts, 0, np.int64),
        amount_cents=col(amounts, 1, np.int64),
        amount_effective=np.array([_s(a[2]) for a in amounts], dtype="datetime64[s]"),
        amount_recorded=np.array([_s(a[3]) for a in amounts], dtype="datetime64[s]"),
        spell_deal=np.array([row_of[s.opp] for s in spells], dtype=np.int64),
        spell_seq=np.array([s.no for s in spells], dtype=np.int64),
        spell_start=np.array(
            [_d(s.start.date()) for s in spells], dtype="datetime64[D]"
        ),
        spell_end=np.array(
            [_d(s.end.date() if s.end else None) for s in spells], dtype="datetime64[D]"
        ),
        spell_outcome=np.array([OUTCOME[s.outcome] for s in spells], dtype=np.int64),
        spell_close_date=np.array(
            [
                _d(
                    (s.close_date or s.end.date())
                    if s.outcome in (sp.WON, sp.LOST)
                    else None
                )
                for s in spells
            ],
            dtype="datetime64[D]",
        ),
        spell_end_recorded_at=np.array(
            [_s(s.end_recorded) for s in spells], dtype="datetime64[s]"
        ),
    )
