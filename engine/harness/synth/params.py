"""Every knob of the synthetic company, in one typed object.

`CompanyParams` is written to the truth manifest next to the extracts, so a
reader can see exactly which company produced them. All values are fabricated.
Money is in dollars here (the extracts convert to cents where the contract wants
cents). Dates are `datetime.date`; the fiscal year starts February 1 and is named
by its starting year (FY25 = 2025-02-01 to 2026-01-31).
"""

import dataclasses
from dataclasses import dataclass, field
from datetime import date
from typing import Any

SEGMENTS = ("SMB", "Mid-Market", "Enterprise")
SOURCES = (
    "Paid",
    "Events",
    "Inbound",
    "ABM",
    "Outbound",
    "SelfSourced",
    "Partner",
    "Unknown",
)
MARKETING_SOURCES = ("Paid", "Events", "Inbound", "ABM")
VARIANTS = ("demand_limited", "capacity_constrained")


@dataclass(frozen=True)
class SegmentSpec:
    """A segment, the account tier it comes from and the AE team that sells it."""

    name: str
    tier: str  # Account/Lead Tier__c value that maps to this segment
    team: str  # AE team: the pool of carrying capacity
    ceiling: int  # concurrent open deals one ramped AE can carry
    amount_median: float  # dollars; deal sizes are lognormal around it
    amount_sigma: float  # heavy tail: larger sigma, fatter tail
    cycle_days: float  # median days from creation to close


@dataclass(frozen=True)
class CampaignSpec:
    """A marketing program: spend drives MQLs with diminishing returns and seasonality.

    expected monthly MQLs = (k * (spend / 1000) ** alpha + base) * trend * season
    """

    name: str
    type: str  # Campaign.Type; the catalog maps type to source
    source: str  # Paid, Events, Inbound or ABM
    segment_mix: dict[str, float]  # share of the program's leads by segment
    spend: float  # monthly dollars at the simulation start
    k: float
    alpha: float = 0.8  # diminishing returns on spend
    base: float = 0.0  # MQLs per month that spend does not buy (organic)
    growth: float = 0.0  # base trend: yearly growth until the plateau date
    plateau: date | None = None  # growth stops here: the plateaued lane
    launch: date | None = None  # None: live from the start
    end: date | None = None  # None: still running


@dataclass(frozen=True)
class HireSpec:
    """A requisition and the hire it becomes; the start slips by `slip_days`."""

    team: str  # AE-SMB, AE-MidMarket, AE-Enterprise, BDR or Marketing
    role: str
    planned_start: date
    slip_days: int = 0
    segment: str | None = None  # coverage (BDRs target one segment)
    cancelled: bool = False


@dataclass(frozen=True)
class WinStep:
    """A step change in one lane's win probability for deals created on or after `on`."""

    segment: str
    source: str
    on: date
    before: float
    after: float


@dataclass(frozen=True)
class SpendStep:
    """Paid, Events and ABM budgets are multiplied by `factor` from `on` (an earlier step is kept)."""

    on: date
    factor: float


@dataclass(frozen=True)
class Intervention:
    """One change for a paired counterfactual; the default changes nothing.

    slip_hire:    (requisition id, extra days): that hire starts later.
    spend_change: (campaign name, first month, factor): that program's budget is
                  multiplied by `factor` from that month on.
    """

    slip_hire: tuple[str, int] | None = None
    spend_change: tuple[str, date, float] | None = None


@dataclass(frozen=True)
class Regime:
    """Mechanism switches for the split hiring benchmark. Each takes effect from `from_date` (the
    benchmark's fork date; None: from the start), so the company is identical before it.

    stretch_off:   overload no longer lengthens stage durations.
    lift_ceilings: carrying ceilings are effectively infinite: nothing is turned away or expires
                   for capacity, and a rep's self-sourcing no longer slows as they fill. Overload
                   stretch still reads load against the ORIGINAL ceiling, so load still matters."""

    stretch_off: bool = False
    lift_ceilings: bool = False
    from_date: date | None = None


@dataclass(frozen=True)
class ContractSegmentSpec:
    """How a segment's customers behave after the first contract (the contract layer, decisions 3, 4).

    Hazards are stated per renewal (churn, fewer seats, more seats; the rest renew flat) and per
    customer-year (an upsell, at most one per term). Shares are fractions of the seats in force."""

    seats: tuple[
        int, int
    ]  # seat bounds: keep unit prices believable, the whale included
    unit_price: tuple[
        float, float
    ]  # dollars per seat-year; a customer's target is log-uniform
    p_churn: float
    p_fewer: float
    p_more: float
    p_upsell: float
    upsell_share: tuple[float, float] = (0.10, 0.40)
    more_share: tuple[float, float] = (0.05, 0.30)
    fewer_share: tuple[float, float] = (0.10, 0.35)


@dataclass(frozen=True)
class ForecastCategoryParams:
    """The forecast-category extension's knobs (spec "Forecast tieout: sales-org data", gate 2):
    synthetic assumptions of ours, not measurements. The category follows stage, age, close-date
    pushes and the owner's habit by construction; nothing reads the eventual outcome."""

    # stage indexes (into `CompanyParams.stages`) at which a deal becomes Best Case and Commit
    cut_points: tuple[int, int] = (2, 3)
    # share of people who call early (cut points one stage earlier), neutral, late (one later)
    habit_mix: tuple[float, float, float] = (0.25, 0.50, 0.25)
    p_stale: float = (
        0.10  # an open image keeps the previous open value (a rep who did not update)
    )
    push_limit: int = (
        2  # close-date pushes between successive open images that cost a category
    )
    age_factor: float = 2.0  # a deal older than this many cycles costs a category
    # declared, exogenous cycle constants by segment, in force from the simulation's start; the
    # plan's own cycle assumptions are plan-date knowledge and are never used here
    cycle_days: dict[str, float] = field(
        default_factory=lambda: {"SMB": 35.0, "Mid-Market": 75.0, "Enterprise": 150.0}
    )


@dataclass(frozen=True)
class SalesOrgParams:
    """The sales-org extension's knobs (reporting line, industry, loss reasons): synthetic
    assumptions of ours, not measurements. Industry depends on the account's segment alone."""

    industries: tuple[str, ...] = (
        "Software",
        "Manufacturing",
        "Logistics",
        "Healthcare",
        "Retail",
        "Financial Services",
        "Education",
        "Professional Services",
    )
    # relative weights over `industries`, by the segment the account is created in
    industry_mix: dict[str, tuple[float, ...]] = field(
        default_factory=lambda: {
            "SMB": (16, 8, 8, 10, 22, 6, 10, 20),
            "Mid-Market": (18, 16, 12, 14, 10, 10, 6, 14),
            "Enterprise": (14, 18, 10, 16, 6, 20, 6, 10),
        }
    )
    loss_reasons: tuple[str, ...] = (
        "Price",
        "Competitor",
        "No decision",
        "Timing",
        "Missing capability",
        "Went dark",
    )
    # relative weights over `loss_reasons`, by the last open stage before the loss: early losses
    # lean to no decision and going dark, late ones to price and competitor
    loss_by_stage: dict[str, tuple[float, ...]] = field(
        default_factory=lambda: {
            "Discovery": (4, 6, 22, 14, 8, 26),
            "Evaluation": (8, 12, 20, 14, 16, 18),
            "Proposal": (24, 22, 12, 12, 16, 6),
            "Negotiation": (34, 28, 8, 12, 12, 2),
        }
    )
    # a segment's multiplier on those weights
    loss_segment_tilt: dict[str, tuple[float, ...]] = field(
        default_factory=lambda: {
            "SMB": (1.3, 0.8, 1.1, 1.0, 0.8, 1.2),
            "Mid-Market": (1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
            "Enterprise": (0.9, 1.2, 1.0, 1.1, 1.3, 0.7),
        }
    )
    p_reason_blank: float = (
        0.15  # a loss whose reason field was never filled in (recorded as null)
    )
    # the reporting line, fixed by configuration and keyed by team name, so a manager's id and name
    # never depend on which teams happen to be staffed: team -> (manager id, manager name)
    leader: tuple[str, str] = ("MGR-001", "Morgan Leadwell")
    managers: dict[str, tuple[str, str]] = field(
        default_factory=lambda: {
            "AE-Enterprise": ("MGR-002", "Quinn Teamsby"),
            "AE-MidMarket": ("MGR-003", "Robin Lineford"),
            "AE-SMB": ("MGR-004", "Sasha Deskley"),
            "BDR": ("MGR-005", "Taylor Rosterman"),
        }
    )
    forecast_category: ForecastCategoryParams = field(
        default_factory=ForecastCategoryParams
    )
    # quotas (gate 3): synthetic assumptions of ours. The over-assignment is drawn once per company
    # between these whole percents; the ramp is (last tenure day, percent of quota) steps and a seat
    # past the last step carries 100 percent; the base quota of a fully ramped seat is rounded to
    # `quota_round_cents`.
    over_assignment_pct: tuple[int, int] = (10, 30)
    quota_ramp: tuple[tuple[int, int], ...] = ((30, 0), (90, 50))
    quota_round_cents: int = 500_000


@dataclass(frozen=True)
class ContractParams:
    """The contract layer's knobs. Timing is in days around a term's boundary."""

    segments: dict[str, ContractSegmentSpec] = field(
        default_factory=lambda: {
            "SMB": ContractSegmentSpec((3, 200), (360, 960), 0.14, 0.12, 0.12, 0.15),
            "Mid-Market": ContractSegmentSpec(
                (10, 1000), (540, 1440), 0.09, 0.10, 0.15, 0.22
            ),
            "Enterprise": ContractSegmentSpec(
                (25, 5000), (720, 1920), 0.06, 0.08, 0.18, 0.30
            ),
        }
    )
    renewal_open_days: tuple[int, int] = (
        90,
        120,
    )  # the renewal opportunity opens this early
    signed_early_days: tuple[int, int] = (
        0,
        30,
    )  # an on-time signature, days before the boundary
    p_late: float = 0.10  # signed after the boundary
    late_days: tuple[int, int] = (1, 45)  # how late; beyond the grace it is lost
    late_grace_days: int = 30  # signed this late still starts on the boundary
    p_entry_lag: float = 0.20  # the outcome is entered in the CRM after it happened
    entry_lag_days: tuple[int, int] = (1, 20)
    upsell_after_days: int = (
        120  # no upsell earlier in a term: new-business amendments come first
    )
    expansion_lead_days: tuple[int, int] = (
        14,
        45,
    )  # an expansion opportunity opens this early


def _t(*rows):
    return tuple(rows)


@dataclass(frozen=True)
class CompanyParams:
    variant: str = "demand_limited"
    company_name: str = "Brindlewick Analytics (fictional)"
    start: date = date(2022, 2, 1)  # FY22 start; the pipeline starts empty (warm-up)
    end: date = date(2026, 7, 31)
    plan_date: date = date(2025, 1, 24)
    queue_max_days: int = 14
    # Routing priority across lead sources (marketing, outbound and partner leads all share the
    # team's queue). Only "oldest_first" exists: the oldest queued demand is served first, and a
    # same-age class splits across lanes in proportion to its size (largest remainder).
    routing_priority: str = "oldest_first"
    # Carrying ramp, by days of AE tenure: 0 until `carry_ramp_start`, linear over `carry_ramp_days`.
    # Separate from the sourcing ramp (`ramp_days`).
    carry_ramp_start: int = 30
    carry_ramp_days: int = 60
    # When an AE leaves, open deals wait with a manager `handoff_days`, then go to the teammate
    # with the fewest deals (beyond their ceiling if need be). Each deal has `p_orphan_loss` extra
    # risk of being lost to the gap, and its stages run (1 + orphan_stretch) times as long.
    handoff_days: int = 14
    p_orphan_loss: float = 0.15
    orphan_stretch: float = 0.5
    # A seller's written expected close: segment cycle norm times optimism times lognormal noise.
    expected_close_optimism: float = 0.9
    expected_close_noise: float = (
        0.25  # demand waits this many days, then expires for capacity
    )
    segments: tuple[SegmentSpec, ...] = _t(
        SegmentSpec("SMB", "Tier 3", "AE-SMB", 30, 12000, 0.55, 35),
        SegmentSpec("Mid-Market", "Tier 2", "AE-MidMarket", 26, 34000, 0.60, 75),
        SegmentSpec("Enterprise", "Tier 1", "AE-Enterprise", 18, 140000, 0.70, 150),
    )
    # Win probability by segment and source; a lane is live where it has an entry.
    win_rate: dict[str, dict[str, float]] = field(
        default_factory=lambda: {
            "SMB": {
                "Paid": 0.20,
                "Events": 0.24,
                "Inbound": 0.30,
                "Outbound": 0.17,
                "SelfSourced": 0.30,
                "Partner": 0.38,
                "Unknown": 0.15,
            },
            "Mid-Market": {
                "Paid": 0.23,
                "Events": 0.28,
                "Inbound": 0.32,
                "ABM": 0.35,
                "Outbound": 0.18,
                "SelfSourced": 0.30,
                "Partner": 0.38,
                "Unknown": 0.15,
            },
            "Enterprise": {
                "Events": 0.17,
                "ABM": 0.20,
                "Outbound": 0.135,
                "SelfSourced": 0.19,
                "Partner": 0.215,
                "Unknown": 0.10,
            },
        }
    )
    win_step: WinStep = WinStep("SMB", "Outbound", date(2024, 8, 1), 0.16, 0.27)
    source_amount_factor: dict[str, float] = field(
        default_factory=lambda: {"ABM": 1.4, "Partner": 1.1, "Paid": 0.9}
    )
    region_win_factor: dict[str, float] = field(
        default_factory=lambda: {"NA": 1.0, "EMEA": 0.9}
    )
    region_cycle_factor: dict[str, float] = field(
        default_factory=lambda: {"NA": 1.0, "EMEA": 1.15}
    )
    stages: tuple[str, ...] = ("Discovery", "Evaluation", "Proposal", "Negotiation")
    stage_shares: tuple[float, ...] = (
        0.2,
        0.3,
        0.3,
        0.2,
    )  # share of the cycle spent in each stage
    loss_stage: tuple[float, ...] = (
        0.35,
        0.30,
        0.20,
        0.15,
    )  # where a lost deal is lost
    cycle_sigma: float = 0.35
    overload_threshold: float = (
        0.7  # owner utilization above this stretches stage durations
    )
    overload_stretch: float = 0.6  # at full utilization a stage takes (1 + this) times as long; load is capped at 1
    regime: Regime = Regime()
    discount_max: float = 0.20  # wins close at list less U(0, discount_max)
    p_discount: float = 0.7
    p_amend: float = 0.06  # won amount amended after close
    amend_days: tuple[int, int] = (3, 70)
    p_close_arrears: float = 0.12  # close date entered in arrears
    close_arrears_days: tuple[int, int] = (1, 20)
    p_close_corrected: float = 0.03  # close date corrected again later
    p_reopen: float = 0.05  # a lost deal reopens (if its team has room)
    reopen_days: tuple[int, int] = (10, 60)
    p_delete: float = 0.006  # an opportunity record is deleted (never a won one)
    delete_days: tuple[int, int] = (45, 400)
    p_tier_change: float = 0.04  # account tier edited later (a field with no history)
    # Sales acceptance. The chance sales turns an offered lead down, by source: most MQLs never become
    # opportunities. A marketing lead's acceptance is further scaled by its segment (`segment_accept`).
    reject_fit: dict[str, float] = field(
        default_factory=lambda: {
            "Paid": 0.90,
            "Events": 0.847,
            "Inbound": 0.872,
            "ABM": 0.72,
            "Outbound": 0.30,
            "Partner": 0.15,
            "Unknown": 0.923,
        }
    )
    segment_accept: dict[str, float] = field(
        default_factory=lambda: {"SMB": 0.9, "Mid-Market": 1.05, "Enterprise": 1.15}
    )
    # Why a lead is turned down (weights): the disposition reason sales records. Capacity expiry is
    # a separate disposition (Expired, no_capacity) and never one of these.
    reject_reasons: dict[str, float] = field(
        default_factory=lambda: {
            "no_response": 0.35,
            "not_a_fit": 0.25,
            "no_budget": 0.20,
            "timing": 0.20,
        }
    )
    p_reoffer: float = 0.20  # a turned-down lead is offered again later
    reoffer_days: tuple[int, int] = (30, 120)
    p_reoffer_fit: float = 0.70  # a re-offer is turned down again with this probability
    p_unattributed: float = (
        0.05  # marketing leads that lose their campaign: lane Unknown
    )
    p_mql_arrears: float = 0.12  # MQL date entered in arrears
    mql_arrears_days: tuple[int, int] = (3, 25)
    clutter_lead_share: float = 1.2  # extra leads that never become MQLs, per MQL
    p_hubspot_mirror: float = (
        0.85  # marketing-sourced opportunities mirrored as HubSpot deals
    )
    campaigns: tuple[CampaignSpec, ...] = _t(
        CampaignSpec(
            "Paid Search SMB",
            "Paid Search",
            "Paid",
            {"SMB": 0.85, "Mid-Market": 0.15},
            14000,
            8.2,
        ),
        CampaignSpec(
            "Paid Search MM",
            "Paid Search",
            "Paid",
            {"Mid-Market": 0.9, "SMB": 0.1},
            9000,
            4.3,
        ),
        CampaignSpec(
            "Paid Social",
            "Paid Social",
            "Paid",
            {"SMB": 0.9, "Mid-Market": 0.1},
            6000,
            8.2,
            launch=date(2022, 9, 1),
        ),
        CampaignSpec(
            "Regional Trade Shows",
            "Trade Show",
            "Events",
            {"Mid-Market": 0.55, "SMB": 0.3, "Enterprise": 0.15},
            12000,
            2.7,
        ),
        CampaignSpec(
            "Webinar Series",
            "Webinar",
            "Events",
            {"SMB": 0.6, "Mid-Market": 0.4},
            4000,
            6.0,
        ),
        CampaignSpec(
            "Organic Web SMB",
            "Web Inbound",
            "Inbound",
            {"SMB": 1.0},
            1500,
            2.05,
            base=24.0,
            growth=0.30,
            plateau=date(2024, 3, 1),
        ),
        CampaignSpec(
            "Content Library",
            "Web Inbound",
            "Inbound",
            {"Mid-Market": 1.0},
            2500,
            2.05,
            base=8.4,
            growth=0.25,
        ),
        CampaignSpec(
            "ABM Named Accounts",
            "ABM Campaign",
            "ABM",
            {"Mid-Market": 1.0},
            8000,
            1.6,
            alpha=0.7,
            launch=date(2022, 8, 1),
        ),
        CampaignSpec(
            "ABM Strategic",
            "ABM Campaign",
            "ABM",
            {"Enterprise": 1.0},
            10000,
            0.4,
            alpha=0.7,
            launch=date(2022, 8, 1),
        ),
    )
    spend_growth: float = 0.25  # yearly growth of every program budget
    spend_season: dict[str, tuple[float, ...]] = field(
        default_factory=lambda: {
            "Events": (0.5, 1.4, 1.6, 1.2, 0.8, 0.6, 0.2, 0.5, 1.6, 1.8, 1.1, 0.2),
        }
    )  # calendar-month budget pattern; sources not listed are flat
    response_season: dict[str, tuple[float, ...]] = field(
        default_factory=lambda: {
            "Paid": (
                0.9,
                0.95,
                1.05,
                1.05,
                1.0,
                0.95,
                0.85,
                0.85,
                1.05,
                1.15,
                1.1,
                0.9,
            ),
            "Events": (0.8, 1.1, 1.2, 1.1, 1.0, 0.9, 0.6, 0.8, 1.2, 1.3, 1.1, 0.6),
            "Inbound": (
                0.9,
                1.0,
                1.05,
                1.05,
                1.0,
                0.95,
                0.85,
                0.85,
                1.05,
                1.15,
                1.1,
                0.9,
            ),
            "ABM": (1.0,) * 12,
        }
    )  # how strongly a given spend turns into MQLs by calendar month
    spend_steps: tuple[SpendStep, ...] = ()
    bdr_leads_per_day: dict[str, float] = field(
        default_factory=lambda: {"SMB": 0.40, "Mid-Market": 0.13, "Enterprise": 0.05}
    )  # offered outbound leads per fully ramped BDR-day, by the segment the BDR covers
    ae_self_per_day: float = (
        0.022  # opportunities a ramped AE sources per day (when not full)
    )
    partner_per_day: dict[str, float] = field(
        default_factory=lambda: {"SMB": 0.10, "Mid-Market": 0.04, "Enterprise": 0.012}
    )
    ramp_days: tuple[int, int] = (60, 180)  # individual sourcing ramp, drawn per person
    skill_sigma: float = 0.12  # individual AE win-rate multiplier spread
    # A departed AE or BDR is replaced by a new hire (no requisition: a backfill) starting this many
    # days after the last day; None switches backfilling off.
    backfill_days: tuple[int, int] | None = (45, 105)
    attrition_annual: dict[str, float] = field(
        default_factory=lambda: {"AE": 0.12, "BDR": 0.20}
    )
    region_mix: dict[str, float] = field(
        default_factory=lambda: {"NA": 0.62, "EMEA": 0.38}
    )
    countries: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "US": ("United States", "US", "USA", "U.S."),
            "CA": ("Canada", "CA"),
            "GB": ("United Kingdom", "GB", "UK"),
            "DE": ("Germany", "DE"),
            "FR": ("France", "FR"),
            "NL": ("Netherlands", "NL", "Holland"),
        }
    )  # country code -> the spellings users type
    country_mix: dict[str, float] = field(
        default_factory=lambda: {
            "US": 0.52,
            "CA": 0.10,
            "GB": 0.17,
            "DE": 0.10,
            "FR": 0.06,
            "NL": 0.05,
        }
    )
    country_region: dict[str, str] = field(
        default_factory=lambda: {
            "US": "NA",
            "CA": "NA",
            "GB": "EMEA",
            "DE": "EMEA",
            "FR": "EMEA",
            "NL": "EMEA",
        }
    )
    p_country_code: float = (
        0.6  # accounts that also carry a standardized BillingCountryCode
    )
    initial_staff: tuple[HireSpec, ...] = _t(
        HireSpec("AE-SMB", "AE", date(2021, 6, 1)),
        HireSpec("AE-SMB", "AE", date(2021, 10, 1)),
        HireSpec("AE-SMB", "AE", date(2022, 1, 3)),
        HireSpec("AE-MidMarket", "AE", date(2021, 8, 2)),
        HireSpec("AE-MidMarket", "AE", date(2021, 12, 1)),
        HireSpec("AE-Enterprise", "AE", date(2021, 9, 1)),
        HireSpec("BDR", "BDR", date(2021, 11, 1), segment="SMB"),
        HireSpec("BDR", "BDR", date(2021, 11, 1), segment="Mid-Market"),
        HireSpec("Marketing", "Marketing", date(2021, 5, 3)),
        HireSpec("Marketing", "Marketing", date(2022, 1, 3)),
        HireSpec("CS", "Manager", date(2021, 9, 1)),
        HireSpec("CS", "Manager", date(2022, 3, 1)),
    )
    hires: tuple[HireSpec, ...] = _t(
        HireSpec("BDR", "BDR", date(2022, 5, 2), 0, "Enterprise"),
        HireSpec("AE-SMB", "AE", date(2022, 7, 1), 0),
        HireSpec("AE-MidMarket", "AE", date(2022, 10, 3), 21),
        HireSpec("BDR", "BDR", date(2023, 2, 1), 14, "SMB"),
        HireSpec("AE-SMB", "AE", date(2023, 3, 1), 30),
        HireSpec("AE-Enterprise", "AE", date(2023, 6, 1), 0),
        HireSpec("AE-MidMarket", "AE", date(2023, 9, 1), 0),
        HireSpec("AE-Enterprise", "AE", date(2023, 10, 2), 20),
        HireSpec("AE-SMB", "AE", date(2023, 12, 1), 0, cancelled=True),
        HireSpec("BDR", "BDR", date(2024, 3, 1), 0, "Mid-Market"),
        HireSpec("AE-SMB", "AE", date(2024, 4, 1), 14),
        HireSpec("AE-MidMarket", "AE", date(2024, 5, 1), 75),
        HireSpec("AE-Enterprise", "AE", date(2024, 8, 1), 90),
        HireSpec("BDR", "BDR", date(2024, 9, 3), 60, "SMB"),
        HireSpec("AE-SMB", "AE", date(2025, 3, 3), 45),
        HireSpec("AE-MidMarket", "AE", date(2025, 4, 1), 60),
        HireSpec("BDR", "BDR", date(2025, 5, 1), 30, "Mid-Market"),
        HireSpec("AE-Enterprise", "AE", date(2025, 6, 2), 30),
        HireSpec("AE-SMB", "AE", date(2025, 8, 1), 0),
        HireSpec("AE-MidMarket", "AE", date(2025, 9, 1), 0),
        HireSpec("BDR", "BDR", date(2025, 11, 3), 0, "SMB", cancelled=True),
        HireSpec("AE-SMB", "AE", date(2026, 3, 2), 0),
        HireSpec("AE-MidMarket", "AE", date(2026, 8, 17), 0),
    )
    whale_after: date = date(
        2024, 6, 1
    )  # the first Enterprise deal created from here is the very large one
    whale_amount: float = 3_000_000
    contracts: ContractParams = field(default_factory=ContractParams)
    sales_org: SalesOrgParams = field(default_factory=SalesOrgParams)

    @classmethod
    def for_variant(cls, variant: str, **overrides: Any) -> "CompanyParams":
        """`demand_limited`: ceilings roomy and budgets steady. `capacity_constrained`: lower
        ceilings and budgets stepped up twice, so open deals sit at the ceiling for long stretches."""
        if variant not in VARIANTS:
            raise ValueError(f"variant must be one of {VARIANTS}, not {variant!r}")
        base = cls(variant=variant)
        if variant == "capacity_constrained":
            segments = tuple(
                dataclasses.replace(s, ceiling=round(s.ceiling * 0.5))
                for s in base.segments
            )
            steps = (
                SpendStep(date(2024, 5, 1), 1.2),
                SpendStep(date(2025, 3, 1), 1.2),
            )
            base = dataclasses.replace(base, segments=segments, spend_steps=steps)
        return dataclasses.replace(base, **overrides)

    def to_dict(self) -> dict:
        """JSON-ready form (dates as ISO text) for the manifest."""

        def plain(x):
            if isinstance(x, date):
                return x.isoformat()
            if dataclasses.is_dataclass(x):
                return {
                    f.name: plain(getattr(x, f.name)) for f in dataclasses.fields(x)
                }
            if isinstance(x, dict):
                return {str(k): plain(v) for k, v in x.items()}
            if isinstance(x, (list, tuple)):
                return [plain(v) for v in x]
            return x

        return plain(self)
