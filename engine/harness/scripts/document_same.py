"""Is a rebuilt screen document the committed one?

    python -m engine.harness.scripts.document_same REBUILT COMMITTED

Everything is compared exactly (keys, order of lists, text, integers, types) except two things: the commit the document
names, and floats, which two machines with different processors compute to different last bits. A float matches within
one part in a billion, or within a billionth in absolute terms. Each difference is named by its path; exit status 1 if any.
"""

import json
import math
import sys
from pathlib import Path

TOLERANCE = 1e-9


def differences(new, old) -> list[str]:
    new, old = ({**d, "meta": {k: v for k, v in d.get("meta", {}).items() if k != "commit"}} if "meta" in d else d for d in (new, old))  # fmt: skip
    out: list[str] = []
    _walk(new, old, "", out)
    return sorted(out)


def _walk(a, b, path: str, out: list[str]) -> None:
    if type(a) is not type(b):
        out.append(path)
    elif isinstance(a, dict):
        for k in a.keys() | b.keys():
            here = f"{path}/{k}" if path else str(k)
            if k in a and k in b:
                _walk(a[k], b[k], here, out)
            else:
                out.append(here)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(path)
        else:
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                _walk(x, y, f"{path}/{i}", out)
    elif isinstance(a, float):
        same = (math.isnan(a) and math.isnan(b)) or math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=TOLERANCE)  # fmt: skip
        if not same:
            out.append(path)
    elif a != b:
        out.append(path)


def main(argv=None) -> int:
    rebuilt, committed = (
        json.loads(Path(p).read_text()) for p in (argv or sys.argv[1:])[:2]
    )
    found = differences(rebuilt, committed)
    print(f"{len(found)} differences" + "".join(f"\n  {p}" for p in found[:50]))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
