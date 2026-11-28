"""The run manifest: what names a forecast or a simulation so that it can be reproduced."""

import hashlib
from dataclasses import dataclass

from .assumptions import AssumptionSet

MODEL_VERSION = "planning-forecast/1"


def fingerprint(assumptions: AssumptionSet) -> str:
    """A hash of every assumption's key, validity, basis and payload as the run reads them
    (a scenario is read through its base)."""
    resolved = assumptions.resolve()
    rows = [
        repr((k, a.payload, a.valid_from, a.valid_to, a.basis))
        for k, a in sorted(resolved.assumptions.items())
    ]
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class RunManifest:
    kind: str  # forecast | simulation
    as_of: str  # T
    known_at: str  # K
    model_version: str
    assumption_fingerprint: str  # for a simulation: of the replicate sets, in order
    options: str  # the options as run, in full
    options_fingerprint: str
    seed: int | None  # None for the expectation
    horizon_months: int
    n_draws: int = 0
    note: str = ""

    @property
    def run_id(self) -> str:
        key = "|".join(
            str(x)
            for x in (
                self.kind,
                self.as_of,
                self.known_at,
                self.model_version,
                self.assumption_fingerprint,
                self.options_fingerprint,
                self.seed,
                self.horizon_months,
                self.n_draws,
            )
        )
        return hashlib.sha256(key.encode()).hexdigest()[:16]


def options_fingerprint(options) -> str:
    return hashlib.sha256(repr(options).encode()).hexdigest()[:16]
