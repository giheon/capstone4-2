#!/bin/zsh
# Design 38 snapshot: run cases without videos, the four bases whole, run rows and analysis files. No .env.
# Run cases = the m3 run rows (main, smoke) plus the runs named in measurement/incidents, as listed in
# 38-records/measurement/logs/snapshot-cases.txt. The file list it packs is written next to it (snapshot-files.txt.gz).
# Usage (repository root): zsh experiments/privframe-rag-v1/analyst-m3/scripts/snapshot.sh
set -eu
ROOT=${0:A:h:h:h:h:h}
cd $ROOT
R=experiments/privframe-rag-v1/analyst-m3/38-records
OUT=data/snapshots/m3-prompt-candidates-2026-12-09.tgz
LIST=$(mktemp)
# run cases, every file except videos
while read c; do
  [ -n "$c" ] || continue
  (cd data && find cases/$c -type f ! -name '*.mp4' ! -name '.env*') >> $LIST
done < $R/measurement/logs/snapshot-cases.txt
# bases, whole (plan §2.2)
for c in $(python3 -c "import json;print(' '.join(v['case'] for v in json.load(open('$R/setup/bases.json'))['bases'].values()))"); do
  (cd data && find cases/$c -type f ! -name '.env*') >> $LIST
done
# run rows and analysis files
(cd data && ls evalruns/privframe-rag-v1/runs/m3*.jsonl) >> $LIST
(cd data && find evalruns/privframe-rag-v1/analysis -maxdepth 1 -type f \( -name '*m3*' -o -name 'diag-judge.tune*' -o -name 'audit-defects.json' \)) >> $LIST
(cd data && find evalruns/privframe-rag-v1/analysis/m3-v1-replay -type f) >> $LIST
sort -u $LIST -o $LIST
echo "files: $(wc -l < $LIST)"
tar -czf $OUT -C data -T $LIST
gzip -9 -c $LIST > $R/measurement/logs/snapshot-files.txt.gz
rm -f $LIST
ls -la $OUT
shasum -a 256 $OUT
