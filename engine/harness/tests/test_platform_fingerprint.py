"""The platform fingerprint's pure helpers: hashing, rounding and the walk over objects."""

import dataclasses

import numpy as np

from engine.harness.scripts import platform_fingerprint as pf


def by_name(records):
    return {r["name"]: r for r in records}


def test_rounding_to_nine_digits_ignores_last_bit_noise_but_not_real_change():
    a = np.array([1.0, 123456.789012345, 1e-7, -2.5])
    nudged = np.nextafter(a, np.inf)
    assert pf.array_record("x", a)["sha"] != pf.array_record("x", nudged)["sha"]
    assert pf.array_record("x", a)["sha9"] == pf.array_record("x", nudged)["sha9"]
    moved = a * (1 + 1e-6)
    assert pf.array_record("x", a)["sha9"] != pf.array_record("x", moved)["sha9"]


def test_array_record_has_shape_dtype_and_aggregates_for_floats_only():
    f = pf.array_record("f", np.arange(6, dtype=float).reshape(2, 3))
    assert (f["shape"], f["dtype"], f["sum"], f["min"], f["max"]) == (
        [2, 3],
        "float64",
        15.0,
        0.0,
        5.0,
    )
    i = pf.array_record("i", np.arange(4))
    assert "sum" not in i and "sha9" not in i and i["shape"] == [4]


def test_nan_and_empty_arrays_are_recorded_without_failing():
    r = pf.array_record("n", np.array([np.nan, 1.0, np.inf]))
    assert r["sum"] is None or r["sum"] != r["sum"] or r["sum"] == float("inf")
    assert pf.array_record("e", np.empty((0, 3)))["shape"] == [0, 3]


def test_equal_arrays_in_different_layouts_hash_alike():
    a = np.arange(12.0).reshape(3, 4)
    assert (
        pf.array_record("a", a)["sha"]
        == pf.array_record("a", np.asfortranarray(a))["sha"]
    )


def test_walk_follows_dataclasses_mappings_and_sequences_in_a_stable_order():
    @dataclasses.dataclass
    class Inner:
        w: np.ndarray
        label: str

    @dataclasses.dataclass
    class Outer:
        inner: Inner
        parts: tuple
        table: dict
        scale: float
        missing: object = None

    obj = Outer(
        Inner(np.array([1.0, 2.0]), "a"),
        (np.array([3, 4]), 5),
        {"b": np.array([1.5]), "a": 2},
        0.1 + 0.2,
    )
    names = [r["name"] for r in pf.walk("o", obj)]
    assert names == [
        "o.inner.w",
        "o.inner.label",
        "o.parts[0]",
        "o.parts[1]",
        "o.table[a]",
        "o.table[b]",
        "o.scale",
        "o.missing",
    ]
    assert pf.walk("o", obj) == pf.walk("o", obj)


def test_walk_records_floats_exactly_and_to_nine_digits():
    r = by_name(pf.walk("s", {"v": 0.1 + 0.2}))["s[v]"]
    assert r["value"] == repr(0.1 + 0.2) and r["r9"] == "3.00000000e-01"


def test_walk_does_not_record_memory_addresses_for_unknown_objects():
    class Thing:
        pass

    (r,) = pf.walk("t", Thing())
    assert r["value"] == "Thing"


def test_table_record_hashes_rows_in_order_and_to_nine_digits():
    rows = [(1, "a", 0.5), (2, "b", None)]
    r = pf.table_record("t", rows)
    assert r["rows"] == 2 and r["sha"] == pf.table_record("t", list(rows))["sha"]
    assert r["sha"] != pf.table_record("t", rows[::-1])["sha"]
    nudged = [(1, "a", float(np.nextafter(0.5, 1))), (2, "b", None)]
    assert r["sha"] != pf.table_record("t", nudged)["sha"]
    assert r["sha9"] == pf.table_record("t", nudged)["sha9"]


def test_file_records_hash_every_file_under_a_folder_sorted(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "two.csv").write_text("2")
    (tmp_path / "one.csv").write_text("1")
    recs = pf.file_records("files", tmp_path)
    assert [r["name"] for r in recs] == ["files/b/two.csv", "files/one.csv"]
    assert recs[1]["bytes"] == 1 and len(recs[1]["sha"]) == 64


def test_long_sequences_of_scalars_become_one_record_with_both_hashes():
    seq = tuple(0.1 * i for i in range(1, 21))
    (r,) = pf.walk("s", seq)
    assert r["len"] == 20 and r["name"] == "s"
    nudged = tuple(float(np.nextafter(v, np.inf)) for v in seq)
    (r2,) = pf.walk("s", nudged)
    assert r["sha"] != r2["sha"] and r["sha9"] == r2["sha9"]
    assert len(pf.walk("s", seq[:3])) == 3  # short ones stay itemized


def test_search_trace_record_keeps_every_evaluation_and_its_spread():
    evals = [-10.0, -10.25, -9.5, -9.5]
    r = pf.search_record("s[3]", 4, 12.5, evals)
    assert r["evals"] == evals and r["siblings"] == 4 and r["result"] == 12.5
    assert r["spread"] == 0.75
    nudged = [float(np.nextafter(v, 0)) for v in evals]
    r2 = pf.search_record("s[3]", 4, 12.5, nudged)
    assert r["sha"] != r2["sha"] and r["sha9"] == r2["sha9"]


def test_a_search_that_never_evaluated_anything_has_zero_spread():
    assert pf.search_record("s", 1, 20.0, [])["spread"] == 0.0
