"""Competing-risk win incidence and timing, estimated at landmarks from DealObservations."""

import numpy as np
import pytest

from engine.harness.planning.incidence import (
    IncidenceOptions,
    Sample,
    aalen_johansen,
    estimate_incidence,
    observe,
)
from engine.harness.tests.planning_support import D, gamma_exp_latents, make_deals

T = np.datetime64("2025-06-30")
K = "2025-06-30T00:00:00Z"
TT = np.datetime64(
    "2025-07-01"
)  # landmarks of the small cases fall on the first of a month
WIN, LOSS, CENS = 1, 2, 0


def sample(rows, weights=None):
    t, e = zip(*rows)
    return Sample(
        np.array(t), np.array(e), None if weights is None else np.array(weights, float)
    )


# ---- the Aalen-Johansen kernel -------------------------------------------------


def test_without_censoring_the_incidence_is_the_share_won_and_variance_is_binomial():
    rows = [(5, WIN)] * 30 + [(9, LOSS)] * 50 + [(12, WIN)] * 20
    est = aalen_johansen(sample(rows), horizon_days=30, min_at_risk=1)
    assert est.p_win == pytest.approx(0.5)
    assert est.variance == pytest.approx(0.5 * 0.5 / 100)
    assert (est.wins, est.losses, est.censored, est.n) == (50, 50, 0, 100)


def test_a_hand_worked_example_with_censoring():
    # at risk 4: win at 1 -> F = 1/4, S = 3/4; at risk 3: loss at 2 -> S = 1/2;
    # censored at 3; at risk 1: win at 4 -> F = 1/4 + 1/2 * 1 = 3/4
    est = aalen_johansen(
        sample([(1, WIN), (2, LOSS), (3, CENS), (4, WIN)]),
        horizon_days=10,
        min_at_risk=1,
    )
    assert est.p_win == pytest.approx(0.75)
    assert est.censored == 1 and est.support_end == 4


def test_weights_scale_the_sample_not_the_curve():
    rows = [(1, WIN), (2, LOSS), (3, CENS), (4, WIN)]
    a = aalen_johansen(sample(rows), 10, 1)
    b = aalen_johansen(sample(rows, [2, 2, 2, 2]), 10, 1)
    assert b.p_win == pytest.approx(a.p_win)
    assert b.n == 8 and b.variance == pytest.approx(a.variance / 2)


def test_timing_is_the_normalized_increments_with_an_explicit_tail():
    est = aalen_johansen(
        sample([(1, WIN), (2, LOSS), (3, CENS), (4, WIN)]),
        horizon_days=2,
        min_at_risk=1,
    )
    t = est.timing
    assert t.pmf[1] == pytest.approx(0.25 / 0.75)  # day-1 win, as a share of all wins
    assert t.tail == pytest.approx(0.5 / 0.75)  # the day-4 win lies beyond the horizon
    assert sum(t.pmf) + t.tail == pytest.approx(1.0)
    assert t.identified_win_mass == pytest.approx(0.75)
    assert t.quantile(0.5) is None  # the median is in the tail, and it says so
    assert est.p_win_horizon == pytest.approx(0.25)


def test_the_cycle_statistic_is_read_off_the_timing_distribution():
    rows = [(10, WIN)] * 40 + [(20, WIN)] * 40 + [(15, LOSS)] * 20
    est = aalen_johansen(sample(rows), horizon_days=60, min_at_risk=1)
    assert est.timing.cycle_days() == 10 or est.timing.cycle_days() == 20
    assert est.timing.cdf(10) == pytest.approx(0.5)


def test_support_ends_where_too_few_remain_at_risk():
    rows = [(5, WIN)] * 30 + [(8, LOSS)] * 30 + [(50, WIN)] * 3
    est = aalen_johansen(sample(rows), horizon_days=100, min_at_risk=5)
    assert est.support_end == 8  # three at risk at day 50 is below the floor
    assert est.p_win == pytest.approx(30 / 63)


# ---- landmark observations ----------------------------------------------------


def tiny(rec_lag=0, **kw):
    """Three deals created on 2025-01-01; deal 0 reaches 'Late' on day 30."""
    n = 3
    return make_deals(
        created=np.full(n, np.datetime64("2025-01-01")),
        lane=[0, 0, 1],
        win_t=np.array([100.0, 500.0, 500.0]),
        loss_t=np.array([500.0, 500.0, 60.0]),
        late_t=np.array([30.0, 1e9, 1e9]),
        world_end=np.datetime64("2025-12-31"),
        rec_lag=rec_lag,
        **kw,
    )


def opts(**kw):
    return IncidenceOptions(recency_months=6, **kw)


def by_deal(obs, landmark):
    lm = np.datetime64(landmark)
    sel = obs.landmark == lm
    return {
        int(d): (obs.stage_labels[s], int(t), int(e))
        for d, s, t, e in zip(
            obs.deal[sel], obs.stage[sel], obs.time[sel], obs.event[sel]
        )
    }


def test_stage_and_label_at_a_landmark():
    deals = tiny()
    obs = observe(deals, TT, "2025-07-01T00:00:00Z", opts())
    seen = by_deal(obs, "2025-03-01")
    # deal 0 was promoted on 2025-01-31 and wins on day 100 = 2025-04-11: 41 days after the landmark
    assert seen[0] == ("Late", 41, WIN)
    assert seen[1][0] == "Early" and seen[1][2] == CENS
    # deal 2 (lane B) is lost on 2025-03-02, one day after the landmark
    assert seen[2] == ("Early", 1, LOSS)


def test_a_deal_already_closed_at_the_landmark_is_not_observed_then():
    deals = tiny()
    obs = observe(deals, TT, "2025-07-01T00:00:00Z", opts())
    assert 2 not in by_deal(obs, "2025-04-01")  # lost on 2025-03-02
    assert 0 not in by_deal(obs, "2025-05-01")  # won on 2025-04-11


def test_predictors_use_only_what_was_recorded_by_the_landmark():
    # the promotion to Late takes effect on day 30 but is recorded 60 days later
    deals = tiny(rec_lag=60)
    obs = observe(deals, TT, "2025-07-01T00:00:00Z", opts())
    assert by_deal(obs, "2025-03-01")[0][0] == "Early"  # recorded 2025-04-01
    assert (
        by_deal(obs, "2025-04-01")[0][0] == "Late"
    )  # recorded on the landmark day itself
    cheat = observe(
        deals, TT, "2025-07-01T00:00:00Z", opts(predictor_clock="effective")
    )
    assert by_deal(cheat, "2025-03-01")[0][0] == "Late"


def test_a_deletion_censors_it_is_not_a_loss():
    deals = make_deals(
        created=np.full(2, np.datetime64("2025-01-02")),
        lane=[0, 0],
        win_t=np.array([500.0, 500.0]),
        loss_t=np.array([500.0, 500.0]),
        delete_t=np.array([40.0, 1e9]),
        world_end=np.datetime64("2025-12-31"),
    )
    obs = observe(deals, TT, "2025-07-01T00:00:00Z", opts())
    seen = by_deal(obs, "2025-02-01")
    assert seen[0][2] == CENS and seen[0][1] == 10  # deleted 2025-02-11, ten days on
    est = estimate_incidence(deals, TT, "2025-07-01T00:00:00Z", opts()).creation["A"]
    assert est.losses == 0 and est.censored == 2


def test_a_reopened_deal_is_two_spells_scored_separately():
    base = tiny()
    n = base.n_deals
    import dataclasses

    # deal 1: lost on day 20, reopened on day 50, won on day 90
    spell_deal = np.array([0, 1, 1, 2])
    reopened = dataclasses.replace(
        base,
        spell_deal=spell_deal,
        spell_seq=np.array([1, 1, 2, 1]),
        spell_start=np.array(
            ["2025-01-01", "2025-01-01", "2025-02-20", "2025-01-01"],
            dtype="datetime64[D]",
        ),
        spell_end=np.array(
            ["2025-04-11", "2025-01-21", "2025-04-01", "2025-03-02"],
            dtype="datetime64[D]",
        ),
        spell_outcome=np.array([1, 2, 1, 2], dtype=np.int8),
        spell_close_date=np.array(
            ["2025-04-11", "2025-01-21", "2025-04-01", "2025-03-02"],
            dtype="datetime64[D]",
        ),
        spell_end_recorded_at=np.array(
            ["2025-04-11", "2025-01-21", "2025-04-01", "2025-03-02"],
            dtype="datetime64[s]",
        ),
    )
    assert reopened.n_deals == n and reopened.reopened(1)
    obs = observe(reopened, TT, "2025-07-01T00:00:00Z", opts())
    seen = by_deal(obs, "2025-03-01")
    assert (
        seen[1][2] == WIN and seen[1][1] == 31
    )  # spell 2 only; spell 1 closed in January
    early = by_deal(obs, "2025-01-01")
    assert early[1][2] == LOSS  # spell 1 at an earlier landmark


# ---- estimation on simulated populations --------------------------------------


def population(n, seed, world_end, late_after=None, **kw):
    rng = np.random.default_rng(seed)
    win, loss = gamma_exp_latents(rng, n)
    created = np.datetime64("2023-01-01") + rng.integers(0, 900, n) * D
    return win, loss, created, make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=win, loss_t=loss,
        world_end=world_end, **kw,
    )  # fmt: skip


def truth_f(win, loss, t):
    return float(np.mean((win < loss) & (np.ceil(np.maximum(win, 1)) <= t)))


def test_the_creation_incidence_recovers_the_true_curve_and_timing():
    win, loss, created, deals = population(30_000, seed=7, world_end=T)
    est = estimate_incidence(deals, T, K, IncidenceOptions(recency_months=24)).creation[
        "A"
    ]
    in_window = created > np.datetime64("2023-06-30")
    w, l_ = win[in_window], loss[in_window]
    for day in (30, 60, 120, 240):
        assert est.timing.cdf(day) * est.timing.identified_win_mass == pytest.approx(
            truth_f(w, l_, day), abs=0.02
        ), day  # tolerance 0.02: about eight standard errors at n = 24,000
    assert est.p_win == pytest.approx(float(np.mean(w < l_)), abs=0.02)
    assert est.timing.tail < 0.02


def test_censoring_is_handled_where_the_naive_ratio_is_biased():
    win, loss, created, _ = population(30_000, seed=11, world_end=T)
    window = created > np.datetime64("2025-05-01")  # deals at most two months old
    young = make_deals(
        created=created[window], lane=np.zeros(window.sum(), dtype=int),
        win_t=win[window], loss_t=loss[window], world_end=T,
    )  # fmt: skip
    est = estimate_incidence(young, T, K, IncidenceOptions(recency_months=6)).creation[
        "A"
    ]
    truth = truth_f(win[window], loss[window], est.support_end)
    p_true = float(np.mean(win[window] < loss[window]))
    naive = est.wins / (
        est.wins + est.losses
    )  # won over closed: quick losses close first
    assert est.p_win == pytest.approx(truth, abs=0.03)
    assert abs(naive - p_true) > 0.08  # visibly biased
    assert abs(est.p_win - truth) < abs(naive - p_true) / 3


def test_nothing_recorded_after_k_changes_the_estimate():
    later_end = np.datetime64("2026-03-31")
    rng = np.random.default_rng(3)
    n = 4000
    win, loss = gamma_exp_latents(rng, n)
    created = np.datetime64("2023-06-01") + rng.integers(0, 750, n) * D
    kw = {
        "created": created,
        "lane": np.zeros(n, dtype=int),
        "win_t": win,
        "loss_t": loss,
        "late_t": rng.uniform(5, 80, n),
        "rec_lag": 3,
        "close_lag": 2,
    }
    past = make_deals(world_end=T, **kw)
    future = make_deals(
        world_end=later_end, **kw
    )  # same business, nine more months recorded
    assert (future.spell_outcome != 0).sum() > (past.spell_outcome != 0).sum()
    a = estimate_incidence(past, T, K, IncidenceOptions())
    b = estimate_incidence(future, T, K, IncidenceOptions())
    assert a.cells.keys() == b.cells.keys()
    for key in a.cells:
        assert a.cells[key].p_win == b.cells[key].p_win
        assert a.cells[key].n == b.cells[key].n
    assert a.creation["A"].timing == b.creation["A"].timing


def test_mutating_rows_recorded_after_k_leaves_the_estimate_unchanged():
    import dataclasses

    later_end = np.datetime64("2026-03-31")
    rng = np.random.default_rng(5)
    n = 3000
    win, loss = gamma_exp_latents(rng, n)
    created = np.datetime64("2023-06-01") + rng.integers(0, 750, n) * D
    future = make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=win, loss_t=loss,
        late_t=rng.uniform(5, 80, n), rec_lag=3, close_lag=2, world_end=later_end,
    )  # fmt: skip
    k = np.datetime64("2025-06-30T00:00:00")
    late_spell = future.spell_end_recorded_at > k
    flipped = np.where(
        late_spell, 3 - future.spell_outcome, future.spell_outcome
    ).astype(np.int8)
    late_tr = future.transition_recorded > k
    mutated = dataclasses.replace(
        future,
        spell_outcome=flipped,
        transition_stage=np.where(late_tr, 3, future.transition_stage),
    )
    assert (mutated.spell_outcome != future.spell_outcome).any()
    a = estimate_incidence(future, T, K, IncidenceOptions())
    b = estimate_incidence(mutated, T, K, IncidenceOptions())
    assert all(a.cells[k_].p_win == b.cells[k_].p_win for k_ in a.cells)
    assert a.creation["A"].p_win == b.creation["A"].p_win


def test_using_later_recorded_stage_information_would_change_the_answer():
    """Deals promoted to Late are the ones that win; with a long recording lag the
    Late cell as the business knew it differs from the cell with hindsight."""
    rng = np.random.default_rng(9)
    n = 20_000
    late = rng.uniform(1, 10, n)
    promoted = rng.random(n) < 0.5
    win = np.where(promoted, rng.gamma(3, 20, n) + late, 1e9)
    loss = np.where(promoted, 1e9, rng.exponential(50, n) + 5)
    late_t = np.where(promoted, late, 1e9)
    created = np.datetime64("2023-06-01") + rng.integers(0, 750, n) * D
    deals = make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=win, loss_t=loss,
        late_t=late_t, rec_lag=200, world_end=T,
    )  # fmt: skip
    honest = estimate_incidence(deals, T, K, IncidenceOptions())
    cheat = estimate_incidence(
        deals, T, K, IncidenceOptions(predictor_clock="effective")
    )
    key = ("A", "Early", "91-180d")
    assert cheat.cells[key].p_win < honest.cells[key].p_win - 0.05
    # with hindsight no promoted deal sits in Early, so Early looks worse than the business saw it


def test_stage_cells_recover_stage_specific_incidence_and_timing():
    """Memoryless hazards by stage make the cell truth analytic: an Early deal wins with
    (a1 + r pL) / (a1 + b1 + r); a Late deal with pL = a2 / (a2 + b2), by day t as
    pL (1 - exp(-(a2 + b2) t))."""
    rng = np.random.default_rng(21)
    n = 40_000
    a1, b1, r, a2, b2 = 1 / 200, 1 / 150, 1 / 50, 1 / 60, 1 / 120
    leave_early = rng.exponential(1 / (a1 + b1 + r), n)
    fate = rng.choice(
        3, n, p=np.array([a1, b1, r]) / (a1 + b1 + r)
    )  # win, loss, promote
    leave_late = leave_early + rng.exponential(1 / (a2 + b2), n)
    late_wins = rng.random(n) < a2 / (a2 + b2)
    win = np.where(
        fate == 0, leave_early, np.where((fate == 2) & late_wins, leave_late, 1e9)
    )
    loss = np.where(
        fate == 1, leave_early, np.where((fate == 2) & ~late_wins, leave_late, 1e9)
    )
    late_t = np.where(fate == 2, leave_early, 1e9)
    created = np.datetime64("2023-01-01") + rng.integers(0, 900, n) * D
    deals = make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=win, loss_t=loss,
        late_t=late_t, world_end=T,
    )  # fmt: skip
    table = estimate_incidence(deals, T, K, IncidenceOptions())
    p_late = a2 / (a2 + b2)
    p_early = (a1 + r * p_late) / (a1 + b1 + r)
    late, early = table.stages[("A", "Late")], table.stages[("A", "Early")]
    assert late.p_win == pytest.approx(p_late, abs=0.03)  # 0.667
    assert early.p_win == pytest.approx(p_early, abs=0.03)  # 0.579
    for day in (20, 60, 120):
        want = p_late * (1 - np.exp(-(a2 + b2) * day))
        assert late.timing.cdf(day) * late.timing.identified_win_mass == pytest.approx(
            want, abs=0.03
        )
    # a cell inherits its stage's truth: age adds nothing when hazards are memoryless
    young = table.cells[("A", "Early", "0-90d")]
    assert young.p_win == pytest.approx(p_early, abs=0.04)
    assert late.n > 500 and early.effective_n > 500


# ---- review round: joint incidence, stock sampling, clocks, support ----------------------


def test_losses_timing_is_part_of_the_payload_not_one_minus_p_win():
    """Same win incidence, same loss count; losses on day 10 versus day 300."""
    wins = [(20, WIN)] * 100
    early = aalen_johansen(sample(wins + [(10, LOSS)] * 100), 365, 5)
    late = aalen_johansen(sample(wins + [(300, LOSS)] * 100), 365, 5)
    assert early.p_win == pytest.approx(late.p_win)
    assert early.losses == late.losses
    assert early.incidence.loss_by(30) == pytest.approx(
        1.0 - early.incidence.win_by(30) - early.incidence.survival_by(30)
    )
    assert early.incidence.loss_by(30) == pytest.approx(0.5)
    assert late.incidence.loss_by(30) == pytest.approx(0.0)
    assert early.incidence != late.incidence or not np.allclose(
        early.incidence.loss, late.incidence.loss
    )
    for est in (early, late):  # jointly consistent on every supported day
        inc = est.incidence
        total = np.asarray(inc.win) + np.asarray(inc.loss) + np.asarray(inc.survival)
        assert np.allclose(total, 1.0)


def test_incidence_beyond_the_support_is_unidentified_with_the_supported_lower_bound():
    from engine.harness.planning.assumptions import Unestimated

    rows = [(5, WIN)] * 30 + [(8, LOSS)] * 30 + [(50, WIN)] * 3
    est = aalen_johansen(sample(rows), horizon_days=100, min_at_risk=5)
    assert est.support_end == 8
    assert est.survival_at_support == pytest.approx(3 / 63)
    assert est.timing.identified_win_mass == pytest.approx(30 / 63)
    assert est.timing.unidentified_mass == pytest.approx(3 / 63)
    assert est.incidence.win_by(8) == pytest.approx(30 / 63)
    beyond = est.incidence.win_by(60)
    assert isinstance(beyond, Unestimated) and beyond.status == "unidentified"
    assert beyond.lower_bound == pytest.approx(30 / 63)
    assert est.p_win_horizon is None  # the horizon (100) lies beyond the support


def test_ten_deals_all_censored_at_day_ten_identify_nothing_past_day_ten():
    from engine.harness.planning.assumptions import Unestimated

    est = aalen_johansen(sample([(10, CENS)] * 10), horizon_days=365, min_at_risk=5)
    assert est.support_end == 10
    assert est.incidence.win_by(10) == 0.0  # nothing happened in the days observed
    got = est.incidence.win_by(100)
    assert isinstance(got, Unestimated) and got.lower_bound == 0.0
    assert est.timing is None  # no wins identified, so no timing
    assert est.p_win_horizon is None


def test_the_stock_in_a_cell_is_what_is_estimated_not_one_row_per_deal():
    """Equal monthly inflows of 30-day winners and 90-day losers: the open stock holds about three
    long deals per short one, so a deal open in the cell wins about a quarter of the time."""
    rng = np.random.default_rng(31)
    n = 20_000
    short = rng.random(n) < 0.5
    created = np.datetime64("2023-01-01") + rng.integers(0, 900, n) * D
    win = np.where(short, 30.0, 1e9)
    loss = np.where(short, 1e9, 90.0)
    deals = make_deals(
        created=created,
        lane=np.zeros(n, dtype=int),
        win_t=win,
        loss_t=loss,
        world_end=T,
    )
    est = estimate_incidence(deals, T, K, IncidenceOptions()).stages[("A", "Early")]
    assert est.p_win == pytest.approx(
        0.25, abs=0.03
    )  # first-landmark sampling gives about 0.5


def test_event_time_is_the_effective_close_date_not_the_observed_transition():
    import dataclasses

    deals = tiny()
    # deal 0 is recorded closed (observed transition) on 2026-01-05 but its CloseDate is 2025-12-20
    spell_end = deals.spell_end.copy()
    close = deals.spell_close_date.copy()
    rec = deals.spell_end_recorded_at.copy()
    spell_end[0] = np.datetime64("2026-01-05")
    close[0] = np.datetime64("2025-12-20")
    rec[0] = np.datetime64("2026-01-05T00:00:00")
    deals = dataclasses.replace(
        deals, spell_end=spell_end, spell_close_date=close, spell_end_recorded_at=rec,
        spell_outcome=np.array([1, 0, 2], dtype=np.int8),
        observed_to=np.full(3, np.datetime64("2026-01-10")),
    )  # fmt: skip
    obs = observe(
        deals,
        np.datetime64("2026-01-01"),
        "2026-01-10T00:00:00Z",
        IncidenceOptions(recency_months=12),
    )
    assert by_deal(obs, "2025-12-01")[0][1:] == (
        19,
        WIN,
    )  # to the effective close, not 35 days to the transition
    assert by_deal(obs, "2025-11-01")[0][1:] == (49, WIN)


def test_a_closing_not_recorded_by_k_is_not_known_whatever_its_effective_date():
    import dataclasses

    deals = tiny()
    rec = deals.spell_end_recorded_at.copy()
    rec[0] = np.datetime64("2026-03-01T00:00:00")
    late = dataclasses.replace(deals, spell_end_recorded_at=rec)
    obs = observe(late, TT, "2025-07-01T00:00:00Z", opts())
    assert by_deal(obs, "2025-03-01")[0][2] == CENS


def test_the_newest_days_before_k_are_censored_by_the_recording_lag():
    rng = np.random.default_rng(2)
    n = 6000
    win, loss = gamma_exp_latents(rng, n, win_mean=40.0, loss_mean=40.0)
    created = np.datetime64("2024-01-01") + rng.integers(0, 500, n) * D
    deals = make_deals(
        created=created,
        lane=np.zeros(n, dtype=int),
        win_t=win,
        loss_t=loss,
        world_end=T,
        close_lag=20,
    )
    table = estimate_incidence(deals, T, K, IncidenceOptions(recency_months=12))
    assert table.recording_lag_days == pytest.approx(
        20.0
    )  # the declared 95th percentile of recorded minus effective
    assert table.censor_date == np.datetime64("2025-06-30") - 20 * D
    off = estimate_incidence(
        deals, T, K, IncidenceOptions(recency_months=12, lag_quantile=None)
    )
    assert off.recording_lag_days is None and off.censor_date == T


def test_the_creation_lane_is_the_lane_known_at_creation_never_a_later_correction():
    import dataclasses

    deals = tiny()
    lane_deal = np.array([0, 0, 1, 2])
    deals = dataclasses.replace(
        deals,
        lane_deal=lane_deal,
        lane_index=np.array([0, 1, 0, 1]),  # deal 0: A at creation, corrected to B in March
        lane_valid_from=np.array(["2025-01-01", "2025-01-01", "2025-01-01", "2025-01-01"], dtype="datetime64[D]"),
        lane_recorded_at=np.array(["2025-01-01", "2025-03-01", "2025-01-01", "2025-01-01"], dtype="datetime64[s]"),
    )  # fmt: skip
    table = estimate_incidence(
        deals,
        TT,
        "2025-07-01T00:00:00Z",
        IncidenceOptions(recency_months=7, lag_quantile=None),
    )
    assert (
        table.creation["A"].n == 2 and table.creation["B"].n == 1
    )  # deal 0 stays in A
    assert table.creation_lane_fallbacks == 0


def test_a_creation_lane_known_only_after_creation_falls_back_to_the_first_known_and_says_so():
    import dataclasses

    deals = tiny()
    deals = dataclasses.replace(
        deals,
        lane_recorded_at=np.array(
            ["2025-02-01", "2025-01-01", "2025-01-01"], dtype="datetime64[s]"
        ),
    )
    table = estimate_incidence(
        deals,
        TT,
        "2025-07-01T00:00:00Z",
        IncidenceOptions(recency_months=7, lag_quantile=None),
    )
    assert table.creation["A"].n == 2
    assert table.creation_lane_fallbacks == 1
