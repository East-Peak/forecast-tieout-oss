"""Generated companies shared by every test process (not a test module).

`generated_dir` writes a company's extracts and truth once, to a folder named by the generator's source
and the request, and hands every later caller (in any xdist worker) the same read-only folder. Callers
must not write into it. Tests that check determinism or compare two runs generate for themselves.
"""

import hashlib
import os
import shutil
import tempfile
import time
from datetime import date
from functools import cache
from pathlib import Path

from engine.harness.synth.cli import generate
from engine.harness.synth.params import CompanyParams, Intervention

HARNESS = Path(__file__).resolve().parents[1]
STALE_AFTER = 2 * 24 * 3600


@cache
def _source_digest() -> str:
    h = hashlib.sha256()
    for package in ("synth", "contract"):
        for path in sorted((HARNESS / package).rglob("*.py")):
            h.update(str(path.relative_to(HARNESS)).encode())
            h.update(path.read_bytes())
    return h.hexdigest()[:12]


def _root() -> Path:
    root = Path(tempfile.gettempdir()) / f"harness_generated_{_source_digest()}"
    root.mkdir(exist_ok=True)
    for old in Path(tempfile.gettempdir()).glob("harness_generated_*"):
        if old != root and time.time() - old.stat().st_mtime > STALE_AFTER:
            shutil.rmtree(old, ignore_errors=True)
    return root


def generated_dir(
    params: CompanyParams,
    seed: int,
    dates: list[date] | None = None,
    intervention: Intervention | None = None,
    replicate: int = 0,
    fork_day: int | None = None,
) -> Path:
    """The folder `generate(...)` would have written, made once and shared (read-only)."""
    request = repr((params.to_dict(), seed, dates, intervention, replicate, fork_day))
    key = hashlib.sha256(request.encode()).hexdigest()[:16]
    target = _root() / key
    if not target.exists():
        scratch = target.with_name(f"{key}.{os.getpid()}.tmp")
        shutil.rmtree(scratch, ignore_errors=True)
        generate(
            params,
            seed,
            scratch,
            dates,
            intervention,
            replicate=replicate,
            fork_day=fork_day,
        )
        try:
            scratch.rename(target)
        except OSError:  # another worker finished first
            shutil.rmtree(scratch, ignore_errors=True)
    return target


def shared_value(name: str, key: tuple, compute):
    """A small result (numbers, dicts) of a simulation, computed once for every test process."""
    import pickle

    digest = hashlib.sha256(repr((name, key)).encode()).hexdigest()[:16]
    path = _root() / f"{name}-{digest}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())  # written whole by an atomic replace
    value = compute()
    scratch = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    scratch.write_bytes(pickle.dumps(value))
    scratch.replace(path)
    return value
