"""The second-shape script's pure parts: the actual from the full file and the run-rate baseline."""

from datetime import date

import numpy as np
import pytest

from engine.harness.adapters.maven_crm.convert import write_extract
from engine.harness.scripts import second_shape as ss

from .maven_support import write_dataset

T = date(2017, 6, 30)


def test_actual_bookings_are_the_won_values_closing_after_t_by_office(tmp_path):
    data = write_dataset(tmp_path / "data")
    got = ss.actual_bookings(data, date(2017, 6, 30), date(2017, 12, 31))
    # W5 (Bo, East) 1000 on 07-15 and W6 (Cy, West) 3800 on 08-01; W4 closed on 06-30 itself
    assert got == {"East": 1000.0, "West": 3800.0}


def test_actual_bookings_respect_the_end_date(tmp_path):
    data = write_dataset(tmp_path / "data")
    got = ss.actual_bookings(data, date(2017, 6, 30), date(2017, 7, 31))
    assert got == {"East": 1000.0}


def test_run_rate_is_the_mean_month_since_the_first_booking_times_the_months_left():
    monthly = np.array([[0.0, 0.0, 100.0, 300.0], [0.0, 0.0, 0.0, 200.0]])
    # months with no booking in any lane before the data starts are not history
    assert ss.run_rate(monthly, 6).tolist() == [1200.0, 600.0]


def test_run_rate_uses_only_the_trailing_twelve_months():
    monthly = np.array([[1000.0] * 2 + [10.0] * 12])
    assert ss.run_rate(monthly, 1).tolist() == [10.0]


def test_run_rate_of_no_bookings_is_zero():
    assert ss.run_rate(np.zeros((2, 3)), 4).tolist() == [0.0, 0.0]


def test_the_lane_s_segment_is_read_from_its_key():
    assert ss.segment_of("segment=East;source=Unknown") == "East"


def test_the_whole_script_runs_on_the_invented_folder(tmp_path, capsys):
    data = write_dataset(tmp_path / "data")
    assert (
        ss.main([str(data), "--as-of", "2017-06-30", "--workdir", str(tmp_path / "w")])
        == 0
    )
    out = capsys.readouterr().out
    assert "as of 2017-06-30" in out and "trailing run rate" in out
    assert "East" in out and "West" in out and "TOTAL" in out
    assert "[fallback_input]" in out  # the engine says what it filled from priors


def test_the_forecast_reads_the_extract_alone(tmp_path):
    data = write_dataset(tmp_path / "data")
    extract = write_extract(data, tmp_path / "w", T)
    snap, fc, dist = ss.forecast_from(extract, T, draws=0, seed=7)
    assert snap.lanes == ("segment=East;source=Unknown", "segment=West;source=Unknown")
    assert dist is None and fc.months[0] == "2017-07"


def test_a_mid_month_as_of_is_refused_with_the_reason(tmp_path, capsys):
    data = write_dataset(tmp_path / "data")
    with pytest.raises(SystemExit) as stop:
        ss.main([str(data), "--as-of", "2017-06-15"])
    assert stop.value.code == 2
    assert "month end" in capsys.readouterr().err


def test_a_month_end_as_of_is_accepted(tmp_path):
    data = write_dataset(tmp_path / "data")
    args = ["--as-of", "2017-06-30", "--workdir", str(tmp_path / "w")]
    assert ss.main([str(data), *args]) == 0
