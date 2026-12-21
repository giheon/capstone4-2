#!/bin/zsh
# Design 36 §4: the three arms of the m1 measurement, one after another (never two evaluation processes at once).
cd <repo>/backend || exit 9
LOG=<repo>/data/evalruns/privframe-rag-v1/m1-logs
S=privframe-rag-v1
ITEMS=($S/R01 $S/R02 $S/R03 $S/R04 $S/R01@V1 $S/R01@H1 $S/R02@V1 $S/R02@H1 $S/R03@V1 $S/R03@V2 $S/R03@H1 $S/R04@V1)
echo "[measurement start $(date '+%F %T') commit $(git rev-parse --short HEAD)]" >> $LOG/progress.txt
arm() {
  local label=$1 cap=$2; shift 2
  echo "[start $label $(date '+%F %T')]" >> $LOG/progress.txt
  uv run --no-sync --group models privframe-eval run $ITEMS --condition single-intake "$@" --label $label --repeat 2 --parallel 3 --max-usd $cap --yes > $LOG/$label.log 2>&1
  local code=$?
  echo "[end $label exit $code $(date '+%F %T')]" >> $LOG/progress.txt
  if (( code >= 2 )); then echo "[stop: $label ended with exit $code]" >> $LOG/progress.txt; exit $code; fi
}
arm single-intake-r1202 9
arm single-m1-intake 20 --set analyst.rules=m1 --set planner.method=rule
arm single-m1 20 --set analyst.rules=m1 --set planner.method=rule --set analyst.intake=off
echo "[measurement done $(date '+%F %T')]" >> $LOG/progress.txt
