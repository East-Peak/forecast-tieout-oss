"""The raw record schemas: the interface between the generator and the evidence loader.

One JSON Lines file per object, named `<Object>.jsonl`. Salesforce and HubSpot
objects use the vendor's standard API field names where a standard field exists.
Custom Salesforce fields end in `__c` and each is listed in CUSTOM_FIELDS_NOTE.
"""

from .schema import Field as F
from .schema import ObjectSchema

SALESFORCE, HUBSPOT, PEOPLE, SPEND, PLAN = (
    "salesforce",
    "hubspot",
    "people_system",
    "spend_sheet",
    "plan_file",
)

STAGES_NOTE = (
    "StageName is an open string; the catalog maps it. Closed stages are "
    "Closed Won and Closed Lost, which set IsClosed (and IsWon for Closed Won)."
)
CUSTOM_FIELDS_NOTE = {
    "Opportunity.Sourcing_User__c": "User.Id of the person who sourced the deal (BDR or self-sourcing AE); null when marketing sourced it. Distinct from OwnerId, who books it.",
    "Lead.Sales_Offered_Date__c": "Date the lead was offered to sales. Every new value, tracked in LeadHistory, starts a demand episode (key lead_id, offer_seq). Marketing and outbound (BDR) demand both use it; no MQL is required.",
    "Lead.MQL_Date__c": "Optional. Date the lead became marketing qualified; links a marketing episode to its MQL. Outbound demand has none.",
    "Lead.Disposition__c": "What sales did with the current offer: Admitted, Rejected, Expired; null while open. Changes after an offer and before the next offer are that episode's outcome; a reset to null on re-offer is not an outcome.",
    "Lead.Disposition_Reason__c": "Why: for Rejected a fit reason (not_a_fit), for Expired a capacity reason (no_capacity); null when open.",
    "Lead.Tier__c": "Tier of the prospective account at lead time (Tier 1, Tier 2, Tier 3); the catalog maps tier to segment.",
    "Account.Tier__c": "Account tier (Tier 1, Tier 2, Tier 3); the catalog maps tier to segment. Carries no field history in the fixture estate.",
}

ID = "Salesforce record id (opaque string)"


def _sf(name, key, fields, doc):
    return ObjectSchema(name, SALESFORCE, key, tuple(fields), doc)


_OBJECTS = [
    _sf(
        "Opportunity",
        ("Id",),
        [
            F("Id", "id", ID),
            F("AccountId", "id", "Account the deal belongs to", ref="Account"),
            F("OwnerId", "id", "User who owns and books the deal", ref="User"),
            F("CreatedById", "id", "User who created the record", ref="User"),
            F(
                "Sourcing_User__c",
                "id",
                "Sourcing person (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
                ref="User",
            ),
            F(
                "CampaignId",
                "id",
                "Primary campaign source",
                nullable=True,
                ref="Campaign",
            ),
            F(
                "LeadSource",
                "string",
                "Standard lead source picklist value",
                nullable=True,
            ),
            F(
                "Type",
                "string",
                "New Business, Renewal or Expansion; only New Business counts toward bookings",
                choices=("New Business", "Renewal", "Expansion"),
            ),
            F("StageName", "string", "Current stage. " + STAGES_NOTE),
            F(
                "Amount",
                "dollars",
                "Deal amount in dollars; the bookings_amount field of the catalog",
                nullable=True,
            ),
            F(
                "CloseDate",
                "date",
                "Effective close date: expected while open, actual once closed",
            ),
            F("IsClosed", "bool", "True when StageName is a closed stage"),
            F("IsWon", "bool", "True when StageName is Closed Won"),
            F("CreatedDate", "datetime", "When the record was created"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A deal. Bookings are Amount of New Business opportunities with IsWon, by CloseDate.",
    ),
    _sf(
        "Contract",
        ("Id",),
        [
            F("Id", "id", ID),
            F("AccountId", "id", "Customer account", ref="Account"),
            F("Start", "date", "First day of the term"),
            F(
                "Boundary",
                "date",
                "Day after the last day of the term: the term is [Start, Boundary) and a renewal starts on the Boundary; the displayed end date is Boundary - 1 day",
            ),
            F("Term_Months", "int", "Length of the term in months (12: annual terms)"),
            F(
                "Prior_Contract",
                "id",
                "The contract this one renews; null for a customer's first contract",
                nullable=True,
                ref="Contract",
            ),
            F(
                "Originating_Opportunity",
                "id",
                "The won opportunity that started this contract (new business or renewal)",
                ref="Opportunity",
            ),
            F(
                "CreatedDate",
                "datetime",
                "When the contract was recorded: when its opportunity's win was entered",
            ),
        ],
        "One annual term of a customer's subscription. Absent from an estate means contracts are unavailable, never that there are none.",
    ),
    _sf(
        "Subscription",
        ("Id", "Version"),
        [
            F("Id", "id", ID),
            F(
                "Version",
                "int",
                "1 for the subscription as first recorded; a correction of its new-business amount records the next version (a correction, not expansion or contraction)",
            ),
            F("ContractId", "id", "Contract whose term it belongs to", ref="Contract"),
            F("AccountId", "id", "Customer account", ref="Account"),
            F("Quantity", "int", "Seats"),
            F(
                "Annual_Value",
                "cents",
                "Annual recurring value in integer cents, authoritative; the unit price is Annual_Value / Quantity",
            ),
            F("Start", "date", "First day the seats are in force"),
            F(
                "Boundary",
                "date",
                "Day the seats expire: the contract's Boundary (co-termed)",
            ),
            F(
                "Opportunity_Line",
                "id",
                "The opportunity line that sold these seats",
                ref="OpportunityLineItem",
            ),
            F("RecordedDate", "datetime", "When this version was recorded"),
        ],
        "A component of a contract: seats in force over [Start, Boundary). Every version recorded by the extract is listed.",
    ),
    _sf(
        "OpportunityLineItem",
        ("Id",),
        [
            F("Id", "id", ID),
            F("OpportunityId", "id", "The won opportunity", ref="Opportunity"),
            F(
                "Movement",
                "string",
                "What the line sells, exclusively: new (a first contract), renewal (seats retained at a boundary) or expansion (seats added, mid-term or at a renewal)",
                choices=("new", "renewal", "expansion"),
            ),
            F("Quantity", "int", "Seats"),
            F("Annual_Value", "cents", "Annual value of the seats in integer cents"),
            F(
                "Booking_Amount",
                "cents",
                "Booked cents: the annual value, prorated by days active over term days for a co-termed upsell. The opportunity's Amount is the sum of its lines' Booking_Amount",
            ),
            F("Start", "date", "First day the seats are in force"),
            F("Boundary", "date", "Day the seats expire"),
            F(
                "CreatedDate",
                "datetime",
                "When the line was recorded (the win was entered)",
            ),
            F(
                "SystemModstamp",
                "datetime",
                "Last change: a corrected new-business amount restates the line",
            ),
        ],
        "A line of a won opportunity. Open and lost opportunities have no lines; contraction and churn are never lines.",
    ),
    _sf(
        "OpportunityHistory",
        ("Id",),
        [
            F("Id", "id", ID),
            F("OpportunityId", "id", "Deal this row belongs to", ref="Opportunity"),
            F("StageName", "string", "Stage after the change"),
            F("Amount", "dollars", "Amount after the change", nullable=True),
            F("CloseDate", "date", "CloseDate after the change"),
            F(
                "CreatedDate",
                "datetime",
                "System time of the change: the row's knowledge time",
            ),
        ],
        "A full image of StageName, Amount and CloseDate written whenever any of the three changes. Source for those three fields.",
    ),
    _sf(
        "OpportunityFieldHistory",
        ("Id",),
        [
            F("Id", "id", ID),
            F("OpportunityId", "id", "Deal this row belongs to", ref="Opportunity"),
            F("Field", "string", "API name of the changed field (for example OwnerId)"),
            F("OldValue", "string", "Prior value as text", nullable=True),
            F("NewValue", "string", "New value as text", nullable=True),
            F(
                "CreatedDate",
                "datetime",
                "System time of the change: the row's knowledge time",
            ),
            F("CreatedById", "id", "User who made the change", ref="User"),
        ],
        "One row per tracked-field change, for fields OpportunityHistory does not carry.",
    ),
    _sf(
        "Lead",
        ("Id",),
        [
            F("Id", "id", ID),
            F("OwnerId", "id", "User working the lead", ref="User"),
            F("CreatedById", "id", "User who created the record", ref="User"),
            F(
                "LeadSource",
                "string",
                "Standard lead source picklist value",
                nullable=True,
            ),
            F(
                "Tier__c",
                "string",
                "Prospective account tier (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
            ),
            F(
                "Sales_Offered_Date__c",
                "date",
                "Date of the latest offer to sales; each new Sales_Offered_Date__c value in LeadHistory starts an episode (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
            ),
            F(
                "MQL_Date__c",
                "date",
                "Optional MQL date (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
            ),
            F(
                "Disposition__c",
                "string",
                "Outcome of offered demand (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
                choices=("Admitted", "Rejected", "Expired"),
            ),
            F(
                "Disposition_Reason__c",
                "string",
                "Reason for the disposition (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
            ),
            F(
                "IsConverted",
                "bool",
                "True once converted to an account and opportunity",
            ),
            F("ConvertedDate", "date", "Conversion date", nullable=True),
            F(
                "ConvertedOpportunityId",
                "id",
                "Opportunity created by conversion",
                nullable=True,
                ref="Opportunity",
            ),
            F(
                "ConvertedAccountId",
                "id",
                "Account created or matched by conversion",
                nullable=True,
                ref="Account",
            ),
            F("CreatedDate", "datetime", "When the record was created"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A prospect. Each offer to sales (Sales_Offered_Date__c) is a demand episode; MQL_Date__c is optional.",
    ),
    _sf(
        "LeadHistory",
        ("Id",),
        [
            F("Id", "id", ID),
            F("LeadId", "id", "Lead this row belongs to", ref="Lead"),
            F(
                "Field",
                "string",
                "API name of the changed field (Sales_Offered_Date__c, MQL_Date__c, Disposition__c, Disposition_Reason__c, OwnerId)",
            ),
            F("OldValue", "string", "Prior value as text", nullable=True),
            F("NewValue", "string", "New value as text", nullable=True),
            F(
                "CreatedDate",
                "datetime",
                "System time of the change: the row's knowledge time",
            ),
            F("CreatedById", "id", "User who made the change", ref="User"),
        ],
        "One row per tracked-field change on a lead.",
    ),
    _sf(
        "Account",
        ("Id",),
        [
            F("Id", "id", ID),
            F("Name", "string", "Account name"),
            F(
                "Tier__c",
                "string",
                "Account tier (see CUSTOM_FIELDS_NOTE)",
                nullable=True,
            ),
            F(
                "BillingCountry",
                "string",
                "Country as the vendor defines it: free text, a name or a code, whatever the user typed; the catalog maps it to region",
                nullable=True,
            ),
            F(
                "BillingCountryCode",
                "string",
                "Optional standardized country code where the org has one",
                nullable=True,
            ),
            F("CreatedDate", "datetime", "When the record was created"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A customer or prospect company.",
    ),
    _sf(
        "Campaign",
        ("Id",),
        [
            F("Id", "id", ID),
            F("Name", "string", "Campaign name"),
            F(
                "Type",
                "string",
                "Program type (for example Paid Search, Trade Show); the catalog maps type to source",
            ),
            F("StartDate", "date", "First day", nullable=True),
            F("EndDate", "date", "Last day", nullable=True),
            F("IsActive", "bool", "Whether the campaign is active"),
            F("CreatedDate", "datetime", "When the record was created"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A marketing program. Spend is a separate object.",
    ),
    _sf(
        "CampaignMember",
        ("Id",),
        [
            F("Id", "id", ID),
            F("CampaignId", "id", "Campaign", ref="Campaign"),
            F(
                "LeadId",
                "id",
                "Lead touched (contacts are out of scope in this build)",
                ref="Lead",
            ),
            F("Status", "string", "Member status (for example Sent, Responded)"),
            F("FirstRespondedDate", "date", "First response", nullable=True),
            F("CreatedDate", "datetime", "When the touch was recorded"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A touch: one lead in one campaign.",
    ),
    _sf(
        "User",
        ("Id",),
        [
            F("Id", "id", ID),
            F("Name", "string", "Full name"),
            F("Email", "string", "Work email; the declared key to the people system"),
            F("Title", "string", "Job title", nullable=True),
            F("IsActive", "bool", "Whether the user can log in"),
            F("CreatedDate", "datetime", "When the record was created"),
            F("SystemModstamp", "datetime", "Last system modification of any field"),
        ],
        "A Salesforce user.",
    ),
    ObjectSchema(
        "contacts",
        HUBSPOT,
        ("hs_object_id",),
        (
            F("hs_object_id", "id", "HubSpot record id"),
            F("email", "string", "Contact email", nullable=True),
            F(
                "lifecyclestage",
                "string",
                "Current lifecycle stage (lead, marketingqualifiedlead, ...)",
                nullable=True,
            ),
            F("createdate", "datetime", "When the contact was created"),
            F(
                "hs_lifecyclestage_marketingqualifiedlead_date",
                "datetime",
                "When the contact reached MQL",
                nullable=True,
            ),
            F("lastmodifieddate", "datetime", "Last modification"),
            F(
                "salesforce_lead_id",
                "id",
                "Declared link to Lead.Id; null when unlinked",
                nullable=True,
                ref="Lead",
            ),
        ),
        "Contact lifecycle only. HubSpot contributes no counts of leads or deals.",
    ),
    ObjectSchema(
        "deals",
        HUBSPOT,
        ("hs_object_id",),
        (
            F("hs_object_id", "id", "HubSpot record id"),
            F("dealname", "string", "Deal name"),
            F("dealstage", "string", "Stage id", nullable=True),
            F("amount", "dollars", "Amount in dollars", nullable=True),
            F("closedate", "datetime", "Close date", nullable=True),
            F("createdate", "datetime", "When the deal was created"),
            F("hs_lastmodifieddate", "datetime", "Last modification"),
            F(
                "salesforce_opportunity_id",
                "id",
                "Declared link to Opportunity.Id; linked deals are mirrors and never counted",
                nullable=True,
                ref="Opportunity",
            ),
        ),
        "A HubSpot deal. Mirrors of Salesforce opportunities are linked, never counted.",
    ),
    ObjectSchema(
        "people",
        PEOPLE,
        ("person_id",),
        (
            F("person_id", "id", "People-system id"),
            F("name", "string", "Full name"),
            F("email", "string", "Work email; matches User.Email (the declared key)"),
            F(
                "role",
                "string",
                "Function",
                choices=("AE", "BDR", "Marketing", "Manager"),
            ),
            F("team", "string", "Team name; AE teams are the carrying-capacity pools"),
            F(
                "segment",
                "string",
                "Segment coverage, when the role has one",
                nullable=True,
            ),
            F("region", "string", "Region coverage", nullable=True),
            F("start_date", "date", "First day"),
            F("end_date", "date", "Last day; null while employed", nullable=True),
        ),
        "A roster entry. The source of heads, tenure (ramp) and attrition.",
    ),
    ObjectSchema(
        "requisitions",
        PEOPLE,
        ("req_id",),
        (
            F("req_id", "id", "Requisition id"),
            F("team", "string", "Team the hire joins"),
            F(
                "role",
                "string",
                "Function",
                choices=("AE", "BDR", "Marketing", "Manager"),
            ),
            F(
                "planned_start",
                "date",
                "Planned start date (slip is actual start minus this)",
            ),
            F(
                "status",
                "string",
                "open, filled or cancelled",
                choices=("open", "filled", "cancelled"),
            ),
            F(
                "person_id",
                "id",
                "Person hired, once filled",
                nullable=True,
                ref="people",
            ),
            F("opened_date", "date", "When the requisition opened"),
            F("closed_date", "date", "When it filled or was cancelled", nullable=True),
        ),
        "A hiring requisition.",
    ),
    ObjectSchema(
        "spend",
        SPEND,
        ("spend_id",),
        (
            F("spend_id", "id", "Spend row id"),
            F("campaign_id", "id", "Campaign the spend funds", ref="Campaign"),
            F("month", "date", "First day of the month"),
            F("amount_cents", "cents", "Program spend for the month in integer cents"),
        ),
        "Monthly program spend by campaign.",
    ),
    ObjectSchema(
        "plan_lines",
        PLAN,
        ("plan_version", "metric", "lane", "period", "role"),
        (
            F("plan_version", "string", "Frozen plan version, for example FY25-v1"),
            F("metric", "string", "Catalog metric id"),
            F(
                "lane",
                "string",
                "Lane key: dimension=member pairs sorted by dimension and joined by ';', or * for all",
            ),
            F("period", "date", "First day of the month the value is for"),
            F("value", "number", "Stated value in the metric's unit (cents for money)"),
            F(
                "unit",
                "string",
                "cents, count, ratio or days",
                choices=("cents", "count", "ratio", "days"),
            ),
            F(
                "role",
                "string",
                "input drives evaluation, target is what was promised, check is compared but never used",
                choices=("input", "target", "check"),
            ),
            F("author", "string", "Who stated the line"),
            F("recorded_at", "datetime", "When the line was stated"),
        ),
        "One stated plan line.",
    ),
    ObjectSchema(
        "PersonManager",
        PEOPLE,
        ("PersonId",),
        (
            F(
                "PersonId",
                "id",
                "people.person_id of a sales employee (AE or BDR), or the id of a manager (MGR-...) who is not a row of the people object",
            ),
            F("Name", "string", "Full name"),
            F(
                "Role",
                "string",
                "AE or BDR (as in the people object), or Sales Manager or Sales Leader, who hold no capacity",
                choices=("AE", "BDR", "Sales Manager", "Sales Leader"),
            ),
            F(
                "ManagerId",
                "id",
                "PersonId of the manager this person reports to; null means no manager (the sales leader), not that the line is unknown",
                nullable=True,
                ref="PersonManager",
            ),
            F(
                "StartDate",
                "date",
                "First day this person is in the reporting line; a manager's is before every report's",
            ),
        ),
        "The sales reporting line, static labels for the whole history: every AE and BDR has a manager, managers report to the sales leader. "
        "Managers hold no capacity, never own or source deals and are not roster roles of the forecast. "
        "Marketing and customer success are not covered (no row). Absent from an estate means reporting lines are unavailable.",
    ),
    _sf(
        "AccountIndustry",
        ("Id",),
        [
            F("Id", "id", "Industry record id"),
            F("AccountId", "id", "Account the industry belongs to", ref="Account"),
            F(
                "Industry",
                "string",
                "One of eight synthetic industries, fixed once per account when it is created",
                choices=(
                    "Software",
                    "Manufacturing",
                    "Logistics",
                    "Healthcare",
                    "Retail",
                    "Financial Services",
                    "Education",
                    "Professional Services",
                ),
            ),
            F("CreatedDate", "datetime", "When the account was created"),
        ],
        "The industry of an account, fixed at inception from its segment alone and never changed. Any difference between industries in the data is a mix effect "
        "(industries are spread unevenly over segments), not an industry effect. Absent from an estate means industry is unavailable.",
    ),
    _sf(
        "OpportunityLossReason",
        ("Id",),
        [
            F("Id", "id", "Loss episode record id"),
            F("OpportunityId", "id", "The lost opportunity", ref="Opportunity"),
            F(
                "Episode",
                "int",
                "1 for the first loss of the opportunity; a reopened deal that is lost again starts episode 2",
            ),
            F(
                "Reason",
                "string",
                "The recorded reason; null means the field is supported but was not filled in",
                nullable=True,
                choices=(
                    "Price",
                    "Competitor",
                    "No decision",
                    "Timing",
                    "Missing capability",
                    "Went dark",
                ),
            ),
            F("CreatedDate", "datetime", "When the loss was recorded"),
        ],
        "The recorded reason of a new-business loss, one row per loss episode while the opportunity is closed lost. It is a recorded reason, not the simulated cause "
        "of the loss. A correction of the close keeps the row; a reopening clears it (the row is gone); a later loss draws a new one. "
        "Absent from an estate means loss reasons are unavailable.",
    ),
    _sf(
        "OpportunityForecastCategory",
        ("Id",),
        [
            F("Id", "id", "Forecast category record id"),
            F("OpportunityId", "id", "The new-business opportunity", ref="Opportunity"),
            F(
                "Category",
                "string",
                "The deal's category now, replayed from its history; never null",
                choices=("Pipeline", "Best Case", "Commit", "Closed", "Omitted"),
            ),
            F(
                "SetDate",
                "datetime",
                "Timestamp of the latest category-setting event (the image that caused it)",
            ),
        ],
        "Exclusive synthetic category buckets: each new-business opportunity is in exactly one, from its first image. Closed Won is Closed and Closed Lost is Omitted. "
        "Group them by the CRM close date as known at the cutoff, for a fiscal quarter with stated dates; deleted deals are excluded as of their deletion. "
        "They represent no manager adjustment and no rep-submitted forecast number: by construction the categories follow stage, age, pushes and habit "
        "(the owner's persistent early, neutral or late habit), never the eventual outcome. Renewals and expansions have none. "
        "Absent from an estate means forecast categories are unavailable.",
    ),
    _sf(
        "OpportunityForecastCategoryHistory",
        ("Id",),
        [
            F("Id", "id", "Category change record id"),
            F("OpportunityId", "id", "The new-business opportunity", ref="Opportunity"),
            F(
                "OldValue",
                "string",
                "The previous category; null on a deal's first row, which is its initialization",
                nullable=True,
                choices=("Pipeline", "Best Case", "Commit", "Closed", "Omitted"),
            ),
            F(
                "NewValue",
                "string",
                "The category set",
                choices=("Pipeline", "Best Case", "Commit", "Closed", "Omitted"),
            ),
            F(
                "CreatedDate",
                "datetime",
                "Timestamp of the opportunity image that caused the change: the row's knowledge time; no other event times exist",
            ),
        ],
        "One row per category change of a new-business opportunity, the first being its initialization, so the history alone is a replay of every deal, "
        "including one whose category never changes. An owner change without an image (a handoff) creates no row. Absent from an estate means forecast categories are unavailable.",
    ),
    ObjectSchema(
        "QuotaSeat",
        PLAN,
        ("SeatId",),
        (
            F("SeatId", "id", "Seat id, in the quota namespace (QS-...)"),
            F(
                "Segment",
                "string",
                "Segment the seat sells in",
                choices=("SMB", "Mid-Market", "Enterprise"),
            ),
            F(
                "Team",
                "string",
                "AE team of the seat; it gives a vacant seat a manager for rollups (join PersonManager through the team's manager)",
            ),
            F(
                "Source",
                "string",
                "Why the seat exists on the plan date: an employee that day, a requisition open that day, or a hire the plan added",
                choices=("employee", "requisition", "plan_added"),
            ),
            F(
                "SourceKey",
                "string",
                "The person id of the employee, the requisition id, or the plan's added-hire key (PLAN-AE-<segment>)",
            ),
            F(
                "PlannedStart",
                "date",
                "The exact planned start date; the plan date for an employee",
            ),
        ),
        "The AE seat ledger of the plan date, for quotas: the employees that day, the requisitions open that day and the hires the plan added, each with its source key "
        "and planned start. It is never inferred from the finished roster or from monthly headcount differences, and a person who left on or before the plan date or a requisition opened later is not in it (an employee at the plan date who departs afterward is in it). "
        "AE seats only: BDRs have no quota. Absent from an estate means quotas are unavailable.",
    ),
    ObjectSchema(
        "QuotaPlan",
        PLAN,
        ("Id",),
        (
            F("Id", "id", "Segment-quarter plan id (QP-...)"),
            F(
                "Segment",
                "string",
                "Segment",
                choices=("SMB", "Mid-Market", "Enterprise"),
            ),
            F(
                "FiscalQuarter",
                "string",
                "Fiscal quarter, for example FY25-Q1 (the fiscal year starts February 1)",
            ),
            F(
                "PlanTargetCents",
                "cents",
                "The plan's new-business bookings target of the segment for the quarter",
            ),
            F(
                "OverAssignmentPct",
                "int",
                "Whole percent by which quotas are over-assigned beyond the target; one synthetic assumption per company, drawn between 10 and 30. It is a synthetic assumption, not a measurement",
            ),
            F(
                "RampSchedule",
                "string",
                "The quota ramp by tenure day from the seat-holder's start: days 1-30 at 0 percent, 31-90 at 50, after that 100. A synthetic assumption",
            ),
            F(
                "BaseQuotaCents",
                "cents",
                "Quota of a fully ramped seat for the quarter, frozen at the plan date and rounded to $5,000; null means no seat had any weight, so there is no base quota",
                nullable=True,
            ),
            F(
                "AssignedTotalCents",
                "cents",
                "Sum of PlannedQuotaCents of revision 1 of the segment's seats for the quarter (the team obligation, constant in the plan year), reported beside the target and not forced to equal it",
            ),
            F("RecordedAt", "datetime", "The plan date"),
        ),
        "The plan-date allocation of a segment's quarterly target to seats: base quota = target x (1 + over-assignment) / weighted seat-quarters, "
        "where a seat's weight is its quota-ramp-weighted days over the quarter's days. This weight is the extension's own and independent of the plan's ramped-heads figure. "
        "The assigned total is reported beside the target, not forced to it. Absent from an estate means quotas are unavailable.",
    ),
    ObjectSchema(
        "QuotaAssignment",
        PLAN,
        ("Id",),
        (
            F("Id", "id", "One interval of one revision of one seat-quarter (QA-...)"),
            F("SeatId", "id", "The seat", ref="QuotaSeat"),
            F("FiscalQuarter", "string", "Fiscal quarter, for example FY25-Q1"),
            F(
                "Revision",
                "int",
                "1 on the plan date; each later revision replaces the schedule of this seat-quarter whole",
            ),
            F(
                "RecordedAt",
                "datetime",
                "When the revision became known: the plan date, a hire's start day, a departure's last day",
            ),
            F(
                "PersonId",
                "id",
                "people.person_id of the holder; null means the seat is vacant in this interval",
                nullable=True,
                ref="people",
            ),
            F("EffectiveFrom", "date", "First day of the interval"),
            F("EffectiveTo", "date", "Last day of the interval (inclusive)"),
            F(
                "PlannedQuotaCents",
                "cents",
                "The seat's frozen plan-date allocation over the interval's days, whole cents; the sum over a seat-quarter is the same in every revision. Team obligation = the sum of this",
            ),
            F(
                "HolderQuotaCents",
                "cents",
                "The holder's own quota under the tenure ramp from their start; zero when the seat has no holder. Individual obligation = the sum of this",
            ),
            F(
                "UnstaffedQuotaCents",
                "cents",
                "The planned amount when the seat has no holder in the interval; else zero",
            ),
            F(
                "RampGapCents",
                "cents",
                "Planned minus holder when the seat is occupied and the difference is positive (a holder still ramping, or hired later than planned)",
            ),
            F(
                "ExcessAssignedCents",
                "cents",
                "Holder minus planned when positive (for example a holder who started earlier than planned)",
            ),
            F(
                "PlannedRampPct",
                "int",
                "Whole percent of a full quota the plan allocated for these days (the plan-date holder's or the planned start's ramp)",
            ),
            F(
                "HolderRampPct",
                "int",
                "Whole percent of a full quota the holder carries under the tenure ramp; zero with no holder",
            ),
            F(
                "Basis",
                "string",
                "full: one holder holds every day of the quarter at 100 percent (whatever the planned percent does); ramping: the holder is below 100 percent in this interval; prorated: the holder is at 100 percent in this interval but does not hold every day of the quarter at 100 percent; vacant: no holder",
                choices=("full", "ramping", "prorated", "vacant"),
            ),
        ),
        "Quota assignments as revisions. A revision is the complete interval schedule of one seat for one quarter and replaces the earlier revision whole. "
        "To read quota at a cutoff, take for each seat-quarter the latest revision recorded at or before the cutoff and sum its intervals; earlier revisions stay, so revision 1 (as planned) and the latest known (as carried) are both readable. "
        "An extract holds only revisions recorded by its date: a departure is invisible in every row recorded before its last day. "
        "Exact identity on every row, in cents: PlannedQuotaCents = HolderQuotaCents + UnstaffedQuotaCents + RampGapCents - ExcessAssignedCents. "
        "Quota stays on the seat: a seat's plan-date allocation (its planned start, planned ramp and base rate) is frozen for the plan year, so the planned cents of a seat-quarter are the same in every revision and the team obligation (the sum of planned) is constant in the year. Later revisions only repartition the days by who holds the seat; "
        "unstaffed quota is planned allocation with no holder as known at the recording moment, whatever the reason, ramp gap is the cost of hiring later or slower than planned, and the individual obligation is the sum of holder quota. "
        "Synthetic policies: the planned quota of a seat is zero before its planned start (an early holder carries positive holder quota then); a departure is recorded on the last employed day and the seat is unstaffed from the next day through the end of the plan year until a backfill is matched to its predecessor's seat on the backfill's start day, when the holder's ramp restarts; before that the incumbent runs through. "
        "The quota ramp and the simulation's productivity ramps are different stated policies, with no calibration claimed. Promotion is not modeled. "
        "A hire that matches no seat has no quota. Absent from an estate means quotas are unavailable.",
    ),
]

SCHEMAS = {s.name: s for s in _OBJECTS}
# The contract layer's objects. An estate that does not extract them (an older estate, another
# adapter) has contracts unavailable, never zero: no file and no manifest entry.
CONTRACT_LAYER = ("Contract", "Subscription", "OpportunityLineItem")
# The sales-org extension objects (reporting line, industry, loss reasons): separate objects so
# that no existing object gains a field or a row; an estate without them has them unavailable.
SALES_ORG = (
    "PersonManager",
    "AccountIndustry",
    "OpportunityLossReason",
    "QuotaSeat",
    "QuotaPlan",
    "QuotaAssignment",
)
# The forecast-category extension's objects (gate 2): likewise separate, likewise unavailable when absent.
FORECAST_CATEGORY = (
    "OpportunityForecastCategory",
    "OpportunityForecastCategoryHistory",
)
SYSTEMS: dict[str, tuple[str, ...]] = {}
for _s in _OBJECTS:
    SYSTEMS[_s.system] = (*SYSTEMS.get(_s.system, ()), _s.name)
