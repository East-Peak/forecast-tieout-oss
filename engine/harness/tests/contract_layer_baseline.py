"""The contract layer's invariance baseline (not a test module).

Decision 1 of the contract-layer spec: adding contracts, renewals and expansion must leave the
new-business book exactly as it was. `fingerprints` reduces a generated company to digests of
everything new business is made of, and `contract_layer_baseline.json` holds the digests the
generator produced before the contract layer existed (main at d3b122f).

What is compared, keyed so a difference names its place:
- every extract date, every object that existed then: the rows projected onto that object's
  fields, keyed by the schema key. Opportunities that are not New Business (the old `_Renewal`
  clutter before, the contract layer's renewals and expansions after) and their history rows are
  left out on both sides, which is the spec's one permitted replacement;
- the truth files (new-business truth, observable scoring inputs) and the truth manifest, with the
  contract layer's own parameters removed;
- at the plan date and at mid-year: the snapshot, the deal observations, the roster inputs, the
  estimated assumptions and the forecast.

Manifests and whole-file hashes are not compared: they change by construction.

The sales-org extension's objects (PersonManager, AccountIndustry, OpportunityLossReason and the
quotas' QuotaSeat, QuotaPlan, QuotaAssignment) are new
files, so they are never in a reference projection: `default_objects` leaves them out and the
comparison of a later commit passes the reference's digest file as `--objects`.

Rewrite the baseline (only from a commit whose new-business book is the reference):

    python -m engine.harness.tests.contract_layer_baseline --write
"""

import argparse
import dataclasses
import hashlib
import json
import math
from datetime import date
from pathlib import Path

import numpy as np

BASELINE = Path(__file__).with_name("contract_layer_baseline.json")
COMPANIES = (
    ("capacity_constrained", 1),
    ("demand_limited", 1),
    ("capacity_constrained", 2),
)
OPP_CHILDREN = ("OpportunityHistory", "OpportunityFieldHistory")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def canon(x):
    """A JSON-ready, deterministic image of a result object (dataclasses, arrays, containers)."""
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return {f.name: canon(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, np.ndarray) and x.dtype == object:  # bytes would be pointers
        return ["ndarray", "object", list(x.shape), canon(x.ravel().tolist())]
    if isinstance(x, np.ndarray):
        return [
            "ndarray",
            str(x.dtype),
            list(x.shape),
            hashlib.sha256(np.ascontiguousarray(x).tobytes()).hexdigest(),
        ]
    if isinstance(x, np.generic):
        return canon(x.item())
    if isinstance(x, dict):
        return [
            [canon(k), canon(v)]
            for k, v in sorted(x.items(), key=lambda kv: repr(kv[0]))
        ]
    if isinstance(x, (list, tuple)):
        return [canon(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted((canon(v) for v in x), key=repr)
    if isinstance(x, float):
        return "nan" if math.isnan(x) else repr(x)
    if isinstance(x, date):
        return x.isoformat()
    if x is None or isinstance(x, (str, int, bool)):
        return x
    raise TypeError(f"no canonical form for {type(x).__name__}")


def digest(x) -> str:
    return _sha(json.dumps(canon(x), separators=(",", ":")))


TOLERANT = (
    "assumptions",
    "forecast",
)  # the estimation numerics: compared within the tolerance
TOLERANCE = 1e-7  # relative, against the absolute sum: platform noise is about 1e-12


def _floats(values) -> dict:
    v = np.asarray(values, dtype=float).ravel()
    finite = v[np.isfinite(v)]
    return {"f": [int(v.size), int(np.isnan(v).sum()), int(np.isposinf(v).sum()),
                  int(np.isneginf(v).sum()), float(finite.sum()), float(np.abs(finite).sum()),
                  float((finite * finite).sum())]}  # fmt: skip


def numeric_image(x) -> dict[str, dict]:
    """Every leaf of a result, grouped by path with list positions as `*`: a group's floats as
    tolerant aggregates, its other leaves as one exact digest of their values in order."""
    floats: dict[str, list] = {}
    exact: dict[str, list] = {}

    def walk(v, at):
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            for f in dataclasses.fields(v):
                walk(getattr(v, f.name), f"{at}/{f.name}" if at else f.name)
        elif isinstance(v, dict):
            for k in sorted(v, key=repr):
                walk(v[k], f"{at}/{k}" if at else str(k))
        elif (isinstance(v, np.ndarray) and v.dtype.kind == "f") or (
            isinstance(v, (list, tuple)) and v and all(isinstance(e, float) for e in v)
        ):
            floats.setdefault(at, []).extend(
                np.asarray(v, dtype=float).ravel().tolist()
            )
            exact.setdefault(at + "#shape", []).append(list(np.shape(v)))
        elif isinstance(v, (list, tuple)):
            exact.setdefault(at + "#len", []).append(f"{type(v).__name__}:{len(v)}")
            for e in v:
                walk(e, f"{at}/*")
        elif isinstance(v, (float, np.floating)):
            floats.setdefault(at, []).append(float(v))
        else:
            leaf = (
                digest(v)
                if isinstance(v, np.ndarray)
                else f"{type(v).__name__}:{canon(v)}"
            )
            exact.setdefault(at, []).append(leaf)

    walk(x, "")
    image = {k: _floats(v) for k, v in floats.items()}
    image.update({k: {"e": _sha(json.dumps(v))} for k, v in exact.items()})
    return image


def _close(a: list, b: list) -> bool:
    if a[:4] != b[:4]:
        return False
    scale = max(abs(a[5]), abs(b[5]), 1e-300)
    sq = max(abs(a[6]), abs(b[6]), 1e-300)
    return (abs(a[4] - b[4]) <= TOLERANCE * scale and abs(a[5] - b[5]) <= TOLERANCE * scale
            and abs(a[6] - b[6]) <= TOLERANCE * sq)  # fmt: skip


def _differs(a: dict | None, b: dict | None) -> bool:
    if a is None or b is None or set(a) != set(b):
        return True
    return a["e"] != b["e"] if "e" in a else not _close(a["f"], b["f"])


# A hash of `repr` of the assumptions' float payloads: platforms differ in its every bit. The
# assumptions it hashes are compared within the tolerance, so it is not compared again.
DERIVED = ("manifest/assumption_fingerprint",)


# Fields added to a result after the baseline was frozen: absent from the baseline they are new,
# not moved (once a baseline holds them they are compared like any other).
ADDED_FIELDS = ("open_deal_expectation/curve_source",)


def _added(key: str, before: dict) -> bool:
    return key not in before and any(
        key == f or key.startswith((f + "#", f + "/")) for f in ADDED_FIELDS
    )


def differences(before: dict, after: dict) -> list[str]:
    """Paths whose leaves differ beyond the tolerance (or exist on one side only)."""
    keys = sorted((set(before) | set(after)) - set(DERIVED))
    return [
        k
        for k in keys
        if not _added(k, before) and _differs(before.get(k), after.get(k))
    ]


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def default_objects() -> dict[str, list[str]]:
    """Every object of the reference (the contract layer, commit 4684a2d) and its fields: the
    schemas without the sales-org extension, whose objects are new files compared by nothing."""
    from engine.harness.contract.schemas import FORECAST_CATEGORY, SALES_ORG, SCHEMAS

    return {
        name: [f.name for f in s.fields]
        for name, s in SCHEMAS.items()
        if name not in SALES_ORG + FORECAST_CATEGORY
    }


def extract_digests(
    out: Path, objects: dict[str, list[str]] | None = None
) -> dict[str, str]:
    """`<date>/<system>/<object>` -> digest of its new-business rows on its own fields.

    `objects` names each object's fields (from the reference side); None takes the reference's
    objects from the schemas. An object not named is not compared."""
    from engine.harness.contract.schemas import SCHEMAS

    fields = objects or default_objects()
    result = {}
    for folder in sorted((out / "extracts").iterdir()):
        sf = folder / "salesforce" / "Opportunity.jsonl"
        other = (
            {r["Id"] for r in _rows(sf) if r["Type"] != "New Business"}
            if sf.exists()
            else set()
        )
        for system in sorted(p for p in folder.iterdir() if p.is_dir()):
            for name, names in sorted(fields.items()):
                path = system / f"{name}.jsonl"
                if not path.exists():
                    continue
                rows = _rows(path)
                if name == "Opportunity":
                    rows = [r for r in rows if r["Id"] not in other]
                elif name in OPP_CHILDREN:
                    rows = [r for r in rows if r["OpportunityId"] not in other]
                key = SCHEMAS[name].key
                projected = sorted(
                    ({k: r[k] for k in names} for r in rows),
                    key=lambda r: [r[k] for k in key],
                )
                text = json.dumps(projected, sort_keys=True, separators=(",", ":"))
                result[f"{folder.name}/{system.name}/{name}"] = _sha(text)
    return result


def comparable_manifest(manifest: dict) -> dict:
    """The truth manifest without parameters only one side has: the contract layer's, the old
    renewal clutter's that it replaces, and the sales-org extension's."""
    params = {
        k: v
        for k, v in manifest["params"].items()
        if k not in ("contracts", "p_renewal_clutter", "sales_org")
    }
    return {**manifest, "params": params}


# Truth files only the sales-org extension writes: new files, compared by nothing.
EXTENSION_TRUTH = ("quota_diagnostics.json",)


def truth_digests(out: Path) -> dict[str, str]:
    truth = out / "truth"
    result = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(truth.iterdir())
        if p.is_file() and p.name not in ("manifest.json", *EXTENSION_TRUTH)
    }
    manifest = comparable_manifest(json.loads((truth / "manifest.json").read_text()))
    for key, value in sorted(manifest.items()):
        result[f"manifest.json/{key}"] = digest(value)
    return result


def pipeline_digests(variant: str, seed: int) -> dict[str, str]:
    from engine.harness.planning.forecast import (
        ForecastOptions,
        default_horizon_months,
        forecast,
    )
    from engine.harness.tests.bridge_generated_support import MID_YEAR, state
    from engine.harness.tests.test_synth_plan import PLAN_DATE

    result = {}
    for when in (PLAN_DATE, MID_YEAR):
        s = state(variant, when, seed)
        fc = forecast(s.snapshot, s.deals, s.roster, s.evidence, when,
                      default_horizon_months(when), ForecastOptions(step_days=7))  # fmt: skip
        for name, value in (("snapshot", s.snapshot), ("deal_observations", s.deals),
                            ("roster", s.roster), ("assumptions", s.evidence), ("forecast", fc)):  # fmt: skip
            result[f"{when}/{name}"] = (
                numeric_image(value) if name in TOLERANT else digest(value)
            )
    return result


def fingerprints(
    variant: str, seed: int, objects: dict[str, list[str]] | None = None
) -> dict:
    from engine.harness.tests.bridge_generated_support import company

    out = company(variant, seed)
    return {
        "extracts": extract_digests(out, objects),
        "truth": truth_digests(out),
        "pipeline": pipeline_digests(variant, seed),
    }


def load_baseline() -> dict:
    return json.loads(BASELINE.read_text())


def moved(before: dict, after: dict) -> list[str]:
    """Every place one company's digests differ from its baseline: `changed: ...` for a digest or numeric image that
    moved (or is gone), `new: ...` for one the baseline does not have."""
    out = []
    for part, digests in before.items():
        for key, value in digests.items():
            now = after.get(part, {}).get(key)
            if isinstance(
                value, dict
            ):  # a numeric image, compared within the tolerance
                paths = differences(value, now if isinstance(now, dict) else {})
                out += [f"changed: {part}: {key}: {p}" for p in paths[:10]]
            elif now != value:
                out.append(f"changed: {part}: {key}")
    out += [
        f"new: {part}: {key}"
        for part, digests in after.items()
        for key in digests
        if key not in before.get(part, {})
    ]
    return out


def compare(before: dict, after: dict) -> dict[str, list[str]]:
    """Company by company, `moved` for every company on either side (one missing from a side says so)."""
    result = {}
    for name in sorted(before["companies"].keys() | after["companies"].keys()):
        a, b = before["companies"].get(name), after["companies"].get(name)
        result[name] = (
            moved(a, b) if a and b else ["missing: " + ("after" if a else "before")]
        )
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true", help="rewrite the baseline file")
    ap.add_argument(
        "--only",
        help="companies as variant/seed, comma separated (development seeds 1 to 20 only)",
    )
    ap.add_argument(
        "--objects",
        type=Path,
        help="a digest file whose object fields to project onto (the reference side's)",
    )
    ap.add_argument(
        "--out", type=Path, help="write the digests here instead of the baseline file"
    )
    ap.add_argument(
        "--compare",
        nargs=2,
        type=Path,
        metavar=("BEFORE", "AFTER"),
        help="compare two digest files",
    )
    args = ap.parse_args(argv)
    if args.compare:
        before, after = (json.loads(p.read_text()) for p in args.compare)
        found = compare(before, after)
        for name, places in found.items():
            print(
                f"{name}: {'unchanged' if not places else f'{len(places)} places moved'}"
            )
            for place in places[:20]:
                print(f"  {place}")
        return 1 if any(found.values()) else 0
    companies = COMPANIES
    if args.only:
        companies = tuple(
            (v, int(s)) for v, s in (c.split("/") for c in args.only.split(","))
        )
        if any(not 1 <= s <= 20 for _, s in companies):
            ap.error("development seeds are 1 to 20; held-out seeds are never run")
    objects = json.loads(args.objects.read_text())["objects"] if args.objects else None
    data = {
        "objects": objects or default_objects(),
        "companies": {f"{v}/{s}": fingerprints(v, s, objects) for v, s in companies},
    }
    text = json.dumps(data, indent=1, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text)
    elif args.write and not args.only:
        BASELINE.write_text(text)
    print(_sha(text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
