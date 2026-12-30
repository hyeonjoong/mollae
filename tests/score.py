"""Score the tool on the labelled sets: python tests/score.py [a|b|c] [-v]"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from helpers import write_session

from mollae.analyse import analyse
from mollae.transcript import read


def score(cases: list, folder: Path, show: bool = False) -> dict:
    hit = extra = missed = told_right = 0
    for name, steps, wanted in cases:
        found = analyse(read(write_session(folder / "s.jsonl", steps)), standing="").decisions
        left = list(wanted)
        for d in found:
            match = next((w for w in left if w[0].lower() in d.text.lower()), None)
            if match is None:
                extra += 1
                if show:
                    print(f"extra   [{name}] {d.kind}: {d.text}")
                continue
            left.remove(match)
            hit += 1
            told_right += (d.told == "final") == match[1]
            if show and (d.told == "final") != match[1]:
                print(f"told?   [{name}] {d.text}: {d.told}")
        missed += len(left)
        if show:
            for w in left:
                print(f"missed  [{name}] {w[0]}")
    return {
        "cases": len(cases),
        "labels": hit + missed,
        "found": hit + extra,
        "right": hit,
        "told_right": told_right,
        "precision": round(hit / max(1, hit + extra), 3),
        "recall": round(hit / max(1, hit + missed), 3),
    }


if __name__ == "__main__":
    import cases_a
    import cases_b
    import cases_c

    sets = {"a": cases_a.CASES, "b": cases_b.CASES, "c": cases_c.CASES}
    with tempfile.TemporaryDirectory() as t:
        for k, v in sets.items():
            if k in sys.argv[1:] or not set(sets) & set(sys.argv[1:]):
                print(k, score(v, Path(t), "-v" in sys.argv))
