"""Design 38 §6.4: the cause index — one line per failure, with who caused it, where in the records, the sentence it
rests on and how it was decided (rule · judge · reading the records). Free: the case folders, the verdicts already
written and `analysis/run-metrics.jsonl` (m3_metrics.py, which must run first).

Kinds: 노출 · 과잉 가림 · 범위 초과 · 사실 미확보 · 쟁점 미제기 · 근거 미전달 · 미인용 · 판단 틀림 · 결함, and
(§0.2 ④) 질문 낭비 for the questions spent on the duplicate poster groups of R02.
Owners: 분석가 · RAG · 영상 인식 · 계획·렌더 · 응답기 · 판정 모델 · 가설 · 미확정.

The rules were fixed before the values were read (plan §6.4):
- 노출: not found · wrongly grouped → 영상 인식; left out of the plan · not covered → 계획·렌더; no decision → 분석가
  (영상 인식 when the observation has no such target); kept → the per-target chain: fact not asked → 분석가,
  responder wrong → 응답기, issue not raised → 분석가, authority not delivered → E-R (㉮ RAG · ㉯ 분석가 (query,
  inferred) · ㉰ 미확정 · not in the corpus → RAG), authority there but the judgment wrong → 분석가.
- 과잉 가림: masked by its own decision → the same chain; covered by another target's mask → 계획·렌더; wrongly
  grouped → 영상 인식.
- 사실 미확보: not asked · question_fault → 분석가; wrong → 응답기 if the responder answered another person or a
  hidden fact (m2_responder_check), otherwise 분석가. The judge facts-v4 failed V2: those rows say so.
- 근거: ① → 분석가, ② → E-R, ③ → 분석가.
- 판정 모델: a verdict found wrong when read (the two E2-3 positives of V4).
- R02 poster groups (§0.2 ④): what they caused is written as "영상 인식: 포스터 인물 중복 그룹", not the analyst's.
- Output check failures: the failing check of the report; a re-identification failure is read against the tracks
  that were left unmasked at the failing frame.

Writes 38-records/measurement/causes/causes.jsonl and causes.md.
Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/m3_causes.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import m3_metrics as mm  # noqa: E402  (sets the import paths and argv for the shared scripts)

vc = mm.vc
OUT = mm.RECORDS / "measurement" / "causes"
RESPONDER = mm.RUNS.parent / "analysis" / "m2-responder-check.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json"
FAILED_FRAME = re.compile(r"노출된 프레임 (\d+): (.+?) 얼굴 \(유사도 ([0-9.]+)\)")
TARGET = re.compile(r"(?:person|plate|text)-\d+", re.ASCII)


def chain_owner(pair: dict[str, Any], source_rows: list[dict[str, Any]], er: list[dict[str, Any]], responder_bad: bool) -> tuple[str, str, str, str]:
    """(owner, sub, method, confidence) of a wrong decision about one answer target, from its chain S1–S5."""
    s = pair["steps"]
    if s["S1"] is False:
        if responder_bad:
            return "응답기", f"응답기가 다른 사람 · 숨긴 사실로 답함 ({', '.join(pair['facts'])})", "기록 읽기", "확정"
        missing = ", ".join(pair["unansweredFacts"] or pair["facts"])
        return "분석가", f"판단을 정하는 사실을 확보하지 않음 ({missing})", "규칙 (answers.json의 질문 · 사실 대응)", "확정"
    if s["S2"] is False:
        return "분석가", f"쟁점 미제기 ({', '.join(pair['issues'])})", "판정 issues-v1", "확정"
    if s["S3"] is False:
        rows = [r for r in source_rows if set(r.get("issues") or []) & set(pair["issues"]) and not r.get("delivered")]
        causes = [str(r.get("cause") or "")[:1] for r in rows]
        if "①" in causes:
            return "분석가", "근거 미전달: ① 그 쟁점을 찾지 않음", "판정 issues-v1 + 규칙", "확정"
        classes = {x["class"] for x in er if set(x.get("issues") or []) & set(pair["issues"])}
        if "a" in classes:
            return "RAG", "근거 미전달: ② ㉮ 분석가 질의의 풀에 있었는데 빠짐 (재정렬 · 구성)", "기록 읽기 (retrieval-trace)", "확정 (미전달의 원인) · 결정과의 인과는 가설"
        if "b" in classes:
            return "분석가", "근거 미전달: ② ㉯ 참조 질의의 풀에만 있음 (질의 생성)", "기록 읽기 (retrieval-trace)", "추정"
        if any(r.get("cause") in ("코퍼스에 없음", "수집했지만 색인하지 않음") for r in rows):
            return "RAG", "근거 미전달: 코퍼스 · 색인에 없음", "규칙", "확정"
        return "미확정", "근거 미전달: ② ㉰ 두 풀 모두 없음", "기록 읽기", "미확정"
    if s["S5"] is False:
        return "분석가", "근거가 있는데 판단 틀림 (쟁점 판단 wrong · unclear)", "판정 issues-v1", "확정"
    return "미확정", "사슬 S1~S5가 통과하거나 해당 없음인데 결정이 틀림", "규칙", "미확정"


def poster_ids(case_dir: Path) -> set[str]:
    """The person groups the person describer called printed (both attribute files: the second holds the groups past the first batch)."""
    attributes = {**(mm.read(case_dir / "perception" / "person_attributes.json") or {}), **(mm.read(case_dir / "perception" / "person_attributes_more.json") or {})}
    return {pid for pid, a in attributes.items() if isinstance(a, dict) and a.get("depiction") == "printed"}


def unmasked_faces_at(case_dir: Path, frame: int, masked: set[str]) -> list[str]:
    tracks = mm.read(case_dir / "perception" / "tracks.json") or []
    persons = (mm.read(case_dir / "perception" / "persons.json") or {}).get("persons") or []
    owner = {t: p["id"] for p in persons for t in p.get("face_tracks") or []}
    out = []
    for t in tracks:
        if t.get("kind") != "face" or owner.get(t["id"]) in masked:
            continue
        frames = [p["f"] for p in t.get("points") or []]
        if frames and min(frames) - 6 <= frame <= max(frames) + 6:
            out.append(f"{owner.get(t['id'])}({t['id']})")
    return out


def causes_of(manager: Any, settings: Any, record: dict[str, Any], row: dict[str, Any], responder: dict[str, Any]) -> list[dict[str, Any]]:
    case, gold, run, report, extra = mm.material(manager, settings, record)
    state, verdict = extra["state"], extra["verdict"]
    d = case.dir
    item, variant = row["item"], row["variant"]
    base = {"label": row["label"], "item": item, "variant": variant, "turn": row["turn"], "case": row["case"]}
    out: list[dict[str, Any]] = []

    def add(kind: str, owner: str, sub: str, method: str, confidence: str, about: str, where: str, evidence: str, need: str = "") -> None:
        out.append({**base, "kind": kind, "about": about, "owner": owner, "sub": sub, "method": method, "confidence": confidence, "where": where, "evidence": evidence, "need": need})

    score = mm.read(d / "score.json") or {}
    source_rows = (report.get("sources") or {}).get("rows") or []
    pairs = {p["target"]: p for p in row["chain"]}
    bad = responder.get(row["label"]) or {}
    # a responder error counts for the answer target its question was about ("Q3 person-2→P2, 이유가 말한 인물 ['P1']")
    wrong_lines = [str(x) for x in (bad.get("wrongPerson") or []) + (bad.get("hiddenAnswered") or []) if row["case"] in str(x)]
    responder_bad_for = {t for line in wrong_lines for t in re.findall(r"→(\w+)", line)}
    card_of = (mm.read(d / "answers.json") or {}).get("targets") or {}
    systems_of = defaultdict(list)
    for system, card in card_of.items():
        systems_of[card].append(system)
    requirements = state.get("requirements") or []
    keeps = state.get("keeps") or []

    def decided(target: str) -> str:
        systems = set(systems_of.get(target) or [])
        reqs = [f"{r.get('id')} {r.get('necessity')} · {r.get('scope')} ← {', '.join(r.get('derivedFrom') or [])}" for r in requirements if systems & set(r.get("targets") or [])]
        kept = [f"keep ← {', '.join(k.get('analyses') or [])}" for k in keeps if k.get("target") in systems]
        return f"{target} = {', '.join(sorted(systems)) or '대응 없음'}: " + ("; ".join(reqs + kept) or "결정 없음")

    # 노출 · 과잉 가림
    for side, kind in (("mask", "노출"), ("keep", "과잉 가림")):
        for group in ((score.get("targets") or {}).get(side) or {}).values():
            for r in group.get("rows") or []:
                if not r.get("lost"):
                    continue
                t, cause = r["target"], r.get("cause")
                where = f"score.json targets.{side} · lost {r['lost']}/{r['boxes']} 상자 · cause {cause}"
                if cause in ("not_found", "misgrouped"):
                    add(kind, "영상 인식", f"{cause}", "규칙", "확정", t, where, decided(t))
                elif cause in ("plan_gap", "uncovered", "collateral"):
                    add(kind, "계획·렌더", f"{cause}", "규칙", "확정", t, where, decided(t))
                elif cause == "unjudged":
                    add(kind, "분석가" if systems_of.get(t) else "영상 인식", "판단 없음", "규칙", "확정", t, where, decided(t))
                elif cause in ("judged_keep", "own_decision") and t in pairs:
                    owner, sub, method, confidence = chain_owner(pairs[t], source_rows, row["eR"], t in responder_bad_for)
                    steps = " ".join(f"{k}{'✓' if v else '✗' if v is False else '–'}" for k, v in pairs[t]["steps"].items())
                    add(kind, owner, sub, method, confidence, t, where + f" · 사슬 {steps}", decided(t))
                else:
                    add(kind, "미확정", f"{cause}", "규칙", "미확정", t, where, decided(t), "사슬에 이 대상이 없음")
    # 범위 초과
    for t in ((score.get("targets") or {}).get("summary") or {}).get("overRanged") or []:
        add("범위 초과", "분석가", "요구 범위가 정답 범위보다 넓음", "규칙 (요구의 scope)", "확정", t, "score.json targets.summary.overRanged", decided(t))

    # 사실 미확보 (facts-v4; not_asked and unknown_ok are decided by code)
    judged = mm.read(d / "fact-judge.json") or {}
    for f in judged.get("facts") or []:
        status = f["status"]
        if status in ("secured", "unknown_ok"):
            continue
        about = f"{f['fact']}:{f['person'] or '-'}"
        if status == "not_asked":
            add("사실 미확보", "분석가", "필요한 사실을 묻지 않음", "규칙 (코드)", "확정", about, "fact-judge.json (byCode)", f["why"])
        elif status == "question_fault":
            add("사실 미확보", "분석가", "질문 구성 잘못", "판정 facts-v4 (V2 검증 미달, 참고)", "판정 검증 미달", about, f"fact-judge.json · {', '.join(f['questions'])}", f["why"])
        else:  # wrong
            owner = "응답기" if f["person"] in responder_bad_for else "분석가"
            add("사실 미확보", owner, "답과 다른 사실로 확정 (응답기 검사: 다른 사람 · 숨김 답 0이면 분석가)", "판정 facts-v4 (V2 검증 미달, 참고)", "판정 검증 미달", about, f"fact-judge.json · {', '.join(f['questions'])}", f["why"])

    # 쟁점 미제기 · 판단 틀림
    for issue in vc.expected(gold):
        v = verdict.get(str(issue["id"])) or {}
        if not v.get("raised"):
            add("쟁점 미제기", "분석가", "필수 쟁점을 분석하지 않음", "판정 issues-v1", "확정", str(issue["id"]), vc.JUDGE_29 if variant else "issue-judge.json", str(issue.get("question") or "")[:160])
        elif v.get("judgment") == "wrong":
            add("판단 틀림", "분석가", "제기한 쟁점의 판단이 정답과 다름", "판정 issues-v1", "확정", str(issue["id"]), vc.JUDGE_29 if variant else "issue-judge.json", str(v.get("sentence") or v.get("why") or "")[:200])

    # 근거 미전달 · 미인용
    er_of = {tuple(x["group"]): x for x in row["eR"]}
    for r in source_rows:
        if r.get("cited"):
            continue
        group, cause = " · ".join(r.get("needed") or []), str(r.get("cause") or "")
        where = f"report sources · 쟁점 {', '.join(r.get('issues') or [])}"
        if r.get("delivered"):
            add("미인용", "분석가", "③ 전달됐지만 인용하지 않음", "규칙", "확정", group, where, cause)
        elif cause.startswith("①"):
            add("근거 미전달", "분석가", "① 그 쟁점을 찾지 않음", "판정 issues-v1 + 규칙", "확정", group, where, cause)
        elif cause.startswith("②"):
            x = er_of.get(tuple(r.get("needed") or [])) or {"class": "c", "sameDocOtherChunk": None}
            owner, sub, confidence = {"a": ("RAG", "② ㉮ 분석가 질의의 풀에 있었는데 빠짐 (재정렬 · 중복 제거 · top-k)", "확정"),
                                      "b": ("분석가", "② ㉯ 고정 참조 질의의 풀에만 있음 (질의 생성)", "추정"),
                                      "c": ("미확정", "② ㉰ 두 풀 모두 없음" + ("" if x["sameDocOtherChunk"] is None else f" · 같은 문서의 다른 청크 {'있음' if x['sameDocOtherChunk'] else '없음'}"), "미확정")}[x["class"]]  # fmt: skip
            add("근거 미전달", owner, sub, "기록 읽기 (retrieval-trace)", confidence, group, where + " · analyst/retrieval-trace.jsonl", cause, "검색기 순위 · 질의 다양화 실험" if x["class"] == "c" else "")
        else:
            add("근거 미전달", "RAG" if "코퍼스" in cause or "색인" in cause else "미확정", cause or "원인 없음", "규칙", "확정" if cause else "미확정", group, where, cause)

    # 결함: output check, schema refusals, judge errors found by reading
    if record["status"] == "FAILED":
        detail = row["detail"]
        verification = ((mm.read(d / "report.json") or {}).get("verification")) or []
        failed = [c for c in verification if c.get("verdict") == "fail"]
        for c in failed:
            note = str(c.get("note") or "")
            m = FAILED_FRAME.search(note)
            if m:
                frame = int(m.group(1))
                masked = {t for r in requirements for t in r.get("targets") or []}
                faces = unmasked_faces_at(d, frame, masked)
                printed = poster_ids(d)
                on_poster = [f for f in faces if f.split("(")[0] in printed]
                owner_sub = "출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴" if faces and len(on_poster) == len(faces) else "출력 검증 재식별"
                add("결함", "계획·렌더", owner_sub + " (영상 인식: 포스터 인물 중복 그룹과 함께 봄)" if on_poster else owner_sub, "기록 읽기 (report.json verification · tracks.json)", "가설" if on_poster else "미확정",
                    c["check"], f"report.json verification · 프레임 {frame} · 유사도 {m.group(3)}",
                    f"{note[:200]} · 그 프레임에서 가리지 않은 얼굴 추적: {', '.join(faces) or '없음'} (포스터: {', '.join(on_poster) or '없음'})",
                    "그 프레임의 얼굴 상자를 영상에서 확인")  # fmt: skip
            else:
                add("결함", "계획·렌더", f"출력 검증 실패: {c['check']}", "기록 읽기 (report.json verification)", "확정", c["check"], "report.json verification", f"{c.get('output')} · {str(c.get('note') or '')[:200]}")
        if not failed:
            add("결함", "미확정", "실행 실패", "기록 읽기", "미확정", "-", "case.json detail", detail)
    events = list(case.events)
    refused = [e for e in events if e["kind"] == "tool.result" and str(e.get("ok")) == "False" and str(e.get("agent") or "").startswith("legal_analyst")]
    for e in refused:
        text = str(e.get("text") or "")
        if any(mm.m1_diagnostics._matches(getattr(mm.m1_diagnostics.prompts, n), text) for n in ("M1_TOOLS_SPENT", "M1_SEARCH_SAME", "M1_SEARCH_SPENT", "M1_CHUNKS_SPENT")):
            continue  # the designed answer to a spent limit or a repeat, not a defect
        add("결함", "분석가", f"도구 인자가 스키마에 맞지 않아 거절됨 ({e.get('tool')})", "기록 읽기 (events.jsonl)", "확정", str(e.get("tool")), f"events.jsonl seq {e['seq']}", text[:200])

    # §0.2 ④: R02's poster groups
    if item == "R02":
        printed = poster_ids(d)
        rows_ = [q for q in state.get("questions") or [] if int(q.get("round") or 0) >= 1 and q["status"] != "removed" and set(q.get("targets") or []) & printed]
        per_fact = Counter(mm.bare(q) for q in rows_)
        waste = sum(max(0, n - 2) for n in per_fact.values())  # two real figures on the poster (X1 · X2)
        treatments = defaultdict(set)
        for r in requirements:
            for t in r.get("targets") or []:
                if t in printed:
                    treatments[t].add(f"mask:{r.get('necessity')}")
        for k in keeps:
            if k.get("target") in printed:
                treatments[k["target"]].add("keep")
        split = len({frozenset(v) for v in treatments.values()}) > 1
        if rows_ or split:
            add("질문 낭비" if rows_ else "판단 차이", "영상 인식", "포스터 인물 중복 그룹", "기록 읽기 (state.questions · requirements · keeps)", "확정", ", ".join(sorted(printed)),
                f"질문 줄 {', '.join(q['id'] for q in rows_) or '없음'}",
                f"포스터 그룹 {len(printed)}개에 대한 질문 줄 {len(rows_)}개 (사실별 {dict(per_fact)}; 실제 인물 2명 기준 초과 {waste}) · 포스터 그룹 처리 {'갈림' if split else '같음'} {dict((k, sorted(v)) for k, v in treatments.items())}")  # fmt: skip
    return out


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    metrics = {r["case"]: r for r in (json.loads(line) for line in (mm.OUT / "run-metrics.jsonl").read_text(encoding="utf-8").splitlines() if line.strip())}
    records = [{**json.loads(line), "label": arm} for arm in mm.ARMS for line in (mm.RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    responder = mm.read(RESPONDER) or {}
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    rows: list[dict[str, Any]] = []
    try:
        for record in records:
            rows += causes_of(manager, settings, record, metrics[record["case"]], responder)
    finally:
        manager.close()
    for case, unit in judge_false_positives(records):  # V4 supplement (validation/README.md): both are false positives on my labels
        r = metrics[case]
        rows.append({"label": r["label"], "item": r["item"], "variant": r["variant"], "turn": r["turn"], "case": case, "kind": "결함", "about": f"E2-3 {unit}", "owner": "판정 모델",
                     "sub": "diag-v1 answer_use 거짓 양성 (단위 구성: 결정이 연결한 분석의 질문 답을 그대로 물려받음 + 판정기의 조건부 양성)", "method": "기록 읽기 (내 라벨, V4 보강)", "confidence": "확정",
                     "where": "diag-judge.json", "evidence": "validation/README.md V4 보강", "need": ""})  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "causes.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (OUT / "causes.md").write_text(markdown(rows, metrics), encoding="utf-8")
    print(f"{len(rows)} 줄 → {OUT / 'causes.jsonl'}")
    for kind, n in Counter(r["kind"] for r in rows).most_common():
        print(kind, n, dict(Counter(r["owner"] for r in rows if r["kind"] == kind)))
    return 0


def judge_false_positives(records: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The E2-3 positives of the main runs (misapplied true), which V4's supplement labelled false positives."""
    out = []
    for record in records:
        dj = mm.read(mm.CASES / record["case"] / "diag-judge.json") or {}
        for unit, v in (dj.get("verdicts") or {}).items():
            if v.get("kind") == "answer_use" and v.get("misapplied") is True:
                out.append((record["case"], unit))
    return out


def markdown(rows: list[dict[str, Any]], metrics: dict[str, Any]) -> str:
    names = mm.NAMES
    kinds = ["노출", "과잉 가림", "범위 초과", "사실 미확보", "쟁점 미제기", "근거 미전달", "미인용", "판단 틀림", "결함", "질문 낭비", "판단 차이"]
    owners = ["분석가", "RAG", "영상 인식", "계획·렌더", "응답기", "판정 모델", "가설", "미확정"]
    lines = ["# 설계 38 원인 색인 (자동 생성: `scripts/m3_causes.py`)", "", "실패 하나가 한 줄이다(`causes.jsonl`). 규칙은 측정 전에 정했다(계획 §6.4, 스크립트 머리말).",
             "판정 facts-v4에 기댄 사실 미확보 줄(question_fault · wrong)은 V2 검증 미달이라 참고다.", ""]  # fmt: skip
    lines += ["## 종류 × 원인 주체 (조건별)", ""]
    for arm in mm.ARMS:
        mine = [r for r in rows if r["label"] == arm]
        lines += [f"### {names[arm]}", "", "| 종류 | " + " | ".join(owners) + " | 합 |", "|---|" + "---|" * (len(owners) + 1)]
        for kind in kinds:
            c = Counter(r["owner"] for r in mine if r["kind"] == kind)
            if c:
                lines.append(f"| {kind} | " + " | ".join(str(c.get(o, "")) for o in owners) + f" | {sum(c.values())} |")
        lines.append("")
    lines += ["## 노출 · 과잉 가림 · 결함 · 포스터 (줄마다)", "", "| 조건 | 항목 | 회차 | 케이스 | 종류 | 대상 | 원인 주체 | 하위 원인 | 판정 방법 · 확정 | 위치 | 근거 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["kind"] in ("노출", "과잉 가림", "범위 초과", "결함", "질문 낭비", "판단 차이"):
            lines.append(f"| {names[r['label']]} | {r['item']}{'@' + r['variant'] if r['variant'] else ''} | {r['turn']} | {r['case'][-4:]} | {r['kind']} | {r['about']} | {r['owner']} | {r['sub']} | {r['method']} · {r['confidence']} | {r['where']} | {str(r['evidence']).replace('|', '/')[:260]} |")
    # E-T: the wrong (run, target) pairs by the owner of their cause
    lines += ["", "## E-T 오답의 원인 주체 (결과가 틀린 (실행, 대상) 쌍)", "", "| 조건 | 쌍 | " + " | ".join(owners) + " |", "|---|---|" + "---|" * len(owners)]
    for arm in mm.ARMS:
        c: Counter[str] = Counter()
        n = 0
        for case, m in metrics.items():
            if m["label"] != arm:
                continue
            for p in m["chain"]:
                if not p["wrong"]:
                    continue
                n += 1
                found = [r for r in rows if r["case"] == case and r["kind"] in ("노출", "과잉 가림") and r["about"] == p["target"]]
                c[found[0]["owner"] if found else "분석가"] += 1  # a decision wrong (S6a) whose final result another mask covered
        lines.append(f"| {names[arm]} | {n} | " + " | ".join(str(c.get(o, "")) for o in owners) + " |")
    lines += ["", "결과는 맞았는데 결정이 틀린 쌍(S6a ✗ · S7 ✓)은 노출 · 과잉 가림 줄이 없어 분석가로 센다.", ""]
    r02 = [m for m in metrics.values() if m["item"] == "R02"]
    poster = [r for r in rows if r["sub"] == "포스터 인물 중복 그룹"]
    reid = [r for r in rows if "포스터 얼굴" in r["sub"]]
    lines += ["## R02 포스터 중복 그룹 (§0.2 ④)", "",
              f"- R02 {len(r02)}회에서 포스터 그룹(인식의 depiction printed)을 대상으로 한 질문 줄이 있거나 포스터 그룹의 처리가 갈린 실행: {len(poster)}회.",
              f"- 포스터와 이어지는 기록은 출력 검증 재식별 실패 {len(reid)}건이다. 실패 프레임에서 가리지 않은 얼굴 추적은 포스터 X1(person-3)뿐이라 대조된 얼굴을 포스터 얼굴로 본다(가설, 프레임을 보지 않음).",
              "- 이 실패는 분석가가 요청자 P1을 가리기로 한 실행에서만 난다(P1이 가려지면 가린 인물의 원본 얼굴과 화면의 다른 얼굴을 대조한다). 그 과잉 가림 자체는 분석가 줄로 따로 셌다.", ""]  # fmt: skip
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
