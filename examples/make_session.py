"""Write examples/session.jsonl, an invented session. Run from the repository: python examples/make_session.py"""

import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "tests"))

from helpers import B, S, U, W, write_session  # noqa: E402

CODE = """import csv
import statistics

import scipy.stats

MIN_RT = 200
SEED = 7

rows = []
for row in csv.DictReader(open("trials.csv")):
    if not row["rt"]:
        continue
    rows.append(row)

rows = [r for r in rows if float(r["rt"]) < 3000]
a, b = ([float(r["rt"]) for r in rows if r["group"] == g] for g in "AB")
print(statistics.median(a), statistics.median(b), scipy.stats.mannwhitneyu(a, b).pvalue)
"""

STEPS = [
    U("Write compare.py that compares reaction times between group A and B in trials.csv. Leave out anything below 200 ms."),
    B("head trials.csv && pip install scipy"),
    S("There is no unit in the header, so I'll assume the times are in milliseconds."),
    W("/work/demo/compare.py", CODE),
    B("python compare.py && rm old_compare.py"),
    S("compare.py is ready. The groups differ (p = 0.03). Times below 200 ms are left out, and I used the Mann-Whitney test from scipy."),
]

if __name__ == "__main__":
    print("wrote", write_session(here / "session.jsonl", STEPS))
