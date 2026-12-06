"""Fixtures for the sensitivity tests that worker processes must be able to import by name: the test module
itself is imported under a rootdir-relative name the spawned workers cannot resolve."""

import time

from engine.harness.planning.pooling import StrengthFit
from engine.harness.tests import bridge_support as bs
from engine.harness.tests.forecast_support import deal_size

MOVES = {"interval_low": 8_000.0, "interval_high": 15_000.0}


def fit(choice, moved=True, bound=False, interval=(2.0, 400.0)):
    """A fitted strength: the best is the plateau's top (10); a moved one sits at an interval end."""
    strength = (
        10.0
        if choice == "best" or not moved
        else {"interval_low": 2.0, "interval_high": 400.0}[choice]
    )
    return StrengthFit(strength, "empirical_bayes", False, (8.0, 10.0), interval, (False, bound), choice)  # fmt: skip


def fits_of(requested, fitted=("win_probability", "deal_size"), still=("deal_size",)):
    """The fits an estimate would log: the requested family at its choice, every other at best."""
    out = {family: [fit("best")] for family in fitted}
    out["offers_per_mql"] = [StrengthFit(20.0, "fallback")]
    for family, choice in requested.items():
        if family in fitted:
            out[family] = [fit(choice, moved=family not in still)]
    return out


def reestimate(log=None, size=None):
    def run(state, requested):
        if log is not None:
            log.append((state.as_of, tuple(requested.items())))
        evidence = state.evidence
        if requested and size:
            value = size[next(iter(requested.values()))]
            evidence = bs.stamped(
                bs.evidence_at(**{f"deal_size|{bs.SMB}": deal_size(value)}), state.as_of
            )
        return evidence, fits_of(requested)

    return run


class Workers:
    """A reestimate a worker process can unpickle (module level, no closure): the `size` moves of `run`,
    an optional delay per family (to make later runs finish first), and an optional family that raises."""

    def __init__(self, delays=None, fail=None):
        self.delays, self.fail = delays or {}, fail

    def __call__(self, state, requested):
        ((family, _),) = requested.items()
        time.sleep(self.delays.get(family, 0.0))
        if family == self.fail:
            raise ValueError(f"the {family} estimate failed")
        return reestimate(size=MOVES)(state, requested)
