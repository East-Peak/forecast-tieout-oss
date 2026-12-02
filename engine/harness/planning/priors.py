"""Every stated prior and fallback rule of the forecast, in one place, each with its justification.

A prior is used only where the evidence cannot supply a number, is always recorded in the run's
provenance and flags, and always widens the draws (`FALLBACK_SIGMA`). None of these is fitted to
a backtest outcome.
"""

# Ramp: sourcing rate by tenure month 1, 2, ... as a share of a tenured person's. Linear to full
# over six months: sales-development ramps are commonly described as a quarter to two quarters,
# and a straight line is the least structured shape that reaches full output.
RAMP_PRIOR_WEIGHTS = (1 / 6, 2 / 6, 3 / 6, 4 / 6, 5 / 6, 1.0)

# Monthly attrition when neither the role nor the other role has an estimate: 2% a month, about 22%
# a year, a common order for quota-carrying and development roles.
ATTRITION_PRIOR_MONTHLY = 0.02

# Days past the planned start a requisition is assumed to fill when no start-delay distribution
# exists: six weeks, a typical hiring lag after a planned date.
REQUISITION_DELAY_PRIOR_DAYS = 45

# Log-scale standard deviation of the multiplicative shock a simulation draw applies to an input
# that was filled by fallback, by where the value came from. The less of the evidence's own
# structure survives, the wider: a sibling lane's value is close, a role average less, a prior most.
# "creation": a per-person rate that could not be estimated, replaced by the lane's own trailing
# opportunities created a month: the level is the lane's own but it ignores headcount, so it is as
# wide as a sibling lane's value.
FALLBACK_SIGMA = {"parent": 0.25, "role": 0.35, "prior": 0.5, "creation": 0.25}

# Fallback order for any lane-level driver the evidence could not estimate.
FALLBACK_ORDER = ("lane", "parent", "role", "prior")

# ---- demand trend (item: damped trend times seasonality, chosen by rolling origin) ----------------

# After the first forecast year the fitted annual growth continues at this fraction of itself. A
# growth rate seen over a few years rarely holds for a further one; half is the least arbitrary
# point between constant growth (1) and an abrupt stop (0).
DEMAND_DAMPING = 0.5

# A lane with fewer months of history or fewer events than this takes the trend, seasonality and
# model choice of its team's lanes pooled (then of all lanes). 150 events over two years is about
# 75 a year: Poisson noise on a year's total is then about 12%, as large as the trends sought.
DEMAND_MIN_LANE_MONTHS = 24
DEMAND_MIN_LANE_EVENTS = 150

# Month-of-year factors need two full years to be told from noise.
DEMAND_SEASONAL_MIN_MONTHS = 24

# The rolling-origin check trains on at least this many months (a trend needs a year and a half to
# be told from a level) and needs at least this many origins; with fewer, the pooled choice is used.
DEMAND_MIN_TRAIN_MONTHS = 18
DEMAND_MIN_ORIGINS = 6

# A fitted annual log growth is held within this (doubling a year): a short history can fit a
# slope that no business sustains, and the forecast must not extrapolate it.
DEMAND_MAX_ANNUAL_LOG_GROWTH = 0.7

# Log scale of the shared yearly demand shock when the history cannot supply it (under three years
# of whole-year residuals): a year's volume misses its trend by about a tenth, the order of
# year-over-year surprise in marketing-sourced volume.
DEMAND_SHOCK_SIGMA_PRIOR = 0.10
DEMAND_MIN_SHOCK_YEARS = 3

# ---- replacement of departures ---------------------------------------------------------------------

# A start in the same team and role this many days after a departure, with no requisition behind
# it, is read as that departure's backfill. A little over a quarter: slower backfills cannot be
# told from expansion hires that happen to follow a departure.
REPLACEMENT_WINDOW_DAYS = 120

# Fewer departures than this in a role: pool both roles' departures.
REPLACEMENT_MIN_DEPARTURES = 5

# When no role has enough departures: four in five are backfilled, after about a quarter. Sales
# teams ordinarily refill quota and development seats, and time to fill is commonly two to three
# months.
REPLACEMENT_PRIOR_PROBABILITY = 0.8
REPLACEMENT_PRIOR_DAYS = 90

# The carrying ramp: share of a tenured AE's open-deal capacity by tenure month (month 1, month 2,
# then full). One declared convention for fitting the ceiling and for projecting capacity.
CARRY_RAMP_WEIGHTS = (0.0, 0.5)

# The estimated yearly shock scale is combined with the prior above as this many pseudo-years of
# scatter: a line through three or four years leaves one or two degrees of freedom, and an
# estimate that small is as likely to say "no shock" as the truth.
DEMAND_SHOCK_PRIOR_YEARS = 2

# ---- admission timing (dated sub-steps inside each month) -------------------------------------------

# Days a demand episode waits in the queue before it expires for want of capacity, when the evidence
# cannot say: two weeks, the usual service window for following up a routed lead (a lead untouched
# longer is treated as stale). Used only when a run asks for sub-steps and too few episodes are
# outstanding to read the wait from their ages.
EXPIRY_WAIT_PRIOR_DAYS = 14

# The wait is read as the age of the oldest outstanding episode at T: no episode can have outlived
# the wait, and a standing queue reaches it. With fewer episodes than this the oldest one says too
# little (a thin queue is young by chance), so the prior stands.
EXPIRY_WAIT_MIN_EPISODES = 10

# ---- pooling of incidence curves -----------------------------------------------------------------

# Width in days of the intervals over which a pooling strength is fitted for each cause. Deals are
# observed at monthly landmarks, so the evidence's own grid is a month; the strength is then the
# siblings' agreement on how much of the at-risk deals resolve in that month, which is what pooling
# the curve's timing needs.
INCIDENCE_INTERVAL_DAYS = 30

# ---- reopening of lost deals -----------------------------------------------------------------------

# How many intervals (of INCIDENCE_INTERVAL_DAYS) after a loss a reopening is looked for: a year. A
# deal that comes back more than a year after it was lost is, in practice, a new opportunity on an
# old record (a renewal cycle), not the old one resuming; beyond it nothing is assumed.
REOPEN_INTERVALS = 12
