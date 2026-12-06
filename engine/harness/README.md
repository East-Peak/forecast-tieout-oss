# Forecast Tieout harness

Backend for the forecast tie-out harness. Design:
`docs/specs/2026-11-28-forecast-tieout-harness-backend-design.md` in the
private workspace. This directory is built beside the old `tieout_core` and does
not touch it.

## Packages

| Package | Owns |
|---|---|
| `contract/` | Raw record schemas (one JSON Lines file per object), the extract manifest and its validator, canonical table keys, the `Snapshot` and `DealObservations` types, and the golden fixtures. The interface every other package builds against. |
| `synth/` | The seeded generator and plan writer. Writes extracts that validate against `contract/`. |
| `evidence/` | Loads extracts into assertions and canonical tables, answers as-of queries (DuckDB). Builds a `Snapshot`. |
| `catalog/` | Catalog YAML format, validation, compilation to queries. |
| `planning/` | Estimation, forecast, solve, tie-out, bridge. Typed inputs and results, numpy only. |
| `adapters/` | Per-estate mapping files. |
| `tests/` | Cross-package tests (import rules). Each package's own tests also live here, named by package. |

## Import rules (enforced by `tests/test_import_rules.py`)

- `contract/` and `planning/` never import `duckdb`.
- `synth/` never imports `planning/` (the generator shares no code with the model).
- Dependencies: standard library, `duckdb`, `pyyaml`, `numpy`. Nothing else.

## Conventions

- All data is fabricated: fake names, `@example.com` emails.
- Measured money is integer cents. Raw Salesforce `Amount` is a JSON number in
  dollars with at most two decimals, converted once by the loader.
- Timestamps are UTC ISO 8601 with a trailing `Z`; dates are `YYYY-MM-DD`.
- American English.

## Golden fixtures (`contract/fixtures/`)

- `estate_a/`: two extracts of a tiny estate (a late amount edit, a close date
  entered in arrears, a deleted record, a field with no history), `estate.yaml`
  (field coverage), and `expected.yaml` (the answers an evidence engine must
  give in both as-of modes, with the semantic rules R1 to R8 that define them).
- `workload_b/`: the hand-computed workload (eight months, arrivals stop after July); `contract/workload.py` loads it
  as a `Snapshot`. Arithmetic is in `ARITHMETIC.md`.

## Sales-org extension objects (data dictionary)

Three objects the generator writes beside the existing ones. Each is its own object in its own id
namespace: no existing object gained a field or a row, so a source that lacks one has it
**unavailable** (no file, no manifest entry), which is different from an empty object. Everything
is synthetic and drawn after the simulation from new keyed streams (`industry`, `loss_reason`,
`loss_blank`), so no existing record or value moved; `tests/contract_layer_baseline.py` compares
every pre-existing object and ignores these three by design. The numbers behind them
(`SalesOrgParams`) are our own synthetic assumptions, not measurements.

| Object (system) | What a row is | What null means |
|---|---|---|
| `PersonManager` (people_system), key `PersonId` | One person of the sales reporting line: every AE and BDR (their `people.person_id`), one `Sales Manager` per team and one `Sales Leader` (ids `MGR-001...`, not rows of `people`). Static for the whole history: no changes over time. Built from the finished roster, so it is a historical assignment, not an active roster: join `people` for employment dates. Manager ids and names are fixed by configuration, keyed by team name. Managers hold no capacity, never own or source deals and are not roster roles. A manager starts 30 days before the first report, so a manager exists before every report. Marketing and customer success have no row. | `ManagerId` null: the person has no manager (the sales leader). It does not mean the line is unknown. |
| `AccountIndustry` (salesforce), key `Id` | The industry of an account (one of eight), drawn once when the account is created from its segment at that time and never changed. | Not nullable. Industries are spread unevenly over segments, so any difference between industries in the data is a **mix effect**, not an industry effect; nothing is tilted by outcome or by any latent. |
| `OpportunityLossReason` (salesforce), key `Id` | The **recorded reason** of a new-business loss, one row per loss episode while the opportunity is closed lost. It is what the record says, not the simulated cause. Drawn from the last open stage and the segment. A correction of the close keeps the row and the reason; a reopening clears it (the row is gone from later extracts); a second loss is episode 2 with a new draw. Renewal and expansion opportunities have none. | `Reason` null: the field is supported but was not filled in (about 15 percent of losses). |

## Forecast-category objects (data dictionary)

Two more objects in the salesforce extract, separate in the same way (no existing object gained a
field or a row; a source without them has them **unavailable**). Drawn after the simulation from
two new keyed streams (`fc_habit`, `fc_stale`); the numbers behind them
(`SalesOrgParams.forecast_category`) are our own synthetic assumptions, not measurements. New-business
opportunities only: renewals and expansions have none in this version.

| Object, key `Id` | What a row is | What null means |
|---|---|---|
| `OpportunityForecastCategory` | The deal's category now (Pipeline, Best Case, Commit, Closed or Omitted; never null) and `SetDate`, the timestamp of its latest category-setting event. One row per deal from its first image; always equal to the replay of the history. Read as **exclusive synthetic category buckets**: each open deal in exactly one bucket, grouped by the CRM close date as known at the cutoff, for a fiscal quarter with stated dates; deleted deals are excluded as of their deletion. It represents no manager adjustment and no rep-submitted forecast number. By construction the categories follow stage, age, pushes and habit, never the eventual outcome. | Nothing is null. |
| `OpportunityForecastCategoryHistory` | One row per category change, at the timestamp of the opportunity image that caused it (no other event times exist). The first row of a deal is its initialization, so the history alone replays every deal. Closed Won images set Closed and Closed Lost images set Omitted, at their own timestamp; a reopening sets a fresh open value; an owner change with no image (a handoff) creates no row. | `OldValue` null: the first row of a deal (its initialization). |

The rule at an open image uses that image and earlier ones only: stage thresholds (Best Case from
Proposal, Commit from Negotiation), shifted one stage earlier or later by the habit of the owner
at that timestamp (reconstructed from the deal's first owner and its owner changes, one draw per
person for life); one downgrade if the close date was pushed later twice or more between successive
open images (closed-image corrections do not count, reopening does not reset) or the deal is older
than twice its segment's declared cycle constant; clamped to the three open values. With a small
probability an open image after an open image keeps the previous value (a rep who did not update).

## Quota objects (data dictionary)

Three more objects of the same kind, in the `plan_file` system beside `plan_lines` (which is
unchanged), written into every extract from the plan date on. Quotas are for AE seats only; BDRs
have none, and a manager's quota is a sum on read, never stored. A source without them has quotas
**unavailable**. They are drawn from one new keyed stream (`quota_over`), so no existing record or
value moved; `tests/contract_layer_baseline.py` ignores them by design.

| Object, key | What a row is | What null means |
|---|---|---|
| `QuotaSeat`, `SeatId` | A seat of the plan date's ledger: an employee that day, a requisition open that day, or a hire the plan added, with its `SourceKey` (person id, requisition id, or `PLAN-AE-<segment>`), exact `PlannedStart` (the plan date for an employee) and `Team`, which gives a vacant seat a manager for rollups. Never inferred from the finished roster or from headcount differences; someone who left on or before the plan date, or a requisition opened later, is not in it (an employee at the plan date who departs afterward is in it). | Not nullable. |
| `QuotaPlan`, `Id` | One segment-quarter: the plan's bookings target, the over-assignment, the ramp schedule, the base quota of a fully ramped seat (frozen at the plan date, rounded to $5,000) and the assigned total of revision 1's planned cents (the team obligation), reported beside the target and not forced to equal it. Base quota = target x (1 + over-assignment) / weighted seat-quarters, where a seat's weight is its quota-ramp-weighted days over the quarter's days (the extension's own weight, independent of the plan's ramped-heads figure). | `BaseQuotaCents` null: no seat had any weight that quarter, so there is no base quota (stated, not zero). |
| `QuotaAssignment`, `Id` | One interval of one **revision** of one seat for one quarter. A revision is the whole interval schedule of that seat-quarter and replaces the earlier one. Revision 1 is recorded at the plan date; a later revision is appended on the day an event is known: a requisition hire's start, a departure's last day (the people extract shows the end date that day), a backfill's start (matched to its predecessor's seat on that day only). Earlier revisions are never altered and stay in every later extract. | `PersonId` null: the seat is vacant in that interval. |

**Reading rule.** Quota at a cutoff: for each seat-quarter take the latest revision recorded at or before the cutoff and sum its intervals (`quotas.latest_revision_rows`). Revision 1 is the plan as first recorded;
the latest known is the plan as staffed. An extract on a date holds only revisions recorded by that date,
so a departure is invisible in every row recorded before its last day.

**Quota stays on the seat.** In real organizations quota does not drop to zero when a rep
leaves: the team number stays and the manager covers and backfills. A seat's plan-date allocation
(its planned start, planned ramp and base rate) is frozen for the plan year, per day, before any
revision: later revisions only repartition the days by who holds the seat, so the planned cents of
a seat-quarter are identical in every revision (rounding never moves them). Each
`QuotaAssignment` interval carries `PlannedQuotaCents` (the frozen allocation over its dates),
`HolderQuotaCents` (the holder's own quota under the tenure ramp; zero with no holder),
`UnstaffedQuotaCents` (the planned amount when nobody holds the seat), `RampGapCents` (planned
minus holder when occupied and positive: a holder still ramping, or hired later or slower than
planned), `ExcessAssignedCents` (holder minus planned when positive, for example an earlier start
than planned), and the planned and holder ramp percentages (`PlannedRampPct`, `HolderRampPct`). On
every row, exactly in cents: planned = holder + unstaffed + ramp gap - excess assigned. There is no
single "quota" column; each reading names its field. Two readings: the **team obligation** is the
sum of planned (constant in the plan year; `quotas.planned_quota_cents`), the
**individual obligation** is the sum of holder (`quotas.holder_quota_cents`). Unstaffed quota is planned allocation with no holder as known at the cutoff, whatever the
reason (a departure not yet backfilled, or a planned vacancy awaiting a planned hire). Ramp gap is the
cost of hiring later or slower than planned.

Knowledge is unchanged: a departure is recorded at 17:00 on the last employed day, the seat is
vacant from the next day and projected so to the end of the plan year until a backfill is known; a
backfill is recorded on its start day; before a recording the incumbent runs through. The planned
amounts are visible throughout; their staffing split is not (a departure is invisible in every row
recorded before it). `quota_problems` checks the identity on every row and that each seat-quarter's
planned total in every revision equals revision 1's.

**Promotion is not modeled.** Moving a person out of an AE seat changes who sells, which would
move existing simulated data; a label that changed nothing would misstate the mechanism.

**Two ramps.** The quota ramp (tenure steps, below) and the simulation's productivity ramps are
different stated policies. Attainment during ramp reflects both; no calibration between them is claimed.

**Synthetic assumptions (ours, not measurements).** Every number in this list is a synthetic assumption of ours. The over-assignment (one whole percent per
company, drawn between 10 and 30); the quota ramp (tenure days 1 to 30 at 0 percent, 31 to 90 at 50,
after that 100; the seat-holder's own start, restarting for a backfill); the $5,000 rounding;
the staffing rules below; and zero *planned* quota before a planned start (a holder who starts early carries positive holder quota then).
A hire that matches no seat (a requisition opened after the plan
date, a backfill of someone who left before it) has no quota in this version and is counted as
unmatched, never placed in a convenient vacancy. A plan-added seat stays vacant: the simulation
hires nobody under its key. A requisition that is later cancelled stays a vacant seat with its
planned quota (no cancellation event is recorded). The unmatched hires are listed in
`truth/quota_diagnostics.json` of a generated company: a generator's diagnostic over the whole
quota window, so it names hires later than any one extract; it sits with the truth, is not evidence,
and nothing that forecasts reads it.

**Not built here.** Attainment (bookings credited at the first recorded win against carried quota as
known at a cutoff) is a definition for the later Pipeline page: no attainment measure, query or
screen exists yet. Not in this version: a manager closing deals for an empty seat, mid-year re-plans,
account redistribution as a quota event, territories, accelerators, BDR quotas, stored manager
quotas (a manager's number is a reading of `PersonManager`, not a quota object).

## Notes for the generator builder

- Emit each system's extract with `build_manifest` and check it with `validate_extract`; `extract_id` is derived from system and time.
- Write history rows only when a field changes (the first row carries all fields) and keep history append-only across extracts. A deleted record's history drops out of later extracts.
- An extracted but empty object is an empty file listed with count 0; an object not extracted has no file and no manifest entry.
- Demand: set `Lead.Sales_Offered_Date__c` for every offer (marketing and outbound alike) and track it in `LeadHistory`. A re-offer writes a new value plus resets of `Disposition__c` and `Disposition_Reason__c` to null. `MQL_Date__c` is optional. `Disposition__c` is Admitted, Rejected or Expired, null while open.
- A close date can be set in arrears and corrected later; stage transitions are observed at the history row time. Reopening is a closed-to-open stage move. Deleting a record drops it from later snapshots.
- `Account.BillingCountry` is free text (names and codes both occur); `BillingCountryCode` is optional.
- Match `User.Email` to `people.email`. Reproduce fixture B with `contract/workload.py` and `flow_check`.

## Notes for the evidence builder

- `expected.yaml` is the executable spec; read rules R1 to R8 first. The oracle in `tests/test_estate_a_fixture.py` is brute force over the raw rows, not production code.
- Two questions, never mixed: `stage_at(T)` is operational (observed transitions, effective at the row time), `open_at(T)` is commercial (known, created, not deleted, not closed by effective CloseDate, with reopening starting a new spell). Measures over closed deals restate from the latest value recorded by K (R3).
- A record is known from its earliest history row, else its first extract. Snapshot differences emit assertions only for fields with no history; history wins.
- Deletion: `_deleted` is effective and recorded at the first extract lacking the record, flagged `deletion_time_upper_bound`. Earlier existence, bookings and workload stand; the terminal outcome is `deleted` (censored, not lost).
- `Snapshot` money is int64 cents and missing cells hold 0. `flow_check` must report no violations on any Snapshot you build; cells it cannot check come back as `unavailable` with a reason. Mark demand `lower_bound` where dispositions do not reconcile. `outstanding_episodes` must reproduce `queue_end` at the last month.
- `DealObservations`: filter predictors by `*_recorded` <= the landmark; win, loss and deleted labels use the observed closing time, bookings month uses the spell's CloseDate. Lane membership is a history.

## Running

```
pip install -r engine/requirements-dev.txt
python -m pytest engine/harness/tests -n auto
ruff check engine/harness
ruff format --check engine/harness
```
