"""The naive baselines on the held-out seeds, 101 to 120: the counterpart of `backtest_final`.

Run once, with the backtest's final run, so the scorecard compares like with like. The seeds and
both company variants are fixed here; the only arguments are where to work and, optionally, where
to write the JSON.

    python -m engine.harness.scripts.backtest_baselines_final --workdir <folder> --json out.json
"""

import argparse
import sys
from pathlib import Path

from engine.harness.scripts import backtest_baselines

SEEDS = "101-120"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--json", type=Path, help="also write the numbers as JSON")
    args = ap.parse_args(argv)
    backtest_baselines.HELD_OUT_SEEDS = ()  # this run is what they were held out for
    extra = ["--json", str(args.json)] if args.json else []
    return backtest_baselines.main(
        [
            *("--variants", *backtest_baselines.VARIANTS),
            *("--seeds", SEEDS),
            *("--workers", str(args.workers)),
            *("--workdir", str(args.workdir)),
            *extra,
        ]
    )


if __name__ == "__main__":
    sys.exit(main())
