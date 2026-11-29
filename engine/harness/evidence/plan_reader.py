"""The stated plan lines of one plan version, as the store knew them by a knowledge time K.

A line is known by K when its own `recorded_at` is not after K. The extract that carried it is only
transport (the plan file is repeated in every extract from the plan date, stamped at the end of the
day), so the extract time is not a knowledge time here; a line the store does not hold is not known.
The same line may arrive more than once: for each (metric, lane, period, role) the latest recorded
version is returned.
"""

from datetime import datetime

from ..contract.plan import PlanLine, PlanLines
from .store import Store

ISO = "%Y-%m-%dT%H:%M:%SZ"


def read_plan_lines(
    store: Store, plan_version: str | None, known_at: datetime
) -> PlanLines:
    """The lines of `plan_version` known by `known_at` (naive UTC). With no version named, the one
    version known by then; several known versions is an error."""
    con = store.con
    versions = [
        v
        for (v,) in con.execute(
            """SELECT DISTINCT p.plan_version FROM raw_plan_lines p JOIN extract e USING (extract_id)
               WHERE p.recorded_at <= ? ORDER BY 1""",
            [known_at],
        ).fetchall()
    ]
    if plan_version is None:
        if len(versions) > 1:
            raise ValueError(
                f"several plan versions are known by {known_at}: {', '.join(versions)}"
            )
        plan_version = versions[0] if versions else ""
    rows = con.execute(
        f"""SELECT metric, lane, strftime(period, '%Y-%m-%d'), value, unit, role, author,
                   strftime(recorded_at, '{ISO}')
            FROM (SELECT p.*, e.extracted_at,
                         row_number() OVER (PARTITION BY p.metric, p.lane, p.period, p.role
                                            ORDER BY p.recorded_at DESC, e.extracted_at DESC, e.extract_id DESC) AS rank
                  FROM raw_plan_lines p JOIN extract e USING (extract_id)
                  WHERE p.plan_version = ? AND p.recorded_at <= ?)
            WHERE rank = 1 ORDER BY role, metric, lane, period""",
        [plan_version, known_at],
    ).fetchall()
    return PlanLines(
        plan_version,
        known_at.strftime(ISO),
        tuple(PlanLine(plan_version, *r) for r in rows),
    )
