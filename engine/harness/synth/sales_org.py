"""The sales-org extension: reporting line, account industry and loss reasons.

Annotations on a finished simulation (spec "Forecast tieout: sales-org data", gate 1). Like the
contract layer they read the finished simulation, draw only from their own keyed streams and number
their records in their own ID ranges; they never touch `sim.opps` or any other simulation
collection, and no existing object gains a field or a row.
"""

from dataclasses import dataclass
from datetime import date

from .params import SalesOrgParams
from .rng import Streams
from .sim import CLOSED_LOST, CLOSED_WON, pick

LEAD_DAYS = 30  # a manager is in the line this long before the first report starts
MAX_EPISODES = 99  # a loss-reason id holds the episode in its last two digits


@dataclass(frozen=True)
class Member:
    """One person of the reporting line: an employee of the simulation or a manager."""

    person_id: str
    name: str
    role: str
    manager_id: str | None
    start: int  # first day, as an ordinal


def reporting_line(people, p: SalesOrgParams | None = None) -> list[Member]:
    """A static line over the AEs and BDRs: one manager per team, one leader above the managers.

    The line is built from the finished roster: a historical assignment, not an active roster (join
    `people` for employment dates). Manager ids and names come from `SalesOrgParams.managers`, keyed
    by team name, so they do not depend on which other teams exist; a staffed team with no
    configured manager is an error. Managers and the leader are not people of the simulation (no
    capacity, no deals); each manager starts `LEAD_DAYS` before the earliest start of the people
    under them, so a manager exists before every report. Marketing and customer success are not in
    the line."""
    p = p or SalesOrgParams()
    teams: dict[str, list] = {}
    for x in people:
        if x.role in ("AE", "BDR"):
            teams.setdefault(x.team, []).append(x)
    unknown = sorted(set(teams) - set(p.managers))
    if unknown:
        raise ValueError(
            f"no manager configured for team(s) {unknown}; add them to SalesOrgParams.managers"
        )
    if not teams:
        return []
    starts = {t: min(x.start for x in xs) - LEAD_DAYS for t, xs in teams.items()}
    leader_id, leader_name = p.leader
    line = [
        Member(
            leader_id,
            leader_name,
            "Sales Leader",
            None,
            min(starts.values()) - LEAD_DAYS,
        )
    ]
    line += [
        Member(*p.managers[t], "Sales Manager", leader_id, starts[t])
        for t in sorted(teams, key=lambda t: p.managers[t][0])
    ]
    line += [
        Member(x.pid, x.name, x.role, p.managers[team][0], x.start)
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


# ---- industry -------------------------------------------------------------------------------

T_ACCOUNT = (
    9 * 3600 + 2
)  # an account is created at this time of its first deal's day (see sim)


def industry_of(
    p: SalesOrgParams, streams: Streams, account: int, segment: str, day: int
) -> str:
    """The account's industry: one draw from its segment's mix, keyed by the account alone, so
    nothing that happens to the account or its deals can move it."""
    weights = dict(zip(p.industries, p.industry_mix[segment], strict=True))
    return pick(weights, streams.uniform("industry", account, day=day))


def account_industry_rows(sim, at: str) -> list[dict]:
    """`AccountIndustry` as extracted at `at`: one row per account created by then. The segment is
    the one the account was created in (its first deal's), the industry is fixed for life."""
    first = {}
    for o in sim.opps:
        first.setdefault(o.account.n, o)
    rows = []
    for a in sim.accounts:
        if a.created > at:
            continue
        o = first.get(a.n)
        if o is None:  # the simulator creates an account with its first deal
            raise ValueError(f"account {a.n} was created but has no opportunity")
        rows.append(
            {
                "Id": f"a1ISX{a.n:010d}",
                "AccountId": f"001SY{a.n:010d}",
                "Industry": industry_of(
                    sim.p.sales_org, sim.streams, a.n, o.seg, o.created_day
                ),
                "CreatedDate": a.created,
            }
        )
    return rows


# ---- loss reasons ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LossEpisode:
    """One loss of a deal: when it was recorded and the last open stage it was recorded from."""

    episode: int  # 1 for the first loss, 2 after a reopening and a second loss
    recorded: str
    last_open: str


def loss_episodes(images, deal=None) -> list[LossEpisode]:
    """The loss episodes in a deal's stage images `(n, ts, stage, cents, close_day)`, oldest
    first. An episode starts at a Closed Lost image that follows an open stage; further Closed
    Lost images (a correction of the close) belong to the same episode; a reopening ends it. Only
    images up to the loss are read, so nothing after it can alter the episode. A deal that starts
    Closed Lost or is lost straight from Closed Won does not occur in the simulator and has no
    policy here: it raises a ValueError naming `deal`."""
    episodes, previous = [], None
    for _, when, stage, _, _ in images:
        if stage == CLOSED_LOST and previous in (None, CLOSED_WON):
            raise ValueError(
                f"deal {deal}: Closed Lost image after "
                f"{'no earlier image' if previous is None else 'Closed Won'}; unsupported history"
            )
        if stage == CLOSED_LOST and previous != CLOSED_LOST:
            episodes.append(LossEpisode(len(episodes) + 1, when, previous))
        previous = stage
    return episodes


def loss_reason(
    p: SalesOrgParams,
    streams: Streams,
    opp: int,
    episode: int,
    last_open: str,
    segment: str,
    day: int,
) -> str | None:
    """The recorded reason of one loss episode, from its last open stage and segment; None when
    the field was left unfilled (a draw of its own)."""
    if streams.uniform("loss_blank", opp, episode, day=day) < p.p_reason_blank:
        return None
    weights = dict(
        zip(
            p.loss_reasons,
            (
                a * b
                for a, b in zip(
                    p.loss_by_stage[last_open],
                    p.loss_segment_tilt[segment],
                    strict=True,
                )
            ),
            strict=True,
        )
    )
    return pick(weights, streams.uniform("loss_reason", opp, episode, day=day))


def loss_reason_rows(sim, at: str) -> list[dict]:
    """`OpportunityLossReason` as extracted at `at`: one row for each new-business deal that is
    closed lost at `at`, for its current episode. A reopened deal has none until it is lost again."""
    rows = []
    for o in sim.opps:
        if o.created > at or (o.dead and o.dead <= at):
            continue
        shown = [i for i in o.images if i[1] <= at]
        if not shown or shown[-1][2] != CLOSED_LOST:
            continue
        now = loss_episodes(shown, o.n)[-1]
        if now.episode > MAX_EPISODES:
            raise ValueError(
                f"deal {o.n}: episode {now.episode} exceeds {MAX_EPISODES}, the most an id holds"
            )
        rows.append(
            {
                "Id": f"a1LSX{o.n * 100 + now.episode:010d}",
                "OpportunityId": f"006SY{o.n:010d}",
                "Episode": now.episode,
                "Reason": loss_reason(
                    sim.p.sales_org,
                    sim.streams,
                    o.n,
                    now.episode,
                    now.last_open,
                    o.seg,
                    o.created_day,
                ),
                "CreatedDate": now.recorded,
            }
        )
    return rows
