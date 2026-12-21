#!/bin/zsh
# Design 37 §3: m1 (rerun), m2a and m2b without the people check, interleaved by turn so that drift over time falls
# on every arm alike: turn 1 runs m1 → m2a → m2b, turn 2 runs m2b → m2a → m1. One evaluation process at a time.
cd <repo>/backend || exit 9
LOG=<repo>/data/evalruns/privframe-rag-v1/m2-logs
S=privframe-rag-v1
ITEMS=($S/R01 $S/R02 $S/R03 $S/R04 $S/R01@V1 $S/R01@H1 $S/R02@V1 $S/R02@H1 $S/R03@V1 $S/R03@V2 $S/R03@H1 $S/R04@V1)
echo "[measurement start $(date '+%F %T') commit $(git rev-parse --short HEAD)]" >> $LOG/progress.txt
block() {
  local label=$1 rules=$2 turn=$3
  echo "[start $label turn $turn $(date '+%F %T')]" >> $LOG/progress.txt
  uv run --no-sync --group models privframe-eval run $ITEMS --condition single-m1 --set analyst.rules=$rules --label $label --repeat 1 --turn-from $turn --parallel 3 --max-usd 6 --yes > $LOG/$label-$turn.log 2>&1
  local code=$?
  echo "[end $label turn $turn exit $code $(date '+%F %T')]" >> $LOG/progress.txt
  if (( code >= 2 )); then echo "[stop: $label turn $turn ended with exit $code]" >> $LOG/progress.txt; exit $code; fi
}
block single-m1-rerun m1 1
block single-m2a m2a 1
block single-m2b m2b 1
block single-m2b m2b 2
block single-m2a m2a 2
block single-m1-rerun m1 2
echo "[measurement done $(date '+%F %T')]" >> $LOG/progress.txt
