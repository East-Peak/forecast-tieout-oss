"""Quotas for AE seats (spec "Forecast tieout: sales-org data", gate 3).

A quota is a plan-date assignment of a segment's new-business target to AE seats by fiscal quarter.
Everything here is an annotation: it reads the finished roster only through what was knowable on
each recording day, draws only from its own keyed stream, and gives no existing object a field or a
row. The over-assignment and the ramp are synthetic assumptions of ours. A seat's plan-date allocation is
frozen for the plan year (quota stays on the seat); revisions only repartition its days by holder.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from ..contract.keys import lane_key
from .params import SEGMENTS, CompanyParams, SalesOrgParams
from .people import Person, predecessor_id, requisition_rows
from .plan import month_firsts, split_exact
from .rng import Streams
from .run import Company
from .sim import ts

# When, on the day it is known, each recording is made (the extract of a day is cut at 23:00 UTC).
PLAN_SEC = 18 * 3600  # the plan: after its lines, which are stated by 16:00
HIRE_SEC = (
    9 * 3600
)  # a hire is known when it starts (the same stamp as the user record)
EXIT_SEC = (
    17 * 3600
)  # a departure is known on the last day (the people extract shows the end)


def ramp_pct(tenure_day: int, ramp: tuple[tuple[int, int], ...]) -> int:
    """Percent of quota carried on a tenure day (day 1 is the start day); 100 past the last step."""
    for through, pct in ramp:
        if tenure_day <= through:
            return pct
    return 100


def _half_up(x: Fraction) -> int:
    return (2 * x.numerator + x.denominator) // (2 * x.denominator)


def base_quota_cents(
    target: int, over_pct: int, quarter_days: int, weighted_pct_days: int, step: int
) -> int | None:
    """Quota of one fully ramped seat for a quarter: the target times (1 + over-assignment) over the
    weighted seat-quarters (the sum of each seat's ramp-weighted days over the quarter's days),
    rounded to `step` cents. `weighted_pct_days` is that sum in percent-days. None when no seat has
    any weight: the segment-quarter has no base quota."""
    if weighted_pct_days <= 0:
        return None
    exact = Fraction(target * (100 + over_pct) * quarter_days, weighted_pct_days)
    return _half_up(exact / step) * step


def seat_quota_cents(
    base: int | None, weighted_pct_days: int, quarter_days: int
) -> int:
    """A seat's quota for a quarter: the base times its weight, in whole cents (half up)."""
    if base is None:
        return 0
    return _half_up(Fraction(base * weighted_pct_days, 100 * quarter_days))


def draw_over_assignment(p: SalesOrgParams, streams: Streams) -> int:
    """The company's over-assignment in whole percent: one draw from the `quota_over` stream."""
    lo, hi = p.over_assignment_pct
    return lo + int(streams.uniform("quota_over") * (hi - lo + 1))


@dataclass(frozen=True)
class Quarter:
    label: str  # for example FY25-Q1
    first: date
    last: date

    @property
    def days(self) -> int:
        return self.last.toordinal() - self.first.toordinal() + 1


@dataclass(frozen=True)
class Seat:
    """A seat of the ledger: who or what it stands for on the plan date, and its planned start."""

    seat_id: str
    segment: str
    team: str
    source: str  # employee | requisition | plan_added
    source_key: str  # person id, requisition id, or the plan's added-hire key
    planned_start: date

    def row(self) -> dict:
        return {
            "SeatId": self.seat_id,
            "Segment": self.segment,
            "Team": self.team,
            "Source": self.source,
            "SourceKey": self.source_key,
            "PlannedStart": self.planned_start.isoformat(),
        }


@dataclass(frozen=True)
class Stay:
    """One person in a seat as known at some moment: the end is None until it is known."""

    person_id: str
    start: int  # ordinal of the first day
    end: int | None  # ordinal of the last day, once known


@dataclass(frozen=True)
class QuotaBuild:
    seats: tuple[Seat, ...]
    plans: tuple[dict, ...]
    assignments: tuple[dict, ...]  # every revision of every seat-quarter, oldest first
    seat_of: dict[str, str]  # person id -> seat id, for matched AEs
    unmatched: tuple[str, ...]  # hires inside the quota window that match no seat
    recorded_at: (
        str  # the plan date's moment: when the ledger and revision 1 were recorded
    )


def _iso(day: int) -> str:
    return date.fromordinal(day).isoformat()


def plan_ledger(
    people: list[Person], p: CompanyParams, plan_date: date, added: list[dict]
) -> list[Seat]:
    """The seats on the plan date, and nothing else: AEs employed that day (the people extract's
    own reading of an end date), requisitions open that day, and the plan's added AE hires. A
    person who left on or before the plan date, or a requisition opened later, is not here."""
    team_of = {s.name: s.team for s in p.segments}
    seg_of = {t: n for n, t in team_of.items()}
    day = plan_date.toordinal()
    found = [
        (seg_of[x.team], x.team, "employee", x.pid, plan_date)
        for x in people
        if x.role == "AE" and x.start <= day and (x.end is None or x.end > day)
    ]
    for r in requisition_rows(p, people, plan_date):
        if r["role"] == "AE" and r["status"] == "open":
            start = date.fromisoformat(r["planned_start"])
            found.append(
                (seg_of[r["team"]], r["team"], "requisition", r["req_id"], start)
            )
    for a in added:
        if a["role"] == "AE":
            start = date.fromisoformat(a["planned_start"])
            key = f"PLAN-AE-{a['segment']}"  # the plan's own key for its added hire
            found.append(
                (a["segment"], team_of[a["segment"]], "plan_added", key, start)
            )
    rank = {"employee": 0, "requisition": 1, "plan_added": 2}
    found.sort(key=lambda f: (SEGMENTS.index(f[0]), rank[f[2]], f[3]))
    return [Seat(f"QS-{i:03d}", *f) for i, f in enumerate(found, 1)]


def match_hires(
    people: list[Person], seats: list[Seat], plan_date: date, window_last: date
) -> tuple[dict[str, list[Person]], tuple[str, ...]]:
    """Each seat's chain of holders, oldest first, and the hires that match no seat.

    An employee of the plan date holds the seat of their own id. A later hire matches by requisition
    id (a requisition or plan-added seat) or, as a backfill (the id convention of `people.backfill_id`), takes
    its predecessor's seat. Anything else is unmatched: no quota, never a convenient vacancy. Only
    hires that start inside the quota window are counted."""
    day = plan_date.toordinal()
    by_key = {s.source_key: s.seat_id for s in seats}
    chains: dict[str, list[Person]] = {s.seat_id: [] for s in seats}
    seat_of: dict[str, str] = {}
    unmatched = []
    for x in sorted(
        (x for x in people if x.role == "AE"), key=lambda x: (x.start, x.pid)
    ):
        if x.start <= day:
            seat = by_key.get(x.pid)
        elif x.req_id is not None:
            seat = by_key.get(x.req_id)
            if seat is not None and chains[seat]:
                seat = None  # a seat takes one requisition hire
        else:
            before = predecessor_id(x.pid)
            seat = seat_of.get(before) if before is not None else None
        if seat is not None:
            chains[seat].append(x)
            seat_of[x.pid] = seat
        elif day < x.start <= window_last.toordinal():
            unmatched.append(x.pid)
    return chains, tuple(sorted(unmatched))


def known_stays(chain: list[Person], moment: str) -> list[Stay]:
    """The chain as it is known at `moment`: a person from the day their start is recorded, and
    their end only from the day it is recorded. Nothing later is visible."""
    return [
        Stay(
            x.pid,
            x.start,
            x.end if x.end is not None and ts(x.end, EXIT_SEC) <= moment else None,
        )
        for x in chain
        if ts(x.start, HIRE_SEC) <= moment
    ]


def planned_pcts(
    planned: int, stays: list[Stay], quarter: Quarter, ramp: tuple[tuple[int, int], ...]
) -> list[int]:
    """The planned ramp percent of each day of the quarter, as known on the plan date: a known
    holder ramps from their own start; a seat without one ramps from its planned start (zero before
    it). These percents, and the cents allocated by them, are frozen for the plan year."""
    out = []
    for d in range(quarter.first.toordinal(), quarter.last.toordinal() + 1):
        holder = next(
            (s for s in stays if s.start <= d and (s.end is None or d <= s.end)), None
        )
        out.append(ramp_pct(d - (holder.start if holder else planned) + 1, ramp))
    return out


def holder_labels(
    stays: list[Stay], quarter: Quarter, ramp: tuple[tuple[int, int], ...]
) -> list[tuple[str | None, int]]:
    """For each day of the quarter, who holds the seat (None when vacant) and the holder's own
    tenure-ramp percent (zero with no holder). A holder ramps from their own start."""
    out = []
    for d in range(quarter.first.toordinal(), quarter.last.toordinal() + 1):
        holder = next(
            (s for s in stays if s.start <= d and (s.end is None or d <= s.end)), None
        )
        out.append(
            (holder.person_id, ramp_pct(d - holder.start + 1, ramp))
            if holder
            else (None, 0)
        )
    return out


def weighted_pct_days(pcts: list[int]) -> int:
    return sum(pcts)


def frozen_allocation(planned_pct: list[int], total: int) -> list[int]:
    """The seat-quarter's planned cents by day: `total` split exactly over the planned ramp
    percents. Computed once, on the plan date; every later revision sums these same days, so
    rounding never moves the planned cents of any day range."""
    return split_exact(total, planned_pct)


def schedule(
    planned: list[int],
    planned_pct: list[int],
    labels: list[tuple[str | None, int]],
    quarter: Quarter,
    base: int | None,
) -> list[dict]:
    """The complete interval schedule of one seat for one quarter: runs of one holder at one
    holder percent and one planned percent. Each interval sums the frozen planned cents of its
    days and carries the holder's own quota beside it. Where the holder's percent equals the
    planned percent the holder's cents are the planned cents of the day; elsewhere the holder's
    rate is the base times the percent, split exactly over those days. Per interval, in cents:
    planned = holder + unstaffed + ramp gap - excess assigned."""
    n, first = len(labels), quarter.first.toordinal()
    off = [
        i
        for i, (who, pct) in enumerate(labels)
        if who is not None and pct != planned_pct[i]
    ]
    rest = (
        _half_up(Fraction(base * sum(labels[i][1] for i in off), 100 * quarter.days))
        if base is not None
        else 0
    )
    split = dict(zip(off, split_exact(rest, [labels[i][1] for i in off]), strict=True))
    holder = [
        0 if who is None else split.get(i, planned[i])
        for i, (who, _) in enumerate(labels)
    ]
    runs: list[list] = []
    for i in range(n):
        key = (*labels[i], planned_pct[i])
        if runs and runs[-1][0] == key:
            runs[-1][2] = i
        else:
            runs.append([key, i, i])
    # full: one holder holds every day at 100 percent, whatever the planned percent does
    whole_quarter = labels[0][0] is not None and set(labels) == {(labels[0][0], 100)}
    out = []
    for (who, pct, ppct), a, b in runs:
        plan = sum(planned[a : b + 1])
        mine = sum(holder[a : b + 1])
        basis = (
            "vacant"
            if who is None
            else "ramping"
            if pct < 100
            else "full"
            if whole_quarter
            else "prorated"
        )
        out.append(
            {
                "PersonId": who,
                "EffectiveFrom": _iso(first + a),
                "EffectiveTo": _iso(first + b),
                "PlannedQuotaCents": plan,
                "HolderQuotaCents": mine,
                "UnstaffedQuotaCents": plan if who is None else 0,
                "RampGapCents": max(plan - mine, 0) if who is not None else 0,
                "ExcessAssignedCents": max(mine - plan, 0),
                "PlannedRampPct": ppct,
                "HolderRampPct": pct,
                "Basis": basis,
            }
        )
    return out


def ramp_text(ramp: tuple[tuple[int, int], ...]) -> str:
    parts, low = [], 1
    for through, pct in ramp:
        parts.append(
            f"{low}-{through}: {pct}%" if low > 1 else f"days {low}-{through}: {pct}%"
        )
        low = through + 1
    return "; ".join([*parts, f"{low}+: 100%"])


def build_quotas(
    people: list[Person],
    p: CompanyParams,
    plan_date: date,
    quarters: tuple[Quarter, ...],
    targets: dict[tuple[str, str], int],
    added: list[dict],
    over_pct: int,
) -> QuotaBuild:
    """Quotas for the quarters after the plan date. `targets` is cents by (segment, quarter label).

    Revision 1 of every seat-quarter is recorded on the plan date from what that day knew (the
    ledger, the plan's target and the over-assignment); it never reads a later start or end."""
    so, ramp = p.sales_org, p.sales_org.quota_ramp
    quarters = tuple(q for q in quarters if q.last >= plan_date)
    seats = plan_ledger(people, p, plan_date, added)
    chains, unmatched = match_hires(people, seats, plan_date, quarters[-1].last)
    seat_of = {x.pid: sid for sid, chain in chains.items() for x in chain}
    plan_moment = ts(plan_date.toordinal(), PLAN_SEC)
    plans, assignments, base_of, latest = [], [], {}, {}
    frozen: dict[
        tuple[str, str], tuple[list[int], list[int]]
    ] = {}  # planned cents, pct

    def record(seat: Seat, q: Quarter, moment: str, labels):
        planned, ppct = frozen[seat.seat_id, q.label]
        rows = schedule(planned, ppct, labels, q, base_of[seat.segment, q.label])
        shape = [tuple(r.values()) for r in rows]
        revision = latest.get((seat.seat_id, q.label), (0, None))
        if shape == revision[1]:
            return  # nothing changed: no new revision
        n = revision[0] + 1
        latest[seat.seat_id, q.label] = (n, shape)
        for k, r in enumerate(rows, 1):
            assignments.append(
                {
                    "Id": f"QA-{seat.seat_id[3:]}-{q.label}-{n:02d}-{k:02d}",
                    "SeatId": seat.seat_id,
                    "FiscalQuarter": q.label,
                    "Revision": n,
                    "RecordedAt": moment,
                    **r,
                }
            )

    for q in quarters:
        plan_stays = {
            s.seat_id: known_stays(chains[s.seat_id], plan_moment) for s in seats
        }
        first = {
            s.seat_id: planned_pcts(
                s.planned_start.toordinal(), plan_stays[s.seat_id], q, ramp
            )
            for s in seats
        }
        for seg in SEGMENTS:
            mine = [s for s in seats if s.segment == seg]
            target = targets.get((seg, q.label), 0)
            base = base_quota_cents(
                target,
                over_pct,
                q.days,
                sum(weighted_pct_days(first[s.seat_id]) for s in mine),
                so.quota_round_cents,
            )
            base_of[seg, q.label] = base
            for s in mine:
                total = seat_quota_cents(
                    base, weighted_pct_days(first[s.seat_id]), q.days
                )
                frozen[s.seat_id, q.label] = (
                    frozen_allocation(first[s.seat_id], total),
                    first[s.seat_id],
                )
                record(s, q, plan_moment, holder_labels(plan_stays[s.seat_id], q, ramp))
            plans.append(
                {
                    "Id": f"QP-{q.label}-{seg}",
                    "Segment": seg,
                    "FiscalQuarter": q.label,
                    "PlanTargetCents": target,
                    "OverAssignmentPct": over_pct,
                    "RampSchedule": ramp_text(ramp),
                    "BaseQuotaCents": base,
                    "AssignedTotalCents": sum(
                        sum(frozen[s.seat_id, q.label][0]) for s in mine
                    ),
                    "RecordedAt": plan_moment,
                }
            )
    # Events, each on the day it is known and not before: a hire on its start day (a requisition
    # hire or a backfill), a departure on the last day. Every seat-quarter not yet over gets a whole
    # new schedule built from the stays known at that moment; the earlier revisions stay as they are.
    day = plan_date.toordinal()
    events = {
        (ts(x.start, HIRE_SEC), sid)
        for sid, chain in chains.items()
        for x in chain
        if x.start > day
    } | {
        (ts(x.end, EXIT_SEC), sid)
        for sid, chain in chains.items()
        for x in chain
        if x.end is not None and x.end > day
    }
    seat_by_id = {s.seat_id: s for s in seats}
    for moment, sid in sorted(events):
        seat = seat_by_id[sid]
        for q in quarters:
            if q.last.isoformat() >= moment[:10]:
                stays = known_stays(chains[sid], moment)
                record(seat, q, moment, holder_labels(stays, q, ramp))
    return QuotaBuild(
        tuple(seats),
        tuple(plans),
        tuple(assignments),
        seat_of,
        unmatched,
        plan_moment,
    )


def latest_revision_rows(assignments, cutoff: str) -> list[dict]:
    """The rule for reading quota at a cutoff: for each seat-quarter, the latest revision recorded at
    or before `cutoff` (a UTC timestamp), whole. Earlier revisions are ignored, never edited."""
    latest: dict[tuple[str, str], int] = {}
    for r in assignments:
        if r["RecordedAt"] <= cutoff:
            key = (r["SeatId"], r["FiscalQuarter"])
            latest[key] = max(latest.get(key, 0), r["Revision"])
    return [
        r
        for r in assignments
        if r["RecordedAt"] <= cutoff
        and r["Revision"] == latest[r["SeatId"], r["FiscalQuarter"]]
    ]


def _sum_reading(assignments, cutoff: str, field: str) -> int:
    return sum(r[field] for r in latest_revision_rows(assignments, cutoff))


def planned_quota_cents(assignments, cutoff: str) -> int:
    """The team obligation at a cutoff: the planned cents of the selected revisions. The planned
    cents of a seat-quarter never change in a plan year, so this is the same at every cutoff."""
    return _sum_reading(assignments, cutoff, "PlannedQuotaCents")


def holder_quota_cents(assignments, cutoff: str) -> int:
    """The individual obligation at a cutoff: the holders' own quota in the selected revisions
    (zero for a vacant interval)."""
    return _sum_reading(assignments, cutoff, "HolderQuotaCents")


def quota_problems(
    b: QuotaBuild, people: list[Person], quarters: tuple[Quarter, ...]
) -> list[str]:
    """What is wrong with the assignments, as messages (empty when sound). Each revision is a
    complete schedule: its intervals lie inside the quarter, follow each other without overlap or
    gap, and cover it. A person's interval lies within their employment as known at the revision's
    own recording moment: not before their recorded start, not after an end already recorded, and
    not cut short by an end that was not yet recorded (a leak of the future). Every interval obeys
    planned = holder + unstaffed + ramp gap - excess assigned, in exact cents, and every revision
    of a seat-quarter has the planned total of revision 1 (the allocation is frozen)."""
    by_pid = {x.pid: x for x in people}
    quarter = {q.label: q for q in quarters}
    groups: dict[tuple[str, str, int], list[dict]] = {}
    for r in b.assignments:
        groups.setdefault((r["SeatId"], r["FiscalQuarter"], r["Revision"]), []).append(
            r
        )
    problems = []
    for (seat, label, revision), rows in sorted(groups.items()):
        q, tag = quarter[label], f"{seat} {label} r{revision}"
        moments = {r["RecordedAt"] for r in rows}
        if len(moments) != 1:
            problems.append(f"{tag}: one revision recorded at several moments")
        moment = min(moments)
        covered = q.first.toordinal() - 1  # the last day covered so far
        held: dict[str, int] = {}  # person -> last day held in this revision
        open_ended: set[str] = (
            set()
        )  # people whose end was not yet recorded at its moment
        for r in sorted(rows, key=lambda r: r["EffectiveFrom"]):
            a = date.fromisoformat(r["EffectiveFrom"]).toordinal()
            z = date.fromisoformat(r["EffectiveTo"]).toordinal()
            if a < q.first.toordinal() or z > q.last.toordinal() or z < a:
                problems.append(f"{tag}: interval outside the quarter")
            parts = [
                r[k]
                for k in (
                    "PlannedQuotaCents",
                    "HolderQuotaCents",
                    "UnstaffedQuotaCents",
                    "RampGapCents",
                    "ExcessAssignedCents",
                )
            ]
            if min(parts) < 0:
                problems.append(f"{tag}: a negative quota amount")
            if r["PlannedQuotaCents"] != parts[1] + parts[2] + parts[3] - parts[4]:
                problems.append(
                    f"{tag}: planned is not holder + unstaffed + gap - excess"
                )
            if r["PersonId"] is None and (parts[1] or parts[3] or parts[4]):
                problems.append(f"{tag}: a vacant interval carries holder quota")
            if r["PersonId"] is not None and parts[2]:
                problems.append(f"{tag}: an occupied interval carries unstaffed quota")
            if a <= covered:
                problems.append(f"{tag}: intervals overlap")
            elif a > covered + 1:
                problems.append(f"{tag}: gap before {r['EffectiveFrom']}")
            covered = max(covered, z)
            who = by_pid.get(r["PersonId"])
            if r["PersonId"] is None:
                continue
            if who is None or a < who.start or ts(who.start, HIRE_SEC) > moment:
                problems.append(f"{tag}: {r['PersonId']} outside employment (start)")
                continue
            ended = who.end is not None and ts(who.end, EXIT_SEC) <= moment
            if ended and z > who.end:
                problems.append(f"{tag}: {r['PersonId']} outside employment (end)")
            held[r["PersonId"]] = max(held.get(r["PersonId"], 0), z)
            if not ended:
                open_ended.add(r["PersonId"])
        problems += [
            f"{tag}: {who} stops before the quarter's end with no end recorded yet (leak)"
            for who in sorted(open_ended)
            if held[who] < q.last.toordinal()
        ]
        if covered != q.last.toordinal():
            problems.append(f"{tag}: gap at the end of the quarter")
    for seat, label in {(s, f) for s, f, _ in groups}:
        got = sorted(r for s, f, r in groups if (s, f) == (seat, label))
        if got != list(range(1, len(got) + 1)):
            problems.append(f"{seat} {label}: revisions {got} are not 1, 2, 3...")
        planned = {
            n: sum(r["PlannedQuotaCents"] for r in groups[seat, label, n]) for n in got
        }
        if any(total != planned.get(1) for total in planned.values()):
            problems.append(
                f"{seat} {label}: planned total moves between revisions {planned}"
            )
    return problems


def quota_rows(b: QuotaBuild, when: date) -> dict[str, list[dict]]:
    """The quota objects of an extract on `when` (cut at 23:00 UTC): only rows recorded by then."""
    cutoff = f"{when.isoformat()}T23:00:00Z"
    return {
        "QuotaSeat": [s.row() for s in b.seats] if b.recorded_at <= cutoff else [],
        "QuotaPlan": [r for r in b.plans if r["RecordedAt"] <= cutoff],
        "QuotaAssignment": [r for r in b.assignments if r["RecordedAt"] <= cutoff],
    }


def write_quota_files(
    out: Path, dates: list[date], plan_date: date, b: QuotaBuild
) -> None:
    """The quota objects in the plan file of every extract on or after the plan date, beside the
    plan lines (the plan file's manifest is rewritten to list them)."""
    from ..contract.manifest import build_manifest, write_manifest
    from .records import extract_folder

    for when in dates:
        if when < plan_date:
            continue
        folder = extract_folder(out, when) / "plan_file"
        folder.mkdir(parents=True, exist_ok=True)
        for name, rows in quota_rows(b, when).items():
            (folder / f"{name}.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows)
            )
        stamp = datetime(when.year, when.month, when.day, 23, tzinfo=UTC)
        write_manifest(folder, build_manifest(folder, "plan_file", stamp))


def quota_diagnostics(b: QuotaBuild) -> dict:
    """A generation diagnostic: the hires inside the quota window that match no seat (they carry
    no quota), as a count and their ids."""
    return {"unmatched_hires": {"count": len(b.unmatched), "ids": sorted(b.unmatched)}}


def plan_year_quarters(plan_date: date) -> tuple[Quarter, ...]:
    """The four fiscal quarters of the plan's year (the fiscal year starts February 1; the plan
    covers the one that starts after the plan date, as the plan writer does)."""
    this_fy = plan_date.year if plan_date.month >= 2 else plan_date.year - 1
    plan_fy = this_fy + 1
    months = month_firsts(date(plan_fy, 2, 1), 15)
    return tuple(
        Quarter(
            f"FY{plan_fy % 100:02d}-Q{k + 1}",
            months[3 * k],
            months[3 * k + 3] - timedelta(days=1),
        )
        for k in range(4)
    )


def segment_quarter_targets(
    lines: list[dict], quarters: tuple[Quarter, ...]
) -> dict[tuple[str, str], int]:
    """Cents by (segment, quarter label): the plan's `bookings` target lines of each segment's
    months, summed by quarter. Other roles, metrics and lanes are not targets and are ignored."""
    lane = {lane_key({"segment": s}): s for s in SEGMENTS}
    out: dict[tuple[str, str], int] = {}
    for x in lines:
        if x["metric"] != "bookings" or x["role"] != "target" or x["lane"] not in lane:
            continue
        month = date.fromisoformat(x["period"])
        for q in quarters:
            if q.first <= month <= q.last:
                key = (lane[x["lane"]], q.label)
                out[key] = out.get(key, 0) + int(x["value"])
    return out


def quotas_from_plan(
    company: Company, lines: list[dict], added: list[dict]
) -> QuotaBuild:
    """The company's quotas from its frozen plan (its lines and its added requisitions)."""
    plan_date = company.params.plan_date
    quarters = plan_year_quarters(plan_date)
    return build_quotas(
        company.sim.people,
        company.params,
        plan_date,
        quarters,
        segment_quarter_targets(lines, quarters),
        added,
        draw_over_assignment(company.params.sales_org, Streams(company.seed)),
    )
