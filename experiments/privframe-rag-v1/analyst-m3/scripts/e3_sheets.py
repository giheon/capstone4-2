"""Design 38 V4 follow-up ("E3 표본값", setup/v4/validation.md): sheets for labelling E3-1 · E3-2 · E3-3 by hand on the
12 runs of the V2 labels, in the same order (S01..S12, v2-sheets/key.json), with the arm hidden. Each sheet carries what
the diag-v1 judge reads for these metrics: the questions with answers, the confirmed facts, and the final submission
with its links (analysis question_ids, decision analysis_ids, limit about_targets / about_analyses). No verdicts.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/e3_sheets.py
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VAL = HERE.parent / "38-records" / "measurement" / "validation"
OUT = VAL / "e3-sheets"


def main() -> int:
    from diag_judge import line

    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    key = json.loads((VAL / "v2-sheets" / "key.json").read_text(encoding="utf-8"))
    manager = RunManager(CoreSettings(), recover=False)
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        for sheet, entry in sorted(key.items()):
            case = ROOT / "data" / "cases" / entry["case"]
            state = manager.state(manager.get(entry["case"]))
            submission = json.loads((case / "analyst" / "m1-submissions.json").read_text(encoding="utf-8"))[-1]
            out = [f"# {sheet} (E3)", "", "## 질문 줄"]
            out += [f"- {json.dumps(line(r), ensure_ascii=False)}" for r in state.get("questions") or []]
            out += ["", "## 확인된 사실"]
            out += [f"- {f.get('key')} = {f.get('value')} · {f.get('text') or f.get('label') or ''}" for f in state.get("facts") or []] or ["- 없음"]
            out += ["", "## 분석"]
            for a in submission.get("analyses") or []:
                out += [f"- {a['id']} · {a.get('issue_ko')}", f"  결론: {a.get('conclusion_ko')}", f"  이유: {a.get('grounds_ko')}", f"  question_ids: {a.get('question_ids') or []} · affected_targets: {a.get('affected_targets') or []}"]
            out += ["", "## 결정"]
            for n, d in enumerate(submission.get("decisions") or [], 1):
                masks = ", ".join(f"{m.get('scope')}({m.get('necessity')})" for m in d.get("masks") or []) or "없음"
                out += [f"- D-{n} · {d.get('targets')} · {d.get('treatment')} · {masks} · analysis_ids {d.get('analysis_ids') or []}", f"  이유: {d.get('reason_ko')}"]
            out += ["", "## 한계"]
            for n, limit in enumerate(submission.get("limits") or [], 1):
                out += [f"- L-{n} ({limit.get('kind')}) · about_targets {limit.get('about_targets') or []} · about_analyses {limit.get('about_analyses') or []}", f"  {limit.get('statement_ko')} / 이유: {limit.get('why_ko')}"]
            (OUT / f"{sheet}.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    finally:
        manager.close()
    print(f"시트 {len(key)}장 → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
