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
FALLBACK_SIGMA = {"parent": 0.25, "role": 0.35, "prior": 0.5}

# Fallback order for any lane-level driver the evidence could not estimate.
FALLBACK_ORDER = ("lane", "parent", "role", "prior")
