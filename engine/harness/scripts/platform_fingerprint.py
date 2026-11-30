"""Fingerprint one synthetic company's pipeline stage by stage, to find where two platforms diverge.

Usage: python -m engine.harness.scripts.platform_fingerprint --variant demand_limited --seed 1
--workdir DIR --out fp.json. Run it on each platform and compare the two files in stage order.
"""

import argparse
import dataclasses
import hashlib
import json
import platform
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np

from engine.harness.synth.cli import HELD_OUT_SEEDS

DIGITS = 9  # significant digits kept by the rounded hashes
MAX_DEPTH = 12


# ---- pure helpers --------------------------------------------------------------------------------


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _nine(v: float) -> str:
    """A float to nine significant digits, with negative zero folded into zero."""
    return f"{v + 0.0:.{DIGITS - 1}e}"


def _flat(a: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(a).ravel()


def array_record(name: str, a: np.ndarray) -> dict:
    """Name, shape, dtype and hashes of an array; floats add aggregates and a nine-digit hash."""
    a = np.asarray(a)
    rec = {"name": name, "shape": list(a.shape), "dtype": str(a.dtype)}
    if a.dtype == object or a.dtype.kind in "US":
        rec["sha"] = _sha(repr(a.tolist()).encode())
        return rec
    rec["sha"] = _sha(_flat(a).tobytes())
    if a.dtype.kind == "f":
        flat = _flat(a).astype(float)
        with np.errstate(all="ignore"):
            rec["sum"] = float(flat.sum()) if flat.size else 0.0
            rec["min"] = float(flat.min()) if flat.size else None
            rec["max"] = float(flat.max()) if flat.size else None
        rec["sha9"] = _sha(" ".join(_nine(v) for v in flat.tolist()).encode())
    return rec


def _cell(v, nine: bool) -> str:
    if isinstance(v, float):
        return _nine(v) if nine else repr(v)
    return repr(v)


def table_record(name: str, rows) -> dict:
    """Name, row count and hashes (exact and nine-digit) of a table's rows in the order given."""
    exact, rounded = hashlib.sha256(), hashlib.sha256()
    n = 0
    for row in rows:
        exact.update("|".join(_cell(v, False) for v in row).encode() + b"\n")
        rounded.update("|".join(_cell(v, True) for v in row).encode() + b"\n")
        n += 1
    return {
        "name": name,
        "rows": n,
        "sha": exact.hexdigest(),
        "sha9": rounded.hexdigest(),
    }


def file_records(name: str, folder: Path) -> list[dict]:
    """One record per file under `folder`, sorted by relative path: its size and SHA-256."""
    out = []
    for p in sorted(x for x in Path(folder).rglob("*") if x.is_file()):
        data = p.read_bytes()
        out.append(
            {
                "name": f"{name}/{p.relative_to(folder).as_posix()}",
                "bytes": len(data),
                "sha": _sha(data),
            }
        )
    return out


def _scalar(name: str, v) -> dict:
    rec = {"name": name, "value": repr(v)}
    if isinstance(v, float):
        rec["r9"] = _nine(v)
    return rec


def search_record(name: str, siblings: int, result: float, evals: list[float]) -> dict:
    """One one-dimensional search: the objective at every point tried, the answer and the spread."""
    return {
        "name": name,
        "siblings": siblings,
        "result": result,
        "evals": evals,
        "spread": max(evals) - min(evals) if evals else 0.0,
        "sha": _sha("\n".join(repr(v) for v in evals).encode()),
        "sha9": _sha("\n".join(_nine(v) for v in evals).encode()),
    }


def _is_scalar(v) -> bool:
    return v is None or isinstance(
        v, (bool, int, float, str, date, datetime, np.generic)
    )


def sequence_record(name: str, seq) -> dict:
    """One record for a sequence of scalars: its length and hashes (exact and nine-digit)."""
    items = [v.item() if isinstance(v, np.generic) else v for v in seq]
    rec = {
        "name": name,
        "len": len(items),
        "sha": _sha("\n".join(_cell(v, False) for v in items).encode()),
    }
    if any(isinstance(v, float) for v in items):
        rec["sha9"] = _sha("\n".join(_cell(v, True) for v in items).encode())
    return rec


def walk(name: str, obj, _depth: int = 0) -> list[dict]:
    """Records for every array and scalar reachable from `obj`, in a stable order."""
    if isinstance(obj, np.ndarray):
        return [array_record(name, obj)]
    if isinstance(obj, np.generic):
        return [_scalar(name, obj.item())]
    if obj is None or isinstance(obj, (bool, int, float, str, date, datetime)):
        return [_scalar(name, obj)]
    if _depth >= MAX_DEPTH:
        return [{"name": name, "value": f"<depth {type(obj).__name__}>"}]
    out: list[dict] = []
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for f in dataclasses.fields(obj):
            out += walk(f"{name}.{f.name}", getattr(obj, f.name), _depth + 1)
    elif isinstance(obj, dict):
        for k in sorted(obj, key=str):
            out += walk(f"{name}[{k}]", obj[k], _depth + 1)
    elif isinstance(obj, (list, tuple)) and len(obj) > 8 and all(map(_is_scalar, obj)):
        out.append(sequence_record(name, obj))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out += walk(f"{name}[{i}]", v, _depth + 1)
    else:
        out.append({"name": name, "value": type(obj).__name__})
    return out


# ---- the walk through the pipeline ---------------------------------------------------------------


def _blas() -> str:
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        np.show_config()
    return buf.getvalue()


def _environment() -> dict:
    import duckdb

    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version,
        "numpy": np.__version__,
        "duckdb": duckdb.__version__,
        "blas": _blas(),
    }


def _store_records(store) -> list[dict]:
    tables = [
        r[0]
        for r in store.con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' ORDER BY 1"
        ).fetchall()
    ]
    return [
        table_record(
            f"store/{t}",
            store.con.execute(f'SELECT * FROM "{t}" ORDER BY ALL').fetchall(),
        )
        for t in tables
    ]


def _traced_estimate(estimate, *args) -> tuple[object, list[dict]]:
    """Run `estimate`, recording every prior-strength search (the objective at each point tried)."""
    from engine.harness.planning import pooling

    original, searches = pooling._strength, []

    def traced(loglik, siblings, fallback, options):
        evals: list[float] = []

        def record(x):
            evals.append(float(loglik(x)))
            return evals[-1]

        result = original(record, siblings, fallback, options)
        searches.append(
            search_record(f"search[{len(searches)}]", siblings, result[0], evals)
        )
        return result

    pooling._strength = traced
    try:
        return estimate(*args), searches
    finally:
        pooling._strength = original


def _evidence_records(name: str, evidence) -> list[dict]:
    out = []
    for a in evidence.assumptions:
        out += walk(f"{name}/{a.kind}/{a.lane}", a)
    return out


def _bridge_records(b) -> list[dict]:
    t = b.total
    out = [
        _scalar(f"bridge.total.{f}", getattr(t, f))
        for f in (
            "target_cents",
            "freeze_implied_cents",
            "plan_from_today_cents",
            "forecast_cents",
            "freeze_evidence_from_today_cents",
        )
    ]
    for x in b.by_lane:
        out += walk(f"bridge.lane[{x.lane}]", x)
    for i in b.items:
        key = f"bridge.item[{i.metric}|{i.plan_lane}]"
        out += walk(f"{key}.plan_value", i.plan_value)
        out += walk(f"{key}.evidence_value", i.evidence_value)
        out += walk(f"{key}.removal", i.removal_dollars)
        out += walk(f"{key}.add_back", i.add_back_dollars)
    out += walk("bridge.runs", b.runs)
    return out


def fingerprint(variant: str, seed: int, workdir: Path) -> list[dict]:
    """Every stage's records, in pipeline order, each tagged with its stage."""
    from engine.harness.catalog import load_catalog
    from engine.harness.evidence import load
    from engine.harness.evidence.deal_observations import build_deal_observations
    from engine.harness.evidence.roster_builder import build_roster_observations
    from engine.harness.evidence.snapshot_builder import build_snapshot
    from engine.harness.planning.bridge import State, _Runs, gap_bridge
    from engine.harness.planning.estimate import estimate
    from engine.harness.planning.forecast import ForecastOptions
    from engine.harness.planning.inputs import prepare
    from engine.harness.planning.projection import make_periods
    from engine.harness.scripts import report_common as rc
    from engine.harness.scripts.backtest_dev import (
        CATALOG_PATH,
        _estimate_options,
        _hierarchy,
    )

    stages: list[tuple[str, list[dict]]] = []
    root = rc.generate_company(variant, seed, workdir)
    stages.append(("generated_files", file_records("files", root)))

    when = rc.MID_YEAR
    store = load(rc._folders_through(root, when))
    catalog = load_catalog(CATALOG_PATH)
    stages.append(("evidence_store", _store_records(store)))

    snap = build_snapshot(store, catalog, when, mode="contemporaneous")
    stages.append(("snapshot", walk("snapshot", snap)))
    deals = build_deal_observations(
        store, catalog, when, mode="contemporaneous", lanes=snap.lanes
    )
    stages.append(("deal_observations", walk("deals", deals)))
    roster = build_roster_observations(store, catalog, when, mode="contemporaneous")
    stages.append(("roster_observations", walk("roster", roster)))

    known = f"{when}T23:59:59Z"
    evidence, searches = _traced_estimate(
        estimate,
        snap,
        deals,
        roster,
        _hierarchy(snap.lanes),
        when,
        known,
        _estimate_options(),
    )
    stages.append(("estimate_strength_searches", searches))
    stages.append(("estimate_mid", _evidence_records("evidence_mid", evidence)))
    mid = State(snap, deals, roster, evidence, when, known)

    options = ForecastOptions()
    periods = make_periods(when, 24)
    prep = prepare(snap, deals, roster, when, known, periods, options)
    stages.append(("prepared_inputs", walk("prepared", prep)))
    fc = _Runs(mid, when, 24, known).forecast(evidence, options)
    stages.append(("point_forecast", walk("forecast", fc)))
    totals = [
        _scalar(f"forecast_total.{f}", float(np.nansum(getattr(fc, f))))
        for f in (
            "bookings_open",
            "bookings_new",
            "bookings",
            "wins_open",
            "wins_new",
            "losses",
            "unidentified",
            "unidentified_dollars",
        )
    ]
    stages.append(("point_forecast_totals", totals))

    freeze = rc.build_state(root, rc.PLAN_DATE)
    stages.append(
        ("estimate_freeze", _evidence_records("evidence_freeze", freeze.evidence))
    )
    plan = rc.read_plan(root)
    bridge = gap_bridge(freeze, mid, plan, when, options)
    stages.append(("bridge", _bridge_records(bridge)))

    return [dict(r, stage=s) for s, recs in stages for r in recs]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--variant", default="demand_limited")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.seed in HELD_OUT_SEEDS:
        ap.error(f"seed {args.seed} is held out for scoring; development uses 1 to 20")
    args.workdir.mkdir(parents=True, exist_ok=True)
    doc = {
        "environment": _environment(),
        "variant": args.variant,
        "seed": args.seed,
        "records": fingerprint(args.variant, args.seed, args.workdir),
    }
    args.out.write_text(json.dumps(doc, indent=0, default=str))
    print(f"{len(doc['records'])} records -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
