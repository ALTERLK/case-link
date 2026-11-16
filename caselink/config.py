"""Cross-community split. No question-level shuffle across sets."""

from pathlib import Path

FIT = ("android", "english", "programmers", "webmasters")
CAL = ("gaming", "stats")
HOLDOUT = ("gis", "mathematica", "physics", "tex", "unix", "wordpress")
ALL = FIT + CAL + HOLDOUT
SPLITS = {"fit": FIT, "cal": CAL, "holdout": HOLDOUT, "all": ALL}
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work"
DATA = WORK / "data"
MODEL = WORK / "encoder"
SCORER = WORK / "quora"
OUTPUT = ROOT / "reports"
