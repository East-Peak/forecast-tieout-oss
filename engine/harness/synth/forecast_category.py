"""The forecast-category extension: a category per new-business deal, set at its stage images.

An annotation on a finished simulation (spec "Forecast tieout: sales-org data", gate 2). Like the
rest of the sales-org extension it reads the finished simulation, draws only from its own keyed
streams (`fc_habit`, `fc_stale`) and numbers its records in its own id ranges; no existing object
gains a field or a row.

A category is what a rep could see at the image that sets it: the stage, the deal's age, how often
the close date was pushed and the owner's habit. It never reads the eventual outcome, a later
image, or the deal's final owner. Events carry the timestamp of the image that caused them.
"""

from dataclasses import dataclass
from datetime import date

from .rng import Streams
from .sim import CLOSED_LOST, CLOSED_WON, sfid

PIPELINE, BEST_CASE, COMMIT, CLOSED, OMITTED = (
    "Pipeline",
    "Best Case",
    "Commit",
    "Closed",
    "Omitted",
)
OPEN_VALUES = (PIPELINE, BEST_CASE, COMMIT)
MAX_EVENTS = 999  # a history id holds the event number in its last three digits


@dataclass(frozen=True)
class CategoryEvent:
    """One category-setting event of a deal: `old` is None for its initialization."""

    seq: int  # 1 for the initialization
    when: str  # the timestamp of the image that caused it
    old: str | None
    new: str


def habit_of(p, streams: Streams, uid: str) -> int:
    """A person's habit, one draw for life: -1 calls early, 0 neutral, +1 calls late."""
    u = streams.uniform("fc_habit", uid)
    early, neutral, _ = p.habit_mix
    total = sum(p.habit_mix)
    return -1 if u < early / total else 0 if u < (early + neutral) / total else 1


def owner_at(owner0: str, owner_rows, when: str) -> str:
    """The owner at `when`: the deal's first owner and its owner changes up to and including
    `when` (an owner change at the image's own time comes first). Never the deal's final owner."""
    owner = owner0
    for _, at, _, new, _ in sorted(owner_rows, key=lambda r: (r[1], r[0])):
        if at <= when:
            owner = new
    return owner


def _day(when: str) -> int:
    return date.fromisoformat(when[:10]).toordinal()


def open_category(
    p, stage_index: int, habit: int, pushes: int, age_days: int, segment: str
) -> str:
    """The category of an open image from what is visible then: thresholds shifted by the owner's
    habit, one downgrade for pushes or age, clamped to Pipeline, Best Case and Commit."""
    cuts = [c + habit for c in p.cut_points]
    level = sum(stage_index >= c for c in cuts)
    if pushes >= p.push_limit or age_days > p.age_factor * p.cycle_days[segment]:
        level -= 1
    return OPEN_VALUES[max(0, min(level, len(OPEN_VALUES) - 1))]


def category_events(
    p, streams: Streams, stages: tuple[str, ...], opp, until: str | None = None
) -> list[CategoryEvent]:
    """The category events of a deal, oldest first, from its stage images alone.

    One event per change: the first image initializes, a terminal image forces Closed or Omitted, a
    reopening sets a fresh open value, and an open image after an open image may keep the previous
    value (staleness, `fc_stale`). Reads `opp.images`, `opp.owner0` and `opp.owner_rows`, and the
    creation facts `n`, `seg` and `created_day`; never the deal's outcome or final owner. With
    `until`, images after that timestamp are never read (the events up to it are unchanged)."""
    events: list[CategoryEvent] = []
    current = previous_stage = previous_close = None
    pushes = 0
    images = (i for i in opp.images if until is None or i[1] <= until)
    for n, when, stage, _, close in sorted(images, key=lambda i: (i[1], i[0])):
        if stage == CLOSED_WON:
            new = CLOSED
        elif stage == CLOSED_LOST:
            new = OMITTED
        else:
            if previous_close is not None and close > previous_close:
                pushes += 1
            previous_close = close
            habit = habit_of(p, streams, owner_at(opp.owner0, opp.owner_rows, when))
            fresh = open_category(
                p,
                stages.index(stage),
                habit,
                pushes,
                _day(when) - opp.created_day,
                opp.seg,
            )
            stale = (
                previous_stage is not None
                and previous_stage not in (CLOSED_WON, CLOSED_LOST)
                and streams.uniform("fc_stale", opp.n, n, day=opp.created_day)
                < p.p_stale
            )
            new = current if stale else fresh
        previous_stage = stage
        if new != current:
            if len(events) >= MAX_EVENTS:
                raise ValueError(
                    f"deal {opp.n}: more than {MAX_EVENTS} category events"
                )
            events.append(CategoryEvent(len(events) + 1, when, current, new))
            current = new
    return events


def forecast_category_rows(sim, at: str) -> tuple[list[dict], list[dict]]:
    """`OpportunityForecastCategory` and its history as extracted at `at`: for each new-business
    deal created and not deleted by then, the events up to `at`; the current row is the replay of
    those events (the category and the time of its latest event). A deal with no event yet has no
    row. A deleted deal is absent from `at` on, with its history."""
    p, current, history = sim.p.sales_org.forecast_category, [], []
    for o in sim.opps:
        if o.type != "New Business" or o.created > at or (o.dead and o.dead <= at):
            continue
        events = category_events(p, sim.streams, sim.p.stages, o, until=at)
        if not events:
            continue
        history += [
            {
                "Id": f"a1FHX{o.n * 1000 + e.seq:010d}",
                "OpportunityId": sfid("opp", o.n),
                "OldValue": e.old,
                "NewValue": e.new,
                "CreatedDate": e.when,
            }
            for e in events
        ]
        current.append(
            {
                "Id": f"a1FCX{o.n:010d}",
                "OpportunityId": sfid("opp", o.n),
                "Category": events[-1].new,
                "SetDate": events[-1].when,
            }
        )
    return current, history
