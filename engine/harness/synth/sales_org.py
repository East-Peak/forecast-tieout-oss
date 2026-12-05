"""The sales-org extension: reporting line, account industry and loss reasons.

Annotations on a finished simulation (spec "Forecast tieout: sales-org data", gate 1). Like the
contract layer they read the finished simulation, draw only from their own keyed streams and number
their records in their own ID ranges; they never touch `sim.opps` or any other simulation
collection, and no existing object gains a field or a row.
"""

from dataclasses import dataclass
from datetime import date

LEAD_DAYS = 30  # a manager is in the line this long before the first report starts
LEADER, MANAGER_NAMES = (
    "MGR-001",
    (
        "Morgan Leadwell",
        "Quinn Teamsby",
        "Robin Lineford",
        "Sasha Deskley",
        "Taylor Rosterman",
        "Uma Pipelyne",
    ),
)


@dataclass(frozen=True)
class Member:
    """One person of the reporting line: an employee of the simulation or a manager."""

    person_id: str
    name: str
    role: str
    manager_id: str | None
    start: int  # first day, as an ordinal


def reporting_line(people) -> list[Member]:
    """A static line over the AEs and BDRs: one manager per team, one leader above the managers.

    Managers and the leader are not people of the simulation (no capacity, no deals); each starts
    `LEAD_DAYS` before the earliest start of the people under them, so a manager exists before
    every report. Marketing and customer success are not in the line."""
    teams: dict[str, list] = {}
    for x in people:
        if x.role in ("AE", "BDR"):
            teams.setdefault(x.team, []).append(x)
    managers = []
    for i, team in enumerate(sorted(teams), start=2):
        start = min(x.start for x in teams[team]) - LEAD_DAYS
        managers.append((f"MGR-{i:03d}", team, start))
    if not managers:
        return []
    names = iter(MANAGER_NAMES)
    line = [
        Member(
            LEADER,
            next(names),
            "Sales Leader",
            None,
            min(m[2] for m in managers) - LEAD_DAYS,
        )
    ]
    ids = {team: pid for pid, team, _ in managers}
    line += [
        Member(pid, next(names), "Sales Manager", LEADER, s) for pid, _, s in managers
    ]
    line += [
        Member(x.pid, x.name, x.role, ids[team], x.start)
        for team, xs in sorted(teams.items())
        for x in xs
    ]
    return line


def person_manager_rows(line: list[Member], when: date) -> list[dict]:
    """The `PersonManager` rows of an extract on `when`: everyone in the line by then."""
    day = when.toordinal()
    return [
        {
            "PersonId": m.person_id,
            "Name": m.name,
            "Role": m.role,
            "ManagerId": m.manager_id,
            "StartDate": date.fromordinal(m.start).isoformat(),
        }
        for m in line
        if m.start <= day
    ]
