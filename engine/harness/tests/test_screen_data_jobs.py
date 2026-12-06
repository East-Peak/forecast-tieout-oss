"""The `--jobs` option of the screen script: how the worker count is chosen and that it reaches the reruns."""

from engine.harness.scripts import screen_data as sd
from engine.harness.tests.sensitivity_support import Workers


def test_the_flag_wins_then_ft_jobs_then_the_cores_capped():
    assert sd.resolve_jobs(3, {"FT_JOBS": "5"}, cpus=16) == 3
    assert sd.resolve_jobs(None, {"FT_JOBS": "5"}, cpus=16) == 5
    assert sd.resolve_jobs(None, {}, cpus=4) == 4
    assert sd.resolve_jobs(None, {}, cpus=64) == sd.MAX_DEFAULT_JOBS
    assert sd.resolve_jobs(None, {}, cpus=None) == 1


def test_a_worker_count_below_one_is_refused():
    for bad in (0, -2):
        try:
            sd.resolve_jobs(bad, {}, cpus=8)
        except ValueError as e:
            assert "at least 1" in str(e)
        else:
            raise AssertionError("accepted")
    try:
        sd.resolve_jobs(None, {"FT_JOBS": "many"}, cpus=8)
    except ValueError as e:
        assert "FT_JOBS" in str(e)
    else:
        raise AssertionError("accepted")


def test_the_flag_is_parsed_and_defaults_to_nothing_so_the_environment_can_speak():
    ns = sd.parser().parse_args(
        [
            "--variant",
            sd.VARIANTS[0],
            "--seed",
            "1",
            "--workdir",
            "w",
            "--out",
            "o",
            "--jobs",
            "1",
        ]
    )
    assert ns.jobs == 1
    ns = sd.parser().parse_args(
        ["--variant", sd.VARIANTS[0], "--seed", "1", "--workdir", "w", "--out", "o"]
    )
    assert ns.jobs is None


def test_the_script_reestimator_pickles_by_reference():
    import pickle

    assert pickle.loads(pickle.dumps(sd.Reestimate())) == sd.Reestimate()
    assert Workers  # the support module imports in a worker
