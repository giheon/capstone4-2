"""Design 45 B3: what the analyst asked the user, question by question (free: reads saved runs, nothing is written
to data/).

Two steps:

  extract  — every question that reached the responder in the runs of the given labels, one row per answered
             question (a question about several targets is one row per target, as the scorer counts them), with:
             run, round (the n-th successful ask_user call), phase (before / afterK / afterGrader, the same rule as
             h44_dcause.py), the analyst's wording, options and stated purpose, the responder's answer, the scorer's
             class (on / off / aside, `scoring` rule of 질문 적중률; check = a candidate-check question the scorer
             leaves out), the card facts the responder matched, the item's decisive facts, and whether the same
             fact (fact key + target) was already answered earlier in the run.
             Writes 45-records/questions/questions.<labels>.jsonl.
  report   — joins those rows with the labels file (45-records/questions/labels.<labels>.jsonl, written by hand
             against the fixed rubric at the top of the report) and writes 45-records/metrics/questions.<labels>.md.

Usage (repository root):
  uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_questions.py extract h44-b h44-d
  uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_questions.py report h44-b h44-d
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SET = "privframe-rag-v1"
GOLD = HERE.parents[3] / "evalsets" / SET
RECORDS = HERE.parent / "45-records"
AGENT = "legal_analyst"
LINE = re.compile(r"^- (Q\d+) · ([^:\n]+?)(?: · 대상 ([^:\n]+))?: \"(.*?)\" → (.*)$", re.M)

CLASSES = ("필수", "법적 관련 있으나 비필수", "중복", "불필요")


def args_of(event: dict) -> dict:
    args = event.get("args")
    if isinstance(args, str):
        try:
            return json.loads(args)
        except json.JSONDecodeError:
            return {}
    return args or {}


def items_of(value: object) -> list:
    """A list argument the model may have sent as one JSON string (see rag_metrics.items)."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return value if isinstance(value, list) else []


def expanded(call_args: dict) -> list[dict]:
    """The asked questions in the order the tool numbers them: one per target when targets are given."""
    out = []
    for q in items_of(call_args.get("questions")):
        if not isinstance(q, dict):
            continue
        targets = q.get("targets") or [None]
        for target in targets:
            out.append({**q, "target": target})
    return out


def extract(labels: list[str]) -> Path:
    from privframe.core.analyst import prompts
    from privframe.core.infra.settings import CoreSettings
    from privframe.service import goldset, scoring
    from privframe.service.runner import RunManager

    k_head = prompts.M44_CHECKS_RETURNED.split("{issues}")[0].strip()
    g_head = prompts.M44_GRADER_RETURNED.split("{issues}")[0].strip()
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rules = goldset.load_rules(GOLD)
    rows: list[dict] = []
    try:
        for label in labels:
            for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                item_id = record["item"].split("/")[-1]
                variant = record.get("variant") or None
                gold = goldset.load(GOLD / item_id, rules, variant)
                decisive, either = gold.decision_facts()
                case = manager.get(record["case"])
                state = manager.state(case)
                run = scoring.Run.from_case(case.dir, state)
                checked = {q["id"] for q in run.questions if q.get("group") in scoring.CHECK_GROUPS}
                answers = {r["id"]: r for r in ((run.answers or {}).get("questions") or [])}
                events = [json.loads(x) for x in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
                mine = [e for e in events if e.get("agent") == AGENT]
                results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
                text_of = lambda e: str((results.get(e.get("call")) or {}).get("text") or (results.get(e.get("call")) or {}).get("summary") or "")  # noqa: E731
                seq_of = lambda e: int((results.get(e.get("call")) or {}).get("seq") or e.get("seq") or 0)  # noqa: E731
                finals = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "finalize"]
                k_back = next((e for e in finals if text_of(e).startswith(k_head)), None)
                g_back = next((e for e in finals if text_of(e).startswith(g_head)), None)
                k_seq, g_seq = (seq_of(k_back) if k_back else None), (seq_of(g_back) if g_back else None)
                asks = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "ask_user" and (results.get(e.get("call")) or {}).get("ok")]
                seen: set[tuple[str, str | None]] = set()
                item = item_id + (f"@{variant}" if variant else "")
                for round_, call in enumerate(asks, start=1):
                    s = seq_of(call)
                    phase = "afterGrader" if g_seq is not None and s > g_seq else "afterK" if k_seq is not None and s > k_seq else "before"
                    asked = expanded(args_of(call))
                    pool = list(asked)
                    delivered = LINE.findall(text_of(call))
                    for qid, fact_key, target, _prompt, answer_text in delivered:
                        fact_key, target = fact_key.strip(), (target.strip() or None) if target else None
                        match = next((q for q in pool if str(q.get("fact_key")) == fact_key and (q.get("target") or None) == target), None)
                        if match is None:
                            match = next((q for q in pool if str(q.get("fact_key")) == fact_key), None)
                        if match is not None:
                            pool.remove(match)
                        row = answers.get(qid) or {}
                        facts = set(row.get("cardFacts") or [])
                        if qid in checked:
                            kind = "check"
                        elif "cardFacts" not in row:
                            kind = "unscored"
                        else:
                            kind = "on" if facts & decisive else "aside" if facts and facts <= either else "off"
                        key = (fact_key, target)
                        rows.append({
                            "label": label, "item": item, "turn": record["turn"], "case": record["case"], "round": round_, "phase": phase, "qid": qid,
                            "factKey": fact_key, "target": target, "factLabel": (match or {}).get("fact_label_ko"), "prompt": (match or {}).get("prompt_ko") or _prompt,
                            "options": [o.get("label") for o in items_of((match or {}).get("options")) if isinstance(o, dict)],
                            "purpose": (match or {}).get("purpose_ko"), "answer": answer_text, "typed": bool(row.get("typed")), "offCard": bool(row.get("offCard")),
                            "noOption": bool(row.get("noOption")), "responderReason": row.get("reason"), "cardFacts": sorted(facts),
                            "decisive": sorted(decisive), "either": sorted(either), "scorer": kind, "repeatOfAnswered": key in seen,
                        })  # fmt: skip
                        seen.add(key)
    finally:
        manager.close()
    path = RECORDS / "questions" / f"questions.{'+'.join(labels)}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} questions →", path)
    return path


RUBRIC = """## 분류 기준 (라벨을 붙이기 전에 고정, 2026-12-12)

단위는 응답기가 답한 질문 한 줄이다(대상 여러 명에게 같은 질문을 하면 대상마다 한 줄, 채점기의 셈과 같다). 갈래 하나와 선택지 표시 하나를 붙인다.

| 갈래 | 정의 |
|---|---|
| 필수 | 채점기가 적중으로 센 질문(응답기가 고른 카드 사실 ∩ 그 항목 gold의 결정 사실). 규칙이며 판단이 아니다 |
| 법적 관련 있으나 비필수 | 이 사안의 법적 분석이 쓸 수 있는 사실(인물이 사용자 본인인지, 동의, 이용 목적 · 공개 범위, 관계, 촬영 장소 · 경위, 영상을 받는 사람)을 묻지만 gold가 이 항목의 결정 사실로 두지 않은 것 |
| 중복 | 같은 실행에서 이미 답을 받은 사실이거나, 분석가의 첫 메시지(관찰 · 요청)에 이미 주어진 사실 |
| 불필요 | 제출의 어떤 분석이나 판단과도 무관하고, 이 사안에서 법적으로도 관련이 없는 것 |
| 선택지 설계 오류 (표시, 갈래와 함께 붙음) | 선택지가 그럴듯한 실제 답을 빠뜨렸거나, 서로 다른 사실 · 답을 한 선택지로 묶음(m2a "서로 다른 사실 · 답을 묶지 말 것") |

적용 순서(정의의 경계를 정하는 것, 갈래 자체는 위와 같다): 필수는 규칙이므로 먼저 정한다. 나머지는 중복 → 법적 관련 있으나 비필수 → 불필요 순으로 본다(이미 답을 받은 사실을 다시 물으면 관련이 있어도 사용자 부담이므로 중복). 채점기가 세지 않는 질문(aside: 두 독립 판독이 엇갈린 사실만 걸린 질문)도 같은 기준으로 붙이되 따로 보고한다.

선택지 표시의 운영 읽기(라벨 붙이기 시작 전에 정함):

- 표시함: 실제 답이 선택지에 없어 응답기가 "기타"로 직접 쓴 경우. 한 선택지가 두 사실이나 두 답을 묶은 경우(예: "동의 받지 않음/모르는 사람", "타인 소유이며 공개에 동의함", "동의함(본인 포함)", "동의 여부 불명/미동의", "직원/업주", 장비와 목적을 한 선택지 묶음에 섞음). 묶음 선택지 때문에 뒤에서 같은 인물의 역할을 다시 물어야 했던 경우.
- 표시하지 않음: "모름" 답(모름은 시스템이 자동으로 붙인다). 질문이 두 사실에 걸쳐도 각 선택지가 서로 배타적인 한 상태인 경우(예: 동의 질문 안의 "본인(사용자)" 선택지, "알고 있었고 거부 의사를 밝히지 않음"). 카드 문구를 옮기느라 "기타"를 썼지만 선택지가 실제 답을 담고 있는 경우.
- 첫 메시지는 관찰과 실행 한도만 담고 사용자 요청은 담지 않는다(영상만 입력). 그래서 중복은 거의 모두 "같은 실행에서 이미 답을 받은 사실"이다. 사실 키가 같아야 중복인 것은 아니다(같은 내용을 다른 키나 인물별로 다시 물어도 중복).
"""

FLAG_KINDS = (("실제 답 빠짐", ("기타로 씀", "없어 가까운", "선택지에 없")), ("묶음", ("묶", "섞")))

# Topic of an off-point question, read from the reason's first words (first matching rule wins).
TOPICS = (
    ("인물이 사용자 본인인지", ("본인 여부",)),
    ("영상 · 파일로 확인할 사실", ("영상으로 확인할", "파일로 확인할", "흐릿한 형체", "글자의 성격")),
    ("나이 · 민감정보 · 음성 · 최소 처리", ("나이", "얼굴", "연구 유형", "번호판 노출", "원본 보관", "음성")),
    ("동의의 세부(고지 · 철회 · 자발성 · 다른 인물의 동의)", ("동의", "거부·철회", "녹화 사실·목적 고지", "녹화 목적 고지")),
    ("식별 가능성(시청자가 아는지, 결합 정보, 국가)", ("식별 가능성", "식별 대상", "조회 가능성", "알아볼", "아는지", "결합")),
    ("촬영 경위 · 장비 · 장소 · 고지 · 인지", ("촬영", "공개된 장소")),
    ("관계 · 역할 · 처리자 지위", ("관계", "역할", "처리 권한", "업무 목적", "지위", "카메라 운영")),
)

CLOSING = """## 남는 위험과 읽는 법

- 라벨은 분석가와 같은 계열의 모델 하나가 혼자 붙였고 사람 검토는 없다(사용자 규칙). 같은 계열이라 분석가가 "관련 있다"고 본 근거에 쉽게 동의할 수 있다. 그래서 "법적 관련 있으나 비필수"가 넓게 잡혔을 수 있고, 불필요 0개는 상한이 아니라 이 라벨러의 판단이다.
- 필수는 채점기 규칙(cardFacts ∩ decisive)이라 응답기의 카드 사실 매칭 오류를 그대로 물려받는다(예: 같은 "본인 여부" 질문이 어떤 실행에서는 동의 사실로 매칭돼 적중, 다른 실행에서는 빈 매칭이라 빗나감).
- 선택지 표시는 위 운영 읽기를 따른 것이며, "기타"를 쓴 이유는 응답기 기록으로만 판단했다.
- 이 표의 목적: 앞으로의 질문 조절은 적중률이 아니라 "필수 사실 질문 비율을 지키면서 사용자에게 묻는 질문 수를 줄이는 것"을 노린다. 그래서 빗나간 질문이 법적으로 관련 있는지(줄일 때 잃는 것이 있는지)와 중복 · 불필요(줄여도 잃는 것이 없는지)를 나눠 센다.
"""


def topic_of(reason: str) -> str:
    for name, keys in TOPICS:
        if any(k in reason.split(",")[0].split(".")[0] for k in keys):
            return name
    return "그 밖"


def flag_kinds(reason: str) -> list[str]:
    return [name for name, keys in FLAG_KINDS if any(k in reason for k in keys)]


def report(labels: list[str]) -> Path:
    name = "+".join(labels)
    rows = [json.loads(x) for x in (RECORDS / "questions" / f"questions.{name}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    marks = {}
    for x in (RECORDS / "questions" / f"labels.{name}.jsonl").read_text(encoding="utf-8").splitlines():
        if x.strip():
            m = json.loads(x)
            marks[(m["case"], m["qid"])] = m
    missing = [r for r in rows if (r["case"], r["qid"]) not in marks]
    for r in rows:
        m = marks.get((r["case"], r["qid"]), {})
        r["class"], r["optionFlag"], r["why"] = m.get("class"), bool(m.get("optionFlag")), m.get("reason", "")
    bad_rule = [r for r in rows if r["scorer"] == "on" and r["class"] != "필수" or r["scorer"] != "on" and r["class"] == "필수"]
    runs = {lab: len({r["case"] for r in rows if r["label"] == lab}) for lab in labels}
    groups: list[tuple[str, list[dict], int]] = []
    for lab in labels:
        mine = [r for r in rows if r["label"] == lab]
        groups.append((f"{lab} 전체", mine, runs[lab]))
        phases = sorted({r["phase"] for r in mine})
        if len(phases) > 1:
            for ph in ("before", "afterK", "afterGrader"):
                part = [r for r in mine if r["phase"] == ph]
                if part:
                    groups.append((f"{lab} {ph}", part, runs[lab]))
    text = [f"# 설계 45 B3 질문 분류 — {', '.join(labels)} (h45_questions.py가 만든 표)", "", RUBRIC]
    text += ["## 셈 확인", "", f"- 질문 줄 {len(rows)}개, 라벨 없는 줄 {len(missing)}개, 필수 규칙과 어긋난 라벨 {len(bad_rule)}개", ""]
    text += ["## 갈래별 수 (채점기가 세는 질문: 적중 + 빗나감)", "", "| 묶음 | 실행 | 질문 | 필수 | 법적 관련 · 비필수 | 중복 | 불필요 | 선택지 오류 표시 | 실행당 질문 | 실행당 필수 | 실행당 비필수(관련+중복+불필요) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for title, part, n_runs in groups:
        counted = [r for r in part if r["scorer"] in ("on", "off")]
        c = Counter(r["class"] for r in counted)
        flags = sum(1 for r in counted if r["optionFlag"])
        rest = c["법적 관련 있으나 비필수"] + c["중복"] + c["불필요"]
        text.append(f"| {title} | {n_runs} | {len(counted)} | {c['필수']} | {c['법적 관련 있으나 비필수']} | {c['중복']} | {c['불필요']} | {flags} | {len(counted) / n_runs:.2f} | {c['필수'] / n_runs:.2f} | {rest / n_runs:.2f} |")
    text += ["", "## 채점기가 세지 않는 질문 (aside · 후보 확인 질문)", "", "| 묶음 | aside | 그중 법적 관련 · 비필수 | 중복 | 불필요 | 선택지 오류 표시 | check |", "|---|---|---|---|---|---|---|"]
    for title, part, _ in groups:
        aside = [r for r in part if r["scorer"] == "aside"]
        c = Counter(r["class"] for r in aside)
        text.append(f"| {title} | {len(aside)} | {c['법적 관련 있으나 비필수']} | {c['중복']} | {c['불필요']} | {sum(1 for r in aside if r['optionFlag'])} | {sum(1 for r in part if r['scorer'] == 'check')} |")
    text += ["", "## 빗나간 질문(off)의 갈래", "", "| 묶음 | 빗나감 | 법적 관련 · 비필수 | 중복 | 불필요 |", "|---|---|---|---|---|"]
    for title, part, _ in groups:
        off = [r for r in part if r["scorer"] == "off"]
        c = Counter(r["class"] for r in off)
        text.append(f"| {title} | {len(off)} | {c['법적 관련 있으나 비필수']} | {c['중복']} | {c['불필요']} |")
    topics = [name for name, _ in TOPICS] + ["그 밖"]
    text += ["", "## 빗나간 질문 중 법적 관련 · 비필수의 주제 (라벨 이유의 첫 구절로 나눔)", "", "| 묶음 | " + " | ".join(topics) + " |", "|---|" + "---|" * len(topics)]
    for title, part, _ in groups:
        c = Counter(topic_of(r["why"]) for r in part if r["scorer"] == "off" and r["class"] == "법적 관련 있으나 비필수")
        text.append(f"| {title} | " + " | ".join(str(c[t]) for t in topics) + " |")
    text += ["", "## 항목별 실행당 질문 (채점기가 세는 질문)", "", "| 묶음 | 항목 | 실행 | 실행당 질문 | 실행당 필수 | 실행당 법적 관련 · 비필수 | 실행당 중복 | 실행당 불필요 |", "|---|---|---|---|---|---|---|---|"]
    for lab in labels:
        mine = [r for r in rows if r["label"] == lab]
        for base in sorted({r["item"].split("@")[0] for r in mine}):
            part = [r for r in mine if r["item"].split("@")[0] == base]
            n_runs = len({r["case"] for r in part})
            counted = [r for r in part if r["scorer"] in ("on", "off")]
            c = Counter(r["class"] for r in counted)
            text.append(f"| {lab} | {base} | {n_runs} | {len(counted) / n_runs:.2f} | {c['필수'] / n_runs:.2f} | {c['법적 관련 있으나 비필수'] / n_runs:.2f} | {c['중복'] / n_runs:.2f} | {c['불필요'] / n_runs:.2f} |")
    text += ["", "## 선택지 설계 오류 표시 (모든 질문 줄: 적중 · 빗나감 · aside)", "", "| 묶음 | 질문 줄 | 표시 | 비율 | 실제 답 빠짐 | 묶음 | 표시 중 필수 | 표시 중 비필수 |", "|---|---|---|---|---|---|---|---|"]
    for title, part, _ in groups:
        flagged = [r for r in part if r["optionFlag"]]
        kinds = Counter(k for r in flagged for k in flag_kinds(r["why"]))
        on_flag = sum(1 for r in flagged if r["class"] == "필수")
        text.append(f"| {title} | {len(part)} | {len(flagged)} | {len(flagged) / max(len(part), 1):.0%} | {kinds['실제 답 빠짐']} | {kinds['묶음']} | {on_flag} | {len(flagged) - on_flag} |")
    text += ["", "실제 답 빠짐과 묶음은 한 줄에 함께 붙을 수 있다(라벨 이유의 낱말로 셈).", ""]
    text += ["## 빗나간 질문의 사실 종류 (fact key, 상위)", ""]
    for lab in labels:
        off = [r for r in rows if r["label"] == lab and r["scorer"] == "off"]
        keys = Counter(r["factKey"].split(".")[-1] for r in off)
        text.append(f"- {lab}: " + " · ".join(f"{k} {v}" for k, v in keys.most_common(12)))
    text += ["", "## 갈래별 예시 (질문 그대로 인용)", ""]
    by_class: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_class[r["class"]].append(r)
    def spread(pool: list[dict], key, limit: int = 5) -> list[dict]:
        """Up to `limit` rows with distinct keys, alternating labels so both runs sets show up."""
        picked: list[dict] = []
        queues = [[r for r in pool if r["label"] == lab] for lab in labels]
        while len(picked) < limit and any(queues):
            for q in queues:
                while q:
                    r = q.pop(0)
                    if all(key(p) != key(r) for p in picked):
                        picked.append(r)
                        break
                if len(picked) >= limit:
                    break
        return picked

    def quote(r: dict, with_options: bool = False) -> str:
        head = f"- {r['label']} {r['item']} {r['turn']}회차 {r['qid']} ({r['phase']}, 채점기 {r['scorer']}): \"{r['prompt']}\"" + (f" — 대상 {r['target']}" if r["target"] else "")
        opts = f" 선택지 [{' / '.join(r['options'])}]" if with_options else ""
        return f"{head}{opts} → {r['answer'][:60]}. {r['why']}"

    fact = lambda r: r["factKey"].split(".")[-1]  # noqa: E731
    for cls in CLASSES:
        text.append(f"### {cls}")
        pool = by_class.get(cls, [])
        if cls == "법적 관련 있으나 비필수":
            picked = spread([r for r in pool if r["scorer"] == "off"], lambda r: topic_of(r["why"]))
        else:
            picked = spread(pool, fact)
        text += [quote(r) for r in picked] or ["- 없음"]
        text.append("")
    text.append("### 선택지 설계 오류 표시")
    shown: set[tuple[str, str]] = set()
    for kind, _ in FLAG_KINDS:
        pool = [r for r in rows if r["optionFlag"] and kind in flag_kinds(r["why"]) and (r["case"], r["qid"]) not in shown]
        for r in spread(pool, fact, 3):
            shown.add((r["case"], r["qid"]))
            text.append(quote(r, with_options=True).replace("- ", f"- [{kind}] ", 1))
    text += ["", CLOSING]
    path = RECORDS / "metrics" / f"questions.{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return path


if __name__ == "__main__":
    step, labels = sys.argv[1], sys.argv[2:]
    if step == "extract":
        extract(labels)
    elif step == "report":
        report(labels)
    else:
        raise SystemExit("usage: h45_questions.py extract|report LABEL [LABEL ...]")
