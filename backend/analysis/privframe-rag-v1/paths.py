"""Where the privframe-rag-v1 analysis scripts read and write.

The scripts live in the repository; the records they read (runs, cases) and the JSON they write stay under data/,
which is not in git. Run a script from backend/: uv run --no-sync --group models python analysis/privframe-rag-v1/<script>.py
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DATA = REPO / "data"
CASES = DATA / "cases"
SETS = DATA / "evalruns"
EVAL = SETS / "privframe-rag-v1"  # the set's records: runs/<label>.jsonl and the stage summaries
RUNS = EVAL / "runs"
OUT = EVAL / "analysis"  # what these scripts write
GOLD = REPO / "evalsets" / "privframe-rag-v1"
