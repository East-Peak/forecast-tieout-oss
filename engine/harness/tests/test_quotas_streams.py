"""The quotas' one draw comes from a new keyed stream; nothing in the quotas uses another one."""

import re
from pathlib import Path

from engine.harness.synth.rng import QUOTA_KEYS, SALES_ORG_KEYS, Streams

SYNTH = Path(__file__).resolve().parents[1] / "synth"


def test_the_quota_key_is_new_and_used_only_by_the_quotas():
    assert QUOTA_KEYS == ("quota_over",) and not set(QUOTA_KEYS) & set(SALES_ORG_KEYS)
    for path in SYNTH.glob("*.py"):
        if path.name not in ("quotas.py", "rng.py"):
            assert not re.search(
                r"""(rng|uniform)\(\s*["']quota_over["']""", path.read_text()
            ), path.name


def test_every_draw_in_the_quotas_is_the_new_key_and_no_vector_is_extended():
    text = (SYNTH / "quotas.py").read_text()
    assert set(re.findall(r"""(?:rng|uniform)\(\s*["'](\w+)["']""", text)) == set(
        QUOTA_KEYS
    )
    assert "random(" not in text and ".rng(" not in text


def test_the_draw_is_reproducible_and_unrelated_to_the_other_extension_streams():
    assert Streams(3).uniform("quota_over") == Streams(3).uniform("quota_over")
    assert Streams(3).uniform("quota_over") != Streams(3).uniform("industry", 5)
