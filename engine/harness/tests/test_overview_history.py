"""The history block of the screen document: weekly activity, open balances and the quarter pipeline bridge.

Hand-built deals only: every rule is exercised on a few deals whose answers are worked out by hand, with no company
generated and no evidence store loaded."""

from datetime import date, timedelta

from engine.harness.scripts import overview_data as od

D = date.fromisoformat
FY_START, AS_OF = D("2025-02-01"), D("2025-07-31")
KNOWN_LANE = D("2025-01-01")
QUARTER = (D("2025-05-01"), D("2025-07-31"))


def deal(oid, events, points, lane=KNOWN_LANE):
    """`events` are (day, kind) that change the open stock; `points` are (day, amount in dollars, close date)."""
    return od.Deal(
        oid,
        tuple((D(d), k) for d, k in events),
        tuple((D(d), None if a is None else a * 100, c and D(c)) for d, a, c in points),
        () if lane is None else ((lane, None),),
    )


def world(*deals):
    return {x.id: x for x in deals}


# ---- weeks ---------------------------------------------------------------------------------------


def test_weeks_run_monday_to_sunday_clipped_to_the_window_and_cover_every_day_once():
    spans = od.weeks(FY_START, AS_OF)
    assert spans[0] == (D("2025-02-01"), D("2025-02-02"))  # a Saturday and a Sunday
    assert spans[1] == (D("2025-02-03"), D("2025-02-09"))
    assert spans[-1] == (
        D("2025-07-28"),
        D("2025-07-31"),
    )  # the as-of date ends the last week
    days = [a + timedelta(days=i) for a, b in spans for i in range((b - a).days + 1)]
    assert days == [
        FY_START + timedelta(days=i) for i in range((AS_OF - FY_START).days + 1)
    ]


def test_a_window_that_ends_on_a_sunday_has_no_partial_week_at_the_end():
    assert od.weeks(D("2025-02-03"), D("2025-02-16")) == [
        (D("2025-02-03"), D("2025-02-09")),
        (D("2025-02-10"), D("2025-02-16")),
    ]


def test_months_clip_to_the_window():
    spans = od.months(D("2025-02-01"), D("2025-04-10"))
    assert spans == [
        ("2025-02", D("2025-02-01"), D("2025-02-28")),
        ("2025-03", D("2025-03-01"), D("2025-03-31")),
        ("2025-04", D("2025-04-01"), D("2025-04-10")),
    ]


# ---- what a deal was on a day --------------------------------------------------------------------


def test_a_deal_has_the_status_its_last_event_left_it_in_at_the_end_of_the_day():
    d = deal(
        "A",
        [
            ("2025-03-01", "admission"),
            ("2025-04-01", "win"),
            ("2025-05-01", "reopened"),
            ("2025-06-01", "deleted"),
        ],
        [("2025-03-01", 100, "2025-04-15")],
    )
    assert d.status_on(D("2025-02-28")) is None  # not yet created
    assert d.status_on(D("2025-03-01")) == "open"  # the day of an event counts
    assert d.status_on(D("2025-04-01")) == "won"
    assert d.status_on(D("2025-05-01")) == "open"
    assert d.status_on(D("2025-06-30")) == "deleted"


def test_amount_and_close_date_are_the_latest_change_on_or_before_the_day_and_a_missing_amount_stays_missing():
    d = deal(
        "A",
        [("2025-03-01", "admission")],
        [
            ("2025-03-01", None, "2025-04-15"),
            ("2025-03-10", 500, None),
            ("2025-03-10", 700, "2025-05-02"),
        ],
    )
    assert d.amount_on(D("2025-03-05")) is None and d.close_on(D("2025-03-05")) == D(
        "2025-04-15"
    )
    assert (
        d.amount_on(D("2025-03-10")) == 70000
    )  # the later change of the same day wins
    assert d.close_on(D("2025-03-10")) == D("2025-05-02")
    assert d.amount_on(D("2025-02-01")) is None


# ---- weekly activity -----------------------------------------------------------------------------


def latest(oid, stage, closed, dollars):
    return od.Latest(oid, stage, D(closed), None if dollars is None else dollars * 100)


def test_daily_activity_counts_admissions_wins_losses_and_bookings_by_day_and_keeps_missing_amounts_apart():
    deals = world(
        deal("A", [("2025-03-03", "admission")], [("2025-03-03", 100, "2025-04-01")]),
        deal("B", [("2025-03-03", "admission")], [("2025-03-03", None, "2025-04-01")]),
        deal("C", [("2025-03-04", "admission")], [("2025-03-05", 300, "2025-04-01")]),
    )
    admitted = {"A": D("2025-03-03"), "B": D("2025-03-03"), "C": D("2025-03-04")}
    rows = [
        latest("A", "Closed Won", "2025-03-05", 150),
        latest("B", "Closed Won", "2025-03-05", None),
        latest("C", "Closed Lost", "2025-03-06", 300),
        latest("X", "Closed Won", "2025-01-15", 999),  # before the window
        latest("Y", "Closed Won", "2025-08-15", 999),  # after the as-of date
        latest("Z", "Prospecting", "2025-03-07", 999),  # open: neither
    ]
    daily = od.daily_activity(admitted, rows, deals, D("2025-03-01"), D("2025-03-07"))
    at = lambda series, day: getattr(daily, series)[(D(day) - D("2025-03-01")).days]
    assert (
        at("admissions", "2025-03-03") == 2
        and at("admissions_cents", "2025-03-03") == 10000
    )
    assert at("admissions_without_amount", "2025-03-03") == 1
    assert (
        at("admissions", "2025-03-04") == 1
        and at("admissions_cents", "2025-03-04") == 0
    )  # no amount yet that day
    assert at("admissions_without_amount", "2025-03-04") == 1
    assert at("won", "2025-03-05") == 2 and at("won_cents", "2025-03-05") == 15000
    assert at("won_without_amount", "2025-03-05") == 1
    assert at("lost", "2025-03-06") == 1 and at("lost_cents", "2025-03-06") == 30000
    assert sum(daily.won) == 2 and sum(daily.lost) == 1  # X, Y and Z are outside


def test_an_admission_with_no_deal_history_is_counted_with_no_amount_never_dropped():
    daily = od.daily_activity(
        {"Q": D("2025-03-02")}, [], {}, D("2025-03-01"), D("2025-03-03")
    )
    assert daily.admissions == [0, 1, 0] and daily.admissions_without_amount == [
        0,
        1,
        0,
    ]


def test_admissions_outside_the_window_are_left_out():
    daily = od.daily_activity(
        {"Q": D("2025-02-01")}, [], {}, D("2025-03-01"), D("2025-03-03")
    )
    assert sum(daily.admissions) == 0


def test_weekly_and_monthly_figures_are_sums_of_the_days_so_every_grouping_gives_the_same_total():
    start, end = D("2025-02-01"), D("2025-04-20")
    admitted = {f"O{i}": start + timedelta(days=i * 3) for i in range(25)}
    rows = [
        latest(f"W{i}", "Closed Won", str(start + timedelta(days=i * 5)), 10 + i)
        for i in range(16)
    ]
    daily = od.daily_activity(admitted, rows, {}, start, end)
    by_week = od.rollup(daily, [(a, b) for a, b in od.weeks(start, end)])
    by_month = od.rollup(daily, [(a, b) for _, a, b in od.months(start, end)])
    for series in ("admissions", "won", "won_cents"):
        assert (
            sum(w[series] for w in by_week)
            == sum(m[series] for m in by_month)
            == sum(getattr(daily, series))
        )
    assert by_week[0]["start"] == "2025-02-01" and by_week[0]["end"] == "2025-02-02"


# ---- the open balance ----------------------------------------------------------------------------


def test_the_open_balance_counts_every_open_deal_and_names_those_without_an_amount_or_a_lane():
    deals = world(
        deal("A", [("2025-03-01", "admission")], [("2025-03-01", 100, "2025-05-01")]),
        deal("B", [("2025-03-01", "admission")], [("2025-03-01", None, "2025-05-01")]),
        deal(
            "C",
            [("2025-03-01", "admission")],
            [("2025-03-01", 300, "2025-05-01")],
            lane=None,
        ),
        deal(
            "D",
            [("2025-03-01", "admission")],
            [("2025-03-01", 400, "2025-05-01")],
            lane=D("2025-04-01"),
        ),
        deal(
            "E",
            [("2025-03-01", "admission"), ("2025-03-20", "win")],
            [("2025-03-01", 500, "2025-03-20")],
        ),
        deal("F", [("2025-03-15", "admission")], [("2025-03-15", 600, "2025-05-01")]),
    )
    b = od.open_balance(deals, D("2025-03-10"))
    assert b == {
        "date": "2025-03-10",
        "count": 5,  # A to E: F does not exist yet
        "face_cents": (100 + 300 + 400 + 500)
        * 100,  # B has no amount: in the count, outside the money
        "without_amount": 1,
        "without_lane": 2,  # C has none; D's lane is known only from April
        "without_lane_face_cents": (300 + 400) * 100,
    }
    later = od.open_balance(deals, D("2025-03-25"))
    assert (
        later["count"] == 5 and later["face_cents"] == (100 + 300 + 400 + 600) * 100
    )  # E won, F created
    assert later["without_lane"] == 2
    assert (
        od.open_balance(deals, D("2025-04-02"))["without_lane"] == 1
    )  # D's lane is known by then


def test_the_open_balance_for_a_quarter_keeps_only_deals_whose_close_date_is_in_it():
    deals = world(
        deal("A", [("2025-03-01", "admission")], [("2025-03-01", 100, "2025-06-15")]),
        deal("B", [("2025-03-01", "admission")], [("2025-03-01", 200, "2025-09-15")]),
        deal("C", [("2025-03-01", "admission")], [("2025-03-01", 300, None)]),
    )
    b = od.open_balance(deals, D("2025-04-01"), QUARTER)
    assert (b["count"], b["face_cents"]) == (1, 10000)


# ---- the quarter bridge --------------------------------------------------------------------------

STAY = "2025-03-01"


def bridge_world():
    """One deal for every cause, plus the ones that must not show: opening on 2025-04-30, closing on 2025-07-31."""
    adm = [("2025-03-01", "admission")]
    return world(
        deal("new", [("2025-06-10", "admission")], [("2025-06-10", 1000, "2025-07-15")]),
        deal("won", adm + [("2025-06-20", "win")], [("2025-03-01", 2000, "2025-07-01")]),
        deal("lost", adm + [("2025-06-25", "loss")], [("2025-03-01", 500, "2025-07-01")]),
        deal("out", adm, [("2025-03-01", 300, "2025-07-01"), ("2025-06-01", 300, "2025-09-01")]),
        deal("in", adm, [("2025-03-01", 400, "2025-09-01"), ("2025-06-02", 400, "2025-07-02")]),
        deal("up", adm, [("2025-03-01", 100, "2025-07-10"), ("2025-06-05", 150, "2025-07-10")]),
        deal("down", adm, [("2025-03-01", 200, "2025-07-10"), ("2025-06-05", 120, "2025-07-10")]),
        deal("reopened", adm + [("2025-03-15", "win"), ("2025-06-01", "reopened")],
             [("2025-03-01", 700, "2025-03-15"), ("2025-06-01", 700, "2025-07-20")]),
        deal("deleted", adm + [("2025-06-15", "deleted")], [("2025-03-01", 250, "2025-07-05")]),
        deal("restored", adm + [("2025-03-10", "deleted"), ("2025-06-10", "reopened")],
             [("2025-03-01", 600, "2025-07-25")]),
        deal("known", adm, [("2025-03-01", 900, None), ("2025-06-03", 900, "2025-07-20")]),
        deal("unknown", adm, [("2025-03-01", 110, "2025-07-10"), ("2025-06-03", 110, None)]),
        deal("noamount", adm, [("2025-03-01", None, "2025-07-15")]),
        deal("steady", adm, [("2025-03-01", 800, "2025-07-31")]),
        deal("within", [("2025-05-10", "admission"), ("2025-06-10", "win")], [("2025-05-10", 999, "2025-06-10")]),
        deal("elsewhere", adm, [("2025-03-01", 888, "2025-12-01")]),
    )  # fmt: skip


def causes(b):
    return {c["cause"]: (c["deals"], c["cents"]) for c in b["causes"]}


def test_every_deals_whole_change_goes_to_one_cause():
    b = od.quarter_bridge(bridge_world(), QUARTER, D("2025-05-01"), AS_OF)
    assert causes(b) == {
        "new": (1, 100000),
        "won": (1, -200000),
        "lost": (1, -50000),
        "close_date_out": (1, -30000),
        "close_date_in": (1, 40000),
        "amount_increased": (1, 5000),
        "amount_decreased": (1, -8000),
        "reopened": (1, 70000),
        "deleted_or_restored": (2, -25000 + 60000),
        "close_date_known_or_unknown": (2, 90000 - 11000),
    }
    assert b["unexplained"] == {"deals": 0, "cents": 0, "items": []}


def test_the_bridge_closes_to_the_cent_and_its_endpoints_are_the_open_balances_of_the_same_population():
    deals = bridge_world()
    b = od.quarter_bridge(deals, QUARTER, D("2025-05-01"), AS_OF)
    assert (
        b["opening"]["face_cents"] + sum(c["cents"] for c in b["causes"])
        == b["closing"]["face_cents"]
    )
    assert b["closes"] is True and b["residual_cents"] == 0
    opening = od.open_balance(deals, D("2025-04-30"), QUARTER)
    closing = od.open_balance(deals, AS_OF, QUARTER)
    assert (b["opening"]["face_cents"], b["opening"]["count"]) == (opening["face_cents"], opening["count"] - opening["without_amount"])  # fmt: skip
    assert (b["closing"]["face_cents"], b["closing"]["count"]) == (closing["face_cents"], closing["count"] - closing["without_amount"])  # fmt: skip
    assert b["window"] == {"opening_date": "2025-04-30", "closing_date": "2025-07-31"}


def test_deals_without_an_amount_are_listed_beside_the_bridge_outside_the_money():
    b = od.quarter_bridge(bridge_world(), QUARTER, D("2025-05-01"), AS_OF)
    assert b["without_amount"] == {"opening": 1, "closing": 1, "deals": ["noamount"]}
    assert "noamount" not in {c["cause"] for c in b["causes"]}


def test_a_deal_that_arrived_and_left_inside_the_window_changes_nothing():
    deals = world(
        deal(
            "within",
            [("2025-05-10", "admission"), ("2025-06-10", "win")],
            [("2025-05-10", 999, "2025-06-10")],
        )
    )
    b = od.quarter_bridge(deals, QUARTER, D("2025-05-01"), AS_OF)
    assert (
        b["causes"] == []
        and b["closing"]["face_cents"] == 0 == b["opening"]["face_cents"]
    )


def test_the_next_quarter_is_bridged_over_the_same_window_as_the_current_one():
    deals = world(
        deal(
            "a",
            [("2025-03-01", "admission")],
            [("2025-03-01", 100, "2025-09-01"), ("2025-06-01", 130, "2025-09-01")],
        )
    )
    b = od.quarter_bridge(
        deals, (D("2025-08-01"), D("2025-10-31")), D("2025-05-01"), AS_OF
    )
    assert causes(b) == {"amount_increased": (1, 3000)}


def test_a_deal_no_rule_can_explain_is_counted_as_unexplained_and_the_bridge_says_it_does_not_close_cleanly():
    class Odd(od.Deal):  # a status the rules do not know
        def status_on(self, day):
            return "mystery" if day >= D("2025-06-01") else "open"

    odd = Odd(
        "odd",
        ((D("2025-03-01"), "admission"),),
        ((D("2025-03-01"), 100, D("2025-07-01")),),
        ((D("2025-01-01"), None),),
    )
    b = od.quarter_bridge({"odd": odd}, QUARTER, D("2025-05-01"), AS_OF)
    assert (b["unexplained"]["deals"], b["unexplained"]["cents"]) == (1, -100)
    assert b["closes"] is True  # the cents are accounted for, in the open


def test_the_quarters_are_the_current_one_and_the_next_by_absolute_dates():
    current, nxt = od.quarters(AS_OF)
    assert current == ("FY2025 Q2", D("2025-05-01"), D("2025-07-31"))
    assert nxt == ("FY2025 Q3", D("2025-08-01"), D("2025-10-31"))
    assert od.quarters(D("2026-01-15"))[0] == (
        "FY2025 Q4",
        D("2025-11-01"),
        D("2026-01-31"),
    )
    assert od.quarters(D("2026-01-15"))[1] == (
        "FY2026 Q1",
        D("2026-02-01"),
        D("2026-04-30"),
    )


# ---- the block -----------------------------------------------------------------------------------


def test_the_history_block_carries_its_basis_weekly_months_balances_and_both_bridges():
    deals = bridge_world()
    block = od.history_block(
        {"admitted": {"new": D("2025-06-10")}, "latest": [latest("won", "Closed Won", "2025-06-20", 2000)], "deals": deals},
        FY_START, AS_OF,
    )  # fmt: skip
    assert block["basis"].startswith(
        "rebuilt from the record as known on the as-of date"
    )
    assert block["scope"] == "new-business"
    assert block["window"] == {"start": "2025-02-01", "as_of": "2025-07-31"}
    assert [w["end"] for w in block["weeks"]][-1] == "2025-07-31"
    assert [m["month"] for m in block["monthly"]] == [
        "2025-02",
        "2025-03",
        "2025-04",
        "2025-05",
        "2025-06",
        "2025-07",
    ]
    assert len(block["open_balance"]["weeks"]) == len(block["weeks"])
    assert block["open_balance"]["as_of"]["date"] == "2025-07-31"
    assert [b["quarter"]["label"] for b in block["bridges"]] == [
        "FY2025 Q2",
        "FY2025 Q3",
    ]
    assert (
        block["daily"]["start"] == "2025-02-01"
        and len(block["daily"]["won"]) == (AS_OF - FY_START).days + 1
    )
    assert set(block["series"]) >= {"admissions", "won", "lost", "bookings"}


def test_the_open_balance_at_a_week_end_is_the_balance_of_the_last_day_of_the_week():
    deals = bridge_world()
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": deals}, FY_START, AS_OF
    )
    week = next(w for w in block["open_balance"]["weeks"] if w["date"] == "2025-06-22")
    assert week == od.open_balance(deals, D("2025-06-22"))


def test_the_block_says_weekly_won_and_lost_are_by_each_deals_latest_outcome_the_funnels_rule():
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": bridge_world()}, FY_START, AS_OF
    )
    basis = block["activity_basis"]
    for phrase in (
        "latest recorded outcome",
        "effective close date",
        "reopened afterwards is not counted as lost in the earlier week",
        "the Funnel's rule",
    ):
        assert phrase in basis


# ---- the bridge says what it counts --------------------------------------------------------------


def test_an_amount_that_becomes_known_or_stops_being_known_is_its_own_cause_not_an_increase():
    adm = [("2025-03-01", "admission")]
    deals = world(
        deal("first", adm, [("2025-03-01", None, "2025-07-10"), ("2025-06-05", 500, "2025-07-10")]),
        deal("lapsed", adm, [("2025-03-01", 300, "2025-07-10"), ("2025-06-05", None, "2025-07-10")]),
        deal("up", adm, [("2025-03-01", 100, "2025-07-10"), ("2025-06-05", 150, "2025-07-10")]),
        deal("down", adm, [("2025-03-01", 200, "2025-07-10"), ("2025-06-05", 120, "2025-07-10")]),
    )  # fmt: skip
    b = od.quarter_bridge(deals, QUARTER, D("2025-05-01"), AS_OF)
    assert causes(b) == {
        "amount_first_recorded": (1, 50000),
        "amount_no_longer_recorded": (1, -30000),
        "amount_increased": (1, 5000),
        "amount_decreased": (1, -8000),
    }
    labels = {c["cause"]: c["label"] for c in b["causes"]}
    assert labels["amount_first_recorded"] == "Amount first recorded"
    assert labels["amount_no_longer_recorded"] == "Amount no longer recorded"
    assert b["closes"] is True


def test_a_close_date_move_discloses_how_many_of_its_deals_also_changed_amount_outside_the_arithmetic():
    adm = [("2025-03-01", "admission")]
    deals = world(
        deal("out", adm, [("2025-03-01", 300, "2025-07-01"), ("2025-06-01", 300, "2025-09-01")]),
        deal("out_and_up", adm, [("2025-03-01", 300, "2025-07-01"), ("2025-06-01", 350, "2025-09-01")]),
        deal("in_and_down", adm, [("2025-03-01", 400, "2025-09-01"), ("2025-06-02", 100, "2025-07-02")]),
        deal("up", adm, [("2025-03-01", 100, "2025-07-10"), ("2025-06-05", 150, "2025-07-10")]),
    )  # fmt: skip
    b = od.quarter_bridge(deals, QUARTER, D("2025-05-01"), AS_OF)
    by = {c["cause"]: c for c in b["causes"]}
    # the whole change of a moved deal is under the move: the amount change is not split out of it
    assert (by["close_date_out"]["deals"], by["close_date_out"]["cents"]) == (2, -60000)
    assert by["close_date_out"]["amount_differs"] == {"deals": 1, "cents": 5000}
    assert (by["close_date_in"]["deals"], by["close_date_in"]["cents"]) == (1, 10000)
    assert by["close_date_in"]["amount_differs"] == {"deals": 1, "cents": -30000}
    assert "amount_differs" not in by["amount_increased"]
    assert b["closes"] is True  # the disclosure is outside the bridge arithmetic


def test_the_bridge_basis_states_the_precedence_and_what_won_and_lost_are_valued_at():
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": bridge_world()}, FY_START, AS_OF
    )
    basis = block["bridge_basis"]
    for phrase in (
        "one cause",
        "in this order",
        "opening deals that closed",
        "amount on record at the opening date",
        "rather than booked dollars",
        "whole change under the move",
    ):
        assert phrase in basis
    assert block["bridge_precedence"] == [c for c in od.CAUSES]


def test_a_deal_that_lost_its_lane_coverage_counts_as_with_a_lane_in_the_weeks_it_was_covered():
    covered = deal(
        "c",
        [("2025-03-01", "admission")],
        [("2025-03-01", 100, "2025-09-01")],
        lane=None,
    )
    covered = od.Deal(covered.id, covered.events, covered.points, ((D("2025-01-01"), D("2025-05-01")),))  # fmt: skip
    deals = world(covered)
    assert od.open_balance(deals, D("2025-04-30"))["without_lane"] == 0
    after = od.open_balance(deals, D("2025-05-01"))
    assert after["without_lane"] == 1 and after["without_lane_face_cents"] == 10000
