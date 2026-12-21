"""Where the privframe-rag-v1 analysis scripts read and write.

The scripts live in the repository; the records they read (runs, cases) and the JSON they write stay under data/,
which is not in git. Run from the repository root: uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/<script>.py
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
EXPERIMENT = REPO / "experiments" / "privframe-rag-v1"
DATA = REPO / "data"
CASES = DATA / "cases"
SETS = DATA / "evalruns"
EVAL = SETS / "privframe-rag-v1"  # the set's records: runs/<label>.jsonl and the stage summaries
RUNS = EVAL / "runs"
OUT = EVAL / "analysis"  # what these scripts write
GOLD = REPO / "evalsets" / "privframe-rag-v1"
