#!/bin/zsh
# Design 39 §7.2 snapshot: the case folders this design wrote to, without videos, and its run rows and analysis files.
# No .env. Cases:
#   - the 72 new runs (m3-p6a/b/c), the 6 smoke runs (m3s-p6a/b/c) and the 3 runs cut by the session break
#     (eval_1209141919_*, cost ledger row 5), every file but videos;
#   - design 38's M2a · P1 48 runs and the diag-v2 tuning runs (38 P2–P5): only the files design 39 added
#     (diag-v2*, the re-judge files *.r39.*); the rest is in design 38's snapshot.
# The file list it packs is written next to the ledger (measurement/logs/snapshot-files.txt.gz).
# Usage (repository root): zsh experiments/privframe-rag-v1/analyst-m3/scripts/snapshot39.sh
set -eu
ROOT=${0:A:h:h:h:h:h}
cd $ROOT
R=experiments/privframe-rag-v1/analyst-m3/39-records
OUT=data/snapshots/m3-p6-2026-12-10.tgz
LIST=$(mktemp)
cases_of() { python3 -c "import json,sys;[print(json.loads(l)['case']) for f in sys.argv[1:] for l in open(f) if l.strip()]" "$@"; }
for c in $(cases_of data/evalruns/privframe-rag-v1/runs/m3-p6{a,b,c}.jsonl data/evalruns/privframe-rag-v1/runs/m3s-p6{a,b,c}.jsonl) eval_1209141919_7020 eval_1209141919_908f eval_1209141919_9c7a; do
  (cd data && find cases/$c -type f ! -name '*.mp4' ! -name '.env*') >> $LIST
done
(cd data && find cases -maxdepth 2 -type f \( -name 'diag-v2*' -o -name '*.r39.*' \)) >> $LIST
(cd data && ls evalruns/privframe-rag-v1/runs/m3-p6*.jsonl evalruns/privframe-rag-v1/runs/m3s-p6*.jsonl) >> $LIST
(cd data && find evalruns/privframe-rag-v1/analysis -maxdepth 1 -type f -name '*m3-p6*') >> $LIST
sort -u $LIST -o $LIST
echo "files: $(wc -l < $LIST)"
mkdir -p data/snapshots
tar -czf $OUT -C data -T $LIST
gzip -9 -c $LIST > $R/measurement/logs/snapshot-files.txt.gz
rm -f $LIST
ls -la $OUT
shasum -a 256 $OUT
