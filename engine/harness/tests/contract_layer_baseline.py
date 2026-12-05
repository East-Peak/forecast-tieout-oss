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


DIGITS = 9  # significant digits compared: Mac and Linux agree to about 1e-12 (platform_fingerprint)


def _nine(v) -> str:
    """A float to nine significant digits, magnitudes below 1e-9 folded into zero (complex: both parts)."""
    if isinstance(v, complex):
        return f"{_nine(v.real)}{_nine(v.imag)}j"
    if math.isnan(v):
        return "nan"
    if abs(v) < 1e-9:  # noise around zero is absolute, not relative
        v = 0.0
    return f"{v + 0.0:.{DIGITS - 1}e}"


def canon(x):
    """A JSON-ready, deterministic image of a result object (dataclasses, arrays, containers)."""
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return {f.name: canon(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, np.ndarray) and x.dtype == object:  # bytes would be pointers
        return ["ndarray", "object", list(x.shape), canon(x.ravel().tolist())]
    if (
        isinstance(x, np.ndarray) and x.dtype.kind in "fc"
    ):  # platforms differ in the last bits
        text = ",".join(_nine(v) for v in np.ascontiguousarray(x).ravel().tolist())
        return ["ndarray", str(x.dtype), list(x.shape), _sha(text)]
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
        return _nine(x)
    if isinstance(x, date):
        return x.isoformat()
    if x is None or isinstance(x, (str, int, bool)):
        return x
    raise TypeError(f"no canonical form for {type(x).__name__}")


def digest(x) -> str:
    return _sha(json.dumps(canon(x), separators=(",", ":")))


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def extract_digests(
    out: Path, objects: dict[str, list[str]] | None = None
) -> dict[str, str]:
    """`<date>/<system>/<object>` -> digest of its new-business rows on its own fields.

    `objects` names each object's fields (from the baseline); None reads them from the schemas."""
    from engine.harness.contract.schemas import SCHEMAS

    fields = objects or {
        name: [f.name for f in s.fields] for name, s in SCHEMAS.items()
    }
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


def truth_digests(out: Path) -> dict[str, str]:
    truth = out / "truth"
    result = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(truth.iterdir())
        if p.is_file() and p.name != "manifest.json"
    }
    manifest = json.loads((truth / "manifest.json").read_text())
    # the contract layer's parameters, and the old renewal clutter's that it replaces
    manifest["params"].pop("contracts", None)
    manifest["params"].pop("p_renewal_clutter", None)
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
            result[f"{when}/{name}"] = digest(value)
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true", help="rewrite the baseline file")
    args = ap.parse_args(argv)
    from engine.harness.contract.schemas import SCHEMAS

    data = {
        "objects": {name: [f.name for f in s.fields] for name, s in SCHEMAS.items()},
        "companies": {f"{v}/{s}": fingerprints(v, s) for v, s in COMPANIES},
    }
    text = json.dumps(data, indent=1, sort_keys=True) + "\n"
    if args.write:
        BASELINE.write_text(text)
    print(_sha(text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
