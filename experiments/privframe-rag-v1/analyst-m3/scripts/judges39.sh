#!/bin/zsh
# Design 39 §9 · §13-8: the judges of the 72 new runs (m3-p6a/b/c) once the measurement has finished, the same
# judges and order as design 38 (judges.sh): issue judge (base · variant runs) and fact judge side by side, then
# diag-v1 (reads the issue verdicts). M2a and P1 keep design 38's verdicts; only diag-v2 is new for them (p6_diag.py).
# Order: the messages first (p6_records), then the issue and fact judges, then the rule metrics (p6_rules reads the
# official ①/② cause, which the scorer takes from the issue verdict: rules before the issue judge would have no H
# stages and no h1 units), the export and the checklist, then diag-v1 and diag-v2 on the 72 (resumable).
# Every paid step only waits on the OpenAI API.
# Usage (repository root): zsh experiments/privframe-rag-v1/analyst-m3/scripts/judges39.sh
set -u
ROOT=${0:A:h:h:h:h:h}
S=$ROOT/experiments/privframe-rag-v1/analyst-m3/scripts
LOGS=$ROOT/experiments/privframe-rag-v1/analyst-m3/39-records/measurement/logs
NEW=(m3-p6a m3-p6b m3-p6c)
LABELS=(--label m3-p6a --label m3-p6b --label m3-p6c)
note() { echo "$(date -u +%FT%TZ) $1" >> $LOGS/judges.log; }

while pgrep -f "bin/privframe-eval fork-run" > /dev/null; do sleep 30; done
note "측정 끝"

cd $ROOT
uv run --no-sync python $S/p6_records.py $NEW > $LOGS/records-main.out 2>&1   # writes the new runs' messages.jsonl first
note "메시지 기록 끝"

cd $ROOT/backend
uv run --no-sync --group models python -m privframe.harness.issuejudge judge $LABELS --yes > $LOGS/judge-issue-base.out 2>&1 &
uv run --no-sync --group models python -m privframe.harness.issuejudge judge $LABELS --variants --file issue-judge.29.json --yes > $LOGS/judge-issue-variants.out 2>&1 &
uv run --no-sync --group models python -m privframe.harness.factjudge judge $LABELS --yes > $LOGS/judge-facts.out 2>&1 &
wait
note "쟁점 · 사실 판정 끝"

cd $ROOT
# The kept scores take the issue verdict in (sources.issues, the official ①/② cause, gold.analysis.issues), as design
# 38's records were rescored after its judges. Added 2026-12-10: the first pass ran without it and it was run on its own
# afterwards (logs/rescore-new.out); p6_rules, diag-v2 and m3_metrics score again themselves and were not affected.
uv run --no-sync privframe-eval rescore privframe-rag-v1 $LABELS > $LOGS/rescore-new.out 2>&1
uv run --no-sync python $S/p6_rules.py $NEW > $LOGS/rules-main.out 2>&1
uv run --no-sync python $S/p6_export.py $NEW > $LOGS/export-main.out 2>&1
uv run --no-sync python $S/p6_records.py $NEW > $LOGS/records-main.check.out 2>&1
note "규칙 지표 · 내보내기 · 점검 끝"
uv run --no-sync --group models python $S/diag_judge.py $NEW --workers 8 --yes > $LOGS/judge-diag.out 2>&1
note "diag-v1 끝"
uv run --no-sync python $S/p6_diag.py $NEW --resume --workers 6 --yes > $LOGS/diag-v2.main.out 2>&1
note "diag-v2 끝"
