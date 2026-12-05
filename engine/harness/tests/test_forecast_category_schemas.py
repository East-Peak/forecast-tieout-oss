"""The forecast-category objects as schemas: separate objects, never new columns or rows."""

from engine.harness.contract.schemas import (
    FORECAST_CATEGORY,
    SALES_ORG,
    SCHEMAS,
    SYSTEMS,
)
from engine.harness.synth.forecast_category import OPEN_VALUES
from engine.harness.synth.rng import FORECAST_CATEGORY_KEYS

VALUES = (*OPEN_VALUES, "Closed", "Omitted")


def test_the_objects_are_named_and_each_is_its_own_salesforce_object():
    assert FORECAST_CATEGORY == (
        "OpportunityForecastCategory",
        "OpportunityForecastCategoryHistory",
    )
    assert set(FORECAST_CATEGORY) <= set(SCHEMAS)
    assert set(FORECAST_CATEGORY) <= set(SYSTEMS["salesforce"])
    assert not set(FORECAST_CATEGORY) & set(SALES_ORG)


def test_no_existing_object_gained_a_field_for_it():
    for name in ("Opportunity", "OpportunityHistory", "OpportunityFieldHistory"):
        assert not any("orecast" in f.name for f in SCHEMAS[name].fields), name


def test_current_value_fields_never_null_and_honest_label():
    s = SCHEMAS["OpportunityForecastCategory"]
    assert s.key == ("Id",)
    assert [f.name for f in s.fields] == [
        "Id", "OpportunityId", "Category", "SetDate",
    ]  # fmt: skip
    assert s.field("Category").choices == VALUES
    assert not s.field("Category").nullable and not s.field("SetDate").nullable
    for words in (
        "exclusive synthetic category buckets",
        "no manager adjustment",
        "rep-submitted forecast",
        "stage, age, pushes and habit",
        "new-business",
    ):
        assert words in s.doc.lower(), words


def test_history_fields_null_meaning_and_replay_statement():
    s = SCHEMAS["OpportunityForecastCategoryHistory"]
    assert [f.name for f in s.fields] == [
        "Id", "OpportunityId", "OldValue", "NewValue", "CreatedDate",
    ]  # fmt: skip
    assert s.field("OldValue").nullable and not s.field("NewValue").nullable
    assert "initialization" in s.field("OldValue").doc
    assert s.field("NewValue").choices == VALUES
    assert "replay" in s.doc and "image" in s.doc


def test_the_stream_keys_are_new_and_distinct():
    assert FORECAST_CATEGORY_KEYS == ("fc_habit", "fc_stale")
