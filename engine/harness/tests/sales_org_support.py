"""A small development company for the sales-org tests (not a test module).

Fourteen months of a demand-limited company on development seed 1: seconds to build, enough for
losses, reopenings and corrections, hires, departures and backfills."""

from datetime import date
from functools import cache

from engine.harness.synth.params import CompanyParams
from engine.harness.synth.run import run_company


@cache
def small_company():
    params = CompanyParams.for_variant("demand_limited", end=date(2023, 3, 31))
    return run_company(params, 1)
