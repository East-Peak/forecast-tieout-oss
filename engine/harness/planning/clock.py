"""The two clocks of an estimate: T (as_of, business time) and K (known_at, knowledge)."""

import calendar
from datetime import date

import numpy as np


def as_date(x) -> np.datetime64:
    return np.datetime64(x, "D")


def as_instant(x) -> np.datetime64:
    """A datetime64[s] from an ISO string (a trailing Z is read as UTC) or a datetime64."""
    if isinstance(x, str):
        x = x.removesuffix("Z")
    return np.datetime64(x, "s")


def iso_instant(x) -> str:
    return str(as_instant(x)) + "Z"


def check_clocks(as_of, known_at) -> tuple[np.datetime64, np.datetime64]:
    """(T, K); knowledge cannot be older than the business time it is asked about."""
    t, k = as_date(as_of), as_instant(known_at)
    if k < t.astype("datetime64[s]"):
        raise ValueError(f"known_at {known_at} is before as_of {as_of}")
    return t, k


def add_months_date(d: date, months: int) -> date:
    """`d` plus whole months, the day clipped to the month's end."""
    year, month = divmod(d.year * 12 + d.month - 1 + months, 12)
    month += 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def add_months(day: np.datetime64, months: int) -> np.datetime64:
    return np.datetime64(add_months_date(day.astype(object), months), "D")
