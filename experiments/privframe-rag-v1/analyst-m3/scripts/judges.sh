#!/bin/zsh
# Design 38: every judge of the main measurement, as soon as the measurement has finished.
# The judges only wait on the OpenAI API, so they run side by side as separate processes:
#   1. issue judge (base runs) · issue judge (variant runs) · fact judge, at the same time
#   2. diag-v1, which reads the issue verdicts, with 8 calls at once
# Usage (repository root): zsh experiments/privframe-rag-v1/analyst-m3/scripts/judges.sh
set -u
ROOT=${0:A:h:h:h:h:h}
LOGS=$ROOT/experiments/privframe-rag-v1/analyst-m3/38-records/measurement/logs
LABELS=(--label m3-m2a --label m3-p1 --label m3-p2 --label m3-p3 --label m3-p4 --label m3-p5)
cd $ROOT/backend

while pgrep -f "bin/privframe-eval fork-run" > /dev/null; do sleep 30; done
echo "$(date -u +%FT%TZ) 측정 끝 · 판정 시작" >> $LOGS/judges.log

uv run --no-sync --group models python -m privframe.harness.issuejudge judge $LABELS --yes > $LOGS/judge-issue-base.out 2>&1 &
uv run --no-sync --group models python -m privframe.harness.issuejudge judge $LABELS --variants --file issue-judge.29.json --yes > $LOGS/judge-issue-variants.out 2>&1 &
uv run --no-sync --group models python -m privframe.harness.factjudge judge $LABELS --yes > $LOGS/judge-facts.out 2>&1 &
wait
echo "$(date -u +%FT%TZ) 쟁점 · 사실 판정 끝" >> $LOGS/judges.log

cd $ROOT
uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/diag_judge.py \
  m3-m2a m3-p1 m3-p2 m3-p3 m3-p4 m3-p5 --workers 8 --yes > $LOGS/judge-diag.out 2>&1
echo "$(date -u +%FT%TZ) diag-v1 끝" >> $LOGS/judges.log
