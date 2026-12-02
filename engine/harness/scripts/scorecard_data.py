"""Combine a backtest's rows and the baselines' numbers into the document the scorecard page reads.

    python -m engine.harness.scripts.scorecard_data --backtest bt.json --baselines baselines.json \\
        --out screen/data/scorecard.json [--limits limits.txt]

No forecasting happens here, only arithmetic over the two inputs. Shares are fractions (0.03 is 3%)
and nothing is rounded; the page formats. Per cell (variant by as-of date):

  lean          sum of signed errors over the sum of outcomes (mean error as a share of the mean outcome)
  typical_miss  the mean over companies of |error| / outcome
  range         how many outcomes fell inside the replicates' 10th to 90th range, and its mean width
                as a share of the outcome

The script refuses inputs that do not describe the same companies, dates and outcomes.
"""

import argparse
import json
import sys
from pathlib import Path

BASELINES = ("target", "run_rate", "weighted_pipeline")
OUTCOME_TOLERANCE = 1.0  # dollars


def _lean(errors, outcomes) -> float:
    return sum(errors) / sum(outcomes)


def _typical_miss(errors, outcomes) -> float:
    return sum(abs(e) / o for e, o in zip(errors, outcomes)) / len(outcomes)


def _summary(forecasts, outcomes) -> dict:
    errors = [f - o for f, o in zip(forecasts, outcomes)]
    return {
        "lean": _lean(errors, outcomes),
        "typical_miss": _typical_miss(errors, outcomes),
    }


def _index_baselines(baselines: dict) -> dict:
    found = {}
    for company in baselines["companies"]:
        if "error" in company:
            raise ValueError(
                f"the baselines run failed for {company['variant']} seed {company['seed']}"
            )
        for c in company["cells"]:
            key = (company["variant"], company["seed"], c["label"])
            if key in found:
                raise ValueError(f"baselines list {key} twice")
            found[key] = c
    return found


def _index_rows(rows) -> dict:
    found = {}
    for r in rows:
        key = (r["variant"], r["seed"], r["label"])
        if key in found:
            raise ValueError(f"backtest lists {key} twice")
        found[key] = r
    return found


def _check_agreement(rows: dict, base: dict) -> None:
    if rows.keys() != base.keys():
        only_bt = sorted(rows.keys() - base.keys())
        only_bl = sorted(base.keys() - rows.keys())
        raise ValueError(
            "the backtest and the baselines do not cover the same companies and dates: "
            f"only in the backtest {only_bt[:5]}, only in the baselines {only_bl[:5]}"
        )
    for key, r in rows.items():
        b = base[key]
        if abs(r["outcome"] - b["outcome"]) > OUTCOME_TOLERANCE:
            raise ValueError(
                f"outcome disagrees for {key}: backtest {r['outcome']}, baselines {b['outcome']}"
            )
        if r["as_of"] != b["as_of"]:
            raise ValueError(
                f"as-of date disagrees for {key}: backtest {r['as_of']}, baselines {b['as_of']}"
            )


def _segments(rows) -> dict:
    out = {}
    names = sorted({name for r in rows for name in r["segments"]})
    for name in names:
        pairs = [
            (s["point"], s["outcome"])
            for r in rows
            if (s := r["segments"].get(name)) and "point" in s and "outcome" in s
        ]
        if not pairs:
            continue
        errors = [p - o for p, o in pairs]
        outcomes = [o for _, o in pairs]
        out[name] = {
            "n": len(pairs),
            "lean_dollars": sum(errors) / len(pairs),
            "lean": _lean(errors, outcomes),
            "outcome_mean": sum(outcomes) / len(pairs),
        }
    return out


def _cell(variant: str, label: str, rows: list, base: dict) -> dict:
    rows = sorted(rows, key=lambda r: r["seed"])
    outcomes = [r["outcome"] for r in rows]
    points = [r["point"] for r in rows]
    means = [r["mean"] for r in rows]
    inside = sum(r["q10"] <= r["outcome"] <= r["q90"] for r in rows)
    widths = [(r["q90"] - r["q10"]) / r["outcome"] for r in rows]
    baselines = {
        name: _summary([base[(variant, r["seed"], label)]["baselines"][name] for r in rows], outcomes)
        for name in BASELINES
    }  # fmt: skip
    companies = []
    for r in rows:
        o = r["outcome"]
        theirs = base[(variant, r["seed"], label)]["baselines"]
        companies.append({
            "seed": r["seed"],
            "outcome": o,
            "point": r["point"],
            "error": (r["point"] - o) / o,
            "range_low": (r["q10"] - o) / o,
            "range_high": (r["q90"] - o) / o,
            "baseline_errors": {n: (theirs[n] - o) / o for n in BASELINES},
        })  # fmt: skip
    return {
        "variant": variant,
        "label": label,
        "as_of": rows[0]["as_of"],
        "n": len(rows),
        "point": _summary(points, outcomes),
        "mean_lean": _lean([m - o for m, o in zip(means, outcomes)], outcomes),
        "range": {"inside": inside, "n": len(rows), "mean_width": sum(widths) / len(widths)},
        "baselines": baselines,
        "companies": companies,
        "segments": _segments(rows),
    }  # fmt: skip


def combine(backtest: dict, baselines: dict, limits=None) -> dict:
    """The scorecard document. Raises ValueError when the inputs do not describe the same run."""
    rows, base = _index_rows(backtest["rows"]), _index_baselines(baselines)
    _check_agreement(rows, base)
    meta = dict(backtest["meta"])
    if limits:
        meta["limits"] = list(limits)
    cells = []
    for variant in meta["variants"]:
        for label in meta["dates"]:
            chosen = [r for k, r in rows.items() if k[0] == variant and k[2] == label]
            if chosen:
                cells.append(_cell(variant, label, chosen, base))
    return {"meta": meta, "cells": cells}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backtest", type=Path, required=True)
    ap.add_argument("--baselines", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limits", type=Path, help="a text file, one limit per line")
    args = ap.parse_args(argv)
    limits = None
    if args.limits:
        lines = args.limits.read_text().splitlines()
        limits = [line.strip() for line in lines if line.strip()]
    try:
        document = combine(
            json.loads(args.backtest.read_text()),
            json.loads(args.baselines.read_text()),
            limits,
        )
    except ValueError as err:
        sys.exit(f"scorecard_data: {err}")
    args.out.write_text(json.dumps(document, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
