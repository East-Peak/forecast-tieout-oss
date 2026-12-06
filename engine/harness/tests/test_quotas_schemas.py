"""The quota objects as schemas: separate objects of the plan file, never new columns or rows."""

from engine.harness.contract.schemas import SALES_ORG, SCHEMAS, SYSTEMS

QUOTA_OBJECTS = ("QuotaSeat", "QuotaPlan", "QuotaAssignment")


def test_the_quota_objects_are_separate_objects_of_the_plan_file_and_in_the_extension_set():
    assert set(QUOTA_OBJECTS) <= set(SALES_ORG) and set(QUOTA_OBJECTS) <= set(SCHEMAS)
    assert set(QUOTA_OBJECTS) <= set(SYSTEMS["plan_file"])
    assert (
        SYSTEMS["plan_file"][0] == "plan_lines"
    )  # nothing was added to the plan lines


def test_the_plan_lines_object_is_unchanged():
    assert [f.name for f in SCHEMAS["plan_lines"].fields] == [
        "plan_version", "metric", "lane", "period", "value", "unit", "role", "author", "recorded_at",
    ]  # fmt: skip


def test_quota_seat_fields_and_its_meaning():
    s = SCHEMAS["QuotaSeat"]
    assert s.key == ("SeatId",)
    assert [f.name for f in s.fields] == [
        "SeatId", "Segment", "Team", "Source", "SourceKey", "PlannedStart",
    ]  # fmt: skip
    assert s.field("Source").choices == ("employee", "requisition", "plan_added")
    assert "plan date" in s.doc and "never inferred" in s.doc
    assert "manager" in s.field("Team").doc


def test_quota_plan_fields_null_meaning_and_stated_assumptions():
    s = SCHEMAS["QuotaPlan"]
    assert [f.name for f in s.fields] == [
        "Id", "Segment", "FiscalQuarter", "PlanTargetCents", "OverAssignmentPct",
        "RampSchedule", "BaseQuotaCents", "AssignedTotalCents", "RecordedAt",
    ]  # fmt: skip
    assert (
        s.field("BaseQuotaCents").nullable
        and "no base quota" in s.field("BaseQuotaCents").doc
    )
    assert (
        s.field("PlanTargetCents").type == s.field("AssignedTotalCents").type == "cents"
    )
    assert "synthetic assumption" in s.field("OverAssignmentPct").doc
    assert "not forced" in s.doc


def test_quota_assignment_fields_revision_rule_and_null_meaning():
    s = SCHEMAS["QuotaAssignment"]
    assert [f.name for f in s.fields] == [
        "Id", "SeatId", "FiscalQuarter", "Revision", "RecordedAt", "PersonId",
        "EffectiveFrom", "EffectiveTo", "PlannedQuotaCents", "HolderQuotaCents",
        "UnstaffedQuotaCents", "RampGapCents", "ExcessAssignedCents",
        "PlannedRampPct", "HolderRampPct", "Basis",
    ]  # fmt: skip
    assert "QuotaCents" not in [f.name for f in s.fields]  # the single reading is gone
    assert s.field("PersonId").nullable and "vacant" in s.field("PersonId").doc
    assert s.field("SeatId").ref == "QuotaSeat"
    assert s.field("Basis").choices == ("full", "ramping", "prorated", "vacant")
    assert "latest revision recorded at or before" in s.doc
    assert "departure relief" not in s.doc and "Synthetic policies" in s.doc
    assert "frozen" in s.doc and "Promotion is not modeled" in s.doc
    assert "PlannedQuotaCents = HolderQuotaCents + UnstaffedQuotaCents" in s.doc
