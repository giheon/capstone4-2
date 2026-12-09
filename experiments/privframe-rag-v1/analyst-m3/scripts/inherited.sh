#!/bin/zsh
# Design 38 §4: the inherited metric scripts on the six arms, one after another (free; retrieval_attribution uses the local index, ~20 min).
cd /Users/limgiheon/Desktop/캡스톤/capstone4-2
S=experiments/privframe-rag-v1/scripts
LOG=experiments/privframe-rag-v1/analyst-m3/38-records/measurement/logs
L=(m3-m2a m3-p1 m3-p2 m3-p3 m3-p4 m3-p5)
run() { name=$1; shift; echo "$(date -u +%FT%TZ) $name 시작" >> $LOG/inherited.log; uv run --no-sync --group models python "$@" > $LOG/inherited-$name.out 2>&1; echo "$(date -u +%FT%TZ) $name 끝 ($?)" >> $LOG/inherited.log; }
run criteria $S/m1_criteria.py $L
run diagnostics $S/m1_diagnostics.py $L
run chain $S/variant_chain.py $L
run funnel $S/funnel.py $L
run r4causes $S/r4_causes.py $L
run ladder $S/ladder.py privframe-rag-v1 $L
run responder $S/m2_responder_check.py $L
run audit $S/audit_defects.py
run attribution $S/retrieval_attribution.py $L
echo "$(date -u +%FT%TZ) 모두 끝" >> $LOG/inherited.log
