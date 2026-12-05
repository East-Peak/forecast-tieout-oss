"""PersonManager: a static reporting line over the people the simulation already made."""

import json
from datetime import date

from engine.harness.contract.schema import validate_lines
from engine.harness.contract.schemas import SCHEMAS
from engine.harness.synth.people import day_of
from engine.harness.synth.sales_org import person_manager_rows, reporting_line
from engine.harness.tests.sales_org_support import small_company


def sim():
    return small_company().sim


def final_rows():  # everyone, whenever they start
    return person_manager_rows(reporting_line(sim().people), date(2040, 1, 1))


def test_every_ae_and_bdr_reports_to_a_manager_and_nobody_else_is_covered():
    rows = {r["PersonId"]: r for r in final_rows()}
    for x in sim().people:
        if x.role in ("AE", "BDR"):
            assert rows[x.pid]["ManagerId"] in rows
            assert rows[x.pid]["Role"] == x.role
        else:
            assert x.pid not in rows  # marketing and customer success: no row


def test_managers_report_to_one_leader_who_has_no_manager():
    rows = {r["PersonId"]: r for r in final_rows()}
    leaders = [r for r in rows.values() if r["Role"] == "Sales Leader"]
    assert len(leaders) == 1 and leaders[0]["ManagerId"] is None
    managers = [r for r in rows.values() if r["Role"] == "Sales Manager"]
    assert managers and all(m["ManagerId"] == leaders[0]["PersonId"] for m in managers)
    teams = {x.team for x in sim().people if x.role in ("AE", "BDR")}
    assert len(managers) == len(teams)  # one per team, so AEs of a segment share one


def test_managers_hold_no_capacity_and_never_enter_the_simulation():
    pids = {x.pid for x in sim().people}
    ids = {r["PersonId"] for r in final_rows() if r["Role"].startswith("Sales ")}
    assert ids and not ids & pids
    assert all(i.startswith("MGR-") for i in ids)
    assert not ids & {x.uid for x in sim().people}
    assert all(o.owner.pid in pids for o in sim().opps)


def test_a_manager_exists_before_every_report_at_every_extract_date():
    line = reporting_line(sim().people)
    for when in (
        date(2021, 6, 1),
        date(2022, 1, 31),
        date(2022, 8, 31),
        date(2023, 3, 31),
    ):
        rows = {r["PersonId"]: r for r in person_manager_rows(line, when)}
        for r in rows.values():
            assert date.fromisoformat(r["StartDate"]) <= when
            if r["ManagerId"]:
                assert r["ManagerId"] in rows
                assert rows[r["ManagerId"]]["StartDate"] < r["StartDate"]


def test_a_person_starts_in_the_line_on_their_first_day_and_the_line_never_changes():
    early = {
        r["PersonId"]: r
        for r in person_manager_rows(reporting_line(sim().people), date(2022, 8, 31))
    }
    late = {r["PersonId"]: r for r in final_rows()}
    assert all(late[k] == v for k, v in early.items())  # static: nothing edited later
    for x in sim().people:
        if x.role in ("AE", "BDR"):
            assert late[x.pid]["StartDate"] == date.fromordinal(x.start).isoformat()
            assert (x.start <= day_of(date(2022, 8, 31))) == (x.pid in early)


def test_the_rows_validate_against_the_schema():
    lines = [__import__("json").dumps(r) for r in final_rows()]
    assert validate_lines(SCHEMAS["PersonManager"], lines) == []


def test_the_people_system_extract_carries_the_line_and_validates(tmp_path):
    from engine.harness.contract.manifest import validate_extract
    from engine.harness.synth.records import write_extracts

    folders = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])
    folder = folders[0] / "people_system"
    assert validate_extract(folder) == []
    written = [
        json.loads(x) for x in (folder / "PersonManager.jsonl").read_text().splitlines()
    ]
    assert written == person_manager_rows(
        reporting_line(sim().people), date(2022, 8, 31)
    )
    people = [json.loads(x) for x in (folder / "people.jsonl").read_text().splitlines()]
    assert {r["person_id"] for r in people} <= {
        x.pid for x in sim().people
    }  # no manager rows there


def person(pid, team, start, role="AE"):
    from types import SimpleNamespace

    return SimpleNamespace(pid=pid, name=pid, role=role, team=team, start=start)


def test_a_manager_keeps_id_and_name_whatever_other_teams_exist():
    import pytest

    full = reporting_line(sim().people)
    managers = {m.person_id: m.name for m in full if m.role == "Sales Manager"}
    assert managers == {
        "MGR-002": "Quinn Teamsby",
        "MGR-003": "Robin Lineford",
        "MGR-004": "Sasha Deskley",
        "MGR-005": "Taylor Rosterman",
    }
    # the same people with only the BDR team staffed: its manager is still MGR-005
    only_bdr = reporting_line([person("p1", "BDR", 100, "BDR")])
    assert {m.person_id for m in only_bdr if m.role == "Sales Manager"} == {"MGR-005"}
    # a team with no configured manager is an error, not a renumbering
    with pytest.raises(ValueError, match="AE-Nowhere"):
        reporting_line([person("p1", "AE-Nowhere", 100)])


def test_more_teams_than_names_is_a_clear_error_never_a_stop_iteration():
    from dataclasses import replace

    import pytest

    from engine.harness.synth.params import SalesOrgParams

    p = replace(SalesOrgParams(), managers={"A": ("MGR-002", "X")})
    assert [m.person_id for m in reporting_line([person("p", "A", 50)], p)] == [
        "MGR-001",
        "MGR-002",
        "p",
    ]
    with pytest.raises(ValueError, match="B"):
        reporting_line([person("p", "A", 50), person("q", "B", 60)], p)
