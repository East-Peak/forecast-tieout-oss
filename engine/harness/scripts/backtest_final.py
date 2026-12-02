"""The single scoring run of the forward forecast on the held-out seeds, 101 to 120.

Run once, after the development backtest is accepted. The configuration is fixed here and in the
design's dated note, before the run: both company variants, both as-of dates, every held-out seed,
20 bootstrap replicates per forecast, weekly admission steps, and the hiring benchmark on the
capacity-constrained company for seeds 101 to 103. The only arguments are where to work and, optionally, where to write the JSON.

    python -m engine.harness.scripts.backtest_final --workdir <folder>
"""

import argparse
import sys
from pathlib import Path

from engine.harness.scripts import backtest_dev

SEEDS = [str(s) for s in range(101, 121)]
HIRE_SEEDS = ["101", "102", "103"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--json", type=Path, help="also write the scored rows as JSON")
    args = ap.parse_args(argv)
    backtest_dev.HELD_OUT_SEEDS = ()  # this run is what they were held out for
    extra = ["--json", str(args.json)] if args.json else []
    return backtest_dev.main(
        [
            *("--seeds", *SEEDS),
            *("--dates", "plan", "mid"),
            *("--draws", "20"),
            *("--hire-variants", "capacity_constrained"),
            *("--hire-seeds", *HIRE_SEEDS),
            *("--workers", str(args.workers)),
            *("--workdir", str(args.workdir)),
            *extra,
        ]
    )


if __name__ == "__main__":
    sys.exit(main())
