"""A small hand-built world for the forecast tests (not a test module).

One AE team, two lanes: `Paid` (MQL-driven) and `Partner` (a run rate). Twelve months of history
ending 2025-12, a few open deals, and assumption sets written out by hand, so every expected
number can be worked on paper. Competing risks are exponential: a win hazard and a loss hazard
per day, so the incidence by day is closed-form.
"""

import dataclasses
from datetime import date

import numpy as np

from engine.harness.contract.snapshot import Measure
from engine.harness.planning.assumptions import (
    Assumption,
    AssumptionSet,
    Attrition,
    CarryingCeiling,
    CumulativeIncidence,
    DealSize,
    Heads,
    LargeDeals,
    OffersPerMql,
    Provenance,
    Ramp,
    RunRate,
    SpendResponse,
    Unestimated,
    WinCell,
    WinProbability,
)
from engine.harness.tests.planning_support import make_deals, make_snapshot, person_rows

MONTHS = tuple(f"2025-{m:02d}" for m in range(1, 13))
LANES = ("Paid", "Partner")
AS_OF = date(2025, 12, 31)
K = "2025-12-31T23:00:00Z"
CREATED = "2025-12-01"


def incidence(rate_win, rate_loss, support, horizon=365):
    t = np.arange(support + 1)
    total = rate_win + rate_loss
    done = 1 - np.exp(-total * t)
    win, loss = rate_win / total * done, rate_loss / total * done
    return CumulativeIncidence(
        tuple(win), tuple(loss), tuple(1 - win - loss), support, horizon
    )


def cell(stage, age, inc):
    return WinCell(stage, age, float(inc.win[-1]), None, 365, None, 0, 0, 0, 10, 10.0,
                   incidence=inc, support_end=inc.support_end)  # fmt: skip


def win_probability(
    rate_win=0.01, rate_loss=0.02, support=400, stages=("Early", "Late")
):
    inc = incidence(rate_win, rate_loss, support)
    cells = tuple(
        cell(s, a, inc) for s in stages for a in ("0-90d", "91-180d", "181d+")
    )
    return WinProbability(cells, cell(None, None, inc))


def deal_size(mean=10_000.0, sd=3_000.0):
    return DealSize(mean, mean, sd, 100.0, 0.0, None, LargeDeals(None, 0, 0.0), 50)


def prov(count=10.0, exposure=10.0):
    return Provenance(count, exposure, None, None, str(AS_OF), K, "complete")


def evidence(**over) -> AssumptionSet:
    """Both lanes estimated, ceiling 6 per ramped AE, no attrition, no pending hires."""
    items = {
        ("win_probability", "Paid"): win_probability(),
        ("win_probability", "Partner"): win_probability(0.008, 0.012),
        ("deal_size", "Paid"): deal_size(),
        ("deal_size", "Partner"): deal_size(20_000.0),
        ("offers_per_mql", "Paid"): OffersPerMql(0.6),
        ("run_rate", "Partner"): RunRate(3.0, 2.0, 4.0),
        ("spend_response", "Paid"): SpendResponse(),
        ("carrying_ceiling", "AE-X"): CarryingCeiling(6.0),
        ("attrition", "role=AE"): Attrition(0.0, 0.0, 0.0),
        ("ramp", "role=AE"): Ramp(
            "AE",
            ((1, 12),),
            (1.0,),
            ((1.0, 1.0),),
            (1.0,) * 12,
            (100.0,),
            500.0,
            "fitted",
        ),
        ("heads", "*"): Heads(()),
        ("load_stretch", "*"): Unestimated(
            "unidentified", "load never reached the knot"
        ),
    }
    items.update(over)
    return AssumptionSet(
        "evidence",
        tuple(
            Assumption(
                kind, lane, payload, str(AS_OF), None, "evidence", "test", K, prov()
            )
            for (kind, lane), payload in items.items()
        ),
    )


def masked_team():
    return Measure(
        ("team", "month"),
        np.zeros((1, len(MONTHS)), dtype=np.int64),
        np.ones((1, len(MONTHS)), dtype=bool),
    )


def world(
    history_mqls=100,
    n_open=12,
    rows=None,
    pending=(),
    reqs=None,
    ceilings=True,
    **measures,
):
    """(snapshot, deals, roster, assumptions) as of 2025-12-31."""
    n = len(MONTHS)
    rows = rows or [
        *person_rows("ae1", "AE", "AE-X", "2024-01-01", segment="SMB"),
        *person_rows("ae2", "AE", "AE-X", "2024-06-01", segment="SMB"),
    ]
    arrivals = np.array([[60] * n, [3] * n])
    queue = np.zeros((2, n), dtype=np.int64)
    base = {
        "mqls": Measure(("lane", "month"), np.array([[history_mqls] * n, [0] * n])),
        "arrivals": Measure(("lane", "month"), arrivals),
        "open_end": Measure(("lane", "month"), np.array([[8] * n, [4] * n])),
        "bookings_cents": Measure(
            ("lane", "month"),
            np.array([[1_000_000 + m for m in range(n)], [500_000] * n]),
        ),
        "queue_end": Measure(("lane", "month"), queue),
        "heads": masked_team(),  # as in the observable truth: the roster says who is ramped
        "ramped_heads": masked_team(),
    }
    base.update(measures)
    snap = make_snapshot(MONTHS, rows, lanes=LANES, **base, pending=pending)
    exits = np.stack(
        [np.array([[12] * n, [0] * n]), np.zeros((2, n), dtype=np.int64)], axis=2
    )
    snap = dataclasses.replace(
        snap,
        exit_reasons=("rejected_fit", "expired_no_capacity"),
        exits=Measure(("lane", "month", "reason"), exits),
    )
    created = (
        np.array([CREATED] * n_open, dtype="datetime64[D]") + np.arange(n_open) % 20
    )
    deals = make_deals(created=created, lane=[i % 2 for i in range(n_open)],
                       win_t=np.full(n_open, 9999.0), loss_t=np.full(n_open, 9999.0),
                       world_end="2025-12-31", late_t=np.full(n_open, 5.0), lanes=LANES,
                       amount_cents=np.full(n_open, 1_000_000))  # fmt: skip
    return snap, deals, snap.roster, evidence()


def with_assumptions(base: AssumptionSet, **over) -> AssumptionSet:
    """`base` with (kind, lane) payloads replaced; keys are 'kind|lane'."""
    swap = {tuple(k.split("|")): v for k, v in over.items()}
    out = tuple(
        dataclasses.replace(a, payload=swap.pop(a.key)) if a.key in swap else a
        for a in base.assumptions
    )
    assert not swap, f"unknown keys {list(swap)}"
    return AssumptionSet("evidence", out)


def scenario(base: AssumptionSet, **changes) -> AssumptionSet:
    """A scenario overlay on `base`; keys are 'kind|lane'."""
    out = []
    for key, payload in changes.items():
        kind, lane = key.split("|")
        old = base.get(kind, lane)
        out.append(dataclasses.replace(old, payload=payload, basis="scenario"))
    return base.overlay(tuple(out))


def requisition(planned, delay_days=0, req_id="REQ-1", team="AE-X"):
    from engine.harness.planning.assumptions import RequisitionStart, StartDelay

    delay = StartDelay((delay_days,), (0.0,), 12, 0, "AE", delay_days)
    return RequisitionStart(req_id, team, "AE", planned, 0, delay)
