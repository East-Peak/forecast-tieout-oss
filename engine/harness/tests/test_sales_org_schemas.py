"""The sales-org extension objects as schemas: separate objects, never new columns or rows.

An estate that does not extract them has them unavailable (no file, no manifest entry); inside an
extension object a null has a stated meaning."""

from engine.harness.contract.schemas import SALES_ORG, SCHEMAS, SYSTEMS


def test_the_extension_objects_are_named_and_each_is_its_own_object():
    assert SALES_ORG == (
        "PersonManager", "AccountIndustry", "OpportunityLossReason",
        "QuotaSeat", "QuotaPlan", "QuotaAssignment",
    )  # fmt: skip
    assert set(SALES_ORG) <= set(SCHEMAS)
    assert "PersonManager" in SYSTEMS["people_system"]
    assert {"AccountIndustry", "OpportunityLossReason"} <= set(SYSTEMS["salesforce"])
    assert {"QuotaSeat", "QuotaPlan", "QuotaAssignment"} <= set(SYSTEMS["plan_file"])


def test_no_existing_object_gained_a_field():
    assert [f.name for f in SCHEMAS["Account"].fields] == [
        "Id", "Name", "Tier__c", "BillingCountry", "BillingCountryCode",
        "CreatedDate", "SystemModstamp",
    ]  # fmt: skip
    assert "Industry" not in {f.name for f in SCHEMAS["Account"].fields}
    assert "Loss_Reason__c" not in {f.name for f in SCHEMAS["Opportunity"].fields}
    assert "manager_id" not in {f.name for f in SCHEMAS["people"].fields}


def test_person_manager_fields_and_null_meaning():
    s = SCHEMAS["PersonManager"]
    assert s.key == ("PersonId",)
    assert [f.name for f in s.fields] == [
        "PersonId", "Name", "Role", "ManagerId", "StartDate",
    ]  # fmt: skip
    assert s.field("ManagerId").nullable and s.field("ManagerId").ref == "PersonManager"
    assert s.field("Role").choices == ("AE", "BDR", "Sales Manager", "Sales Leader")
    assert "no manager" in s.field("ManagerId").doc
    assert "static" in s.doc and "no capacity" in s.doc


def test_account_industry_fields_and_honest_label():
    s = SCHEMAS["AccountIndustry"]
    assert [f.name for f in s.fields] == ["Id", "AccountId", "Industry", "CreatedDate"]
    assert not s.field("Industry").nullable
    assert "mix" in s.doc and "not an industry effect" in s.doc


def test_loss_reason_fields_null_meaning_and_honest_label():
    s = SCHEMAS["OpportunityLossReason"]
    assert [f.name for f in s.fields] == [
        "Id", "OpportunityId", "Episode", "Reason", "CreatedDate",
    ]  # fmt: skip
    assert s.field("Reason").nullable
    assert "not filled in" in s.field("Reason").doc
    assert "recorded reason" in s.doc
    assert "clears" in s.doc and "reopening" in s.doc
