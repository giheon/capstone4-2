#!/bin/zsh
# Design 39 §4 · §7 · §9, free: once judges39.sh has finished, the inherited diagnostic scripts on the three new
# conditions (as design 38's inherited.sh, without retrieval_attribution: its replay was design 39's C5 check on M2a · P1,
# and E-R comes from m3_metrics' own pools), then the export of the five judged conditions again so that judges.json
# carries the verdicts. Paid steps (re-judges) stay outside.
# Usage (repository root): zsh experiments/privframe-rag-v1/analyst-m3/scripts/after39.sh
set -u
ROOT=${0:A:h:h:h:h:h}
S=$ROOT/experiments/privframe-rag-v1/scripts
S39=$ROOT/experiments/privframe-rag-v1/analyst-m3/scripts
LOG=$ROOT/experiments/privframe-rag-v1/analyst-m3/39-records/measurement/logs
L=(m3-p6a m3-p6b m3-p6c)
note() { echo "$(date -u +%FT%TZ) $1" >> $LOG/after39.log; }
while pgrep -f "judges39.sh" > /dev/null; do sleep 30; done
note "판정 끝 확인"
cd $ROOT
run() { name=$1; shift; note "$name 시작"; uv run --no-sync --group models python "$@" > $LOG/inherited-$name.out 2>&1; note "$name 끝 ($?)"; }
run criteria $S/m1_criteria.py $L
run diagnostics $S/m1_diagnostics.py $L
run chain $S/variant_chain.py $L
run funnel $S/funnel.py $L
run r4causes $S/r4_causes.py $L
run ladder $S/ladder.py privframe-rag-v1 $L
run responder $S/m2_responder_check.py $L
run export $S39/p6_export.py m3-m2a m3-p1 m3-p6a m3-p6b m3-p6c
note "모두 끝"
