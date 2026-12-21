"""Browsable records of the experiment, in the layout of data/experiments/video/*/README.md: per video, what was sent
(images, prompt), what came back (raw responses, accepted answer), how it was judged, and the analyst's first
message each arm would have produced.

    report.py             writes DATA/README.md, DATA/prompts.md, DATA/videos/<V>/README.md and
                          DATA/videos/<V>/first-message/<arm>-run<n>.txt (free; reads stored files only)

First message: the observation part of the analyst's first message (`observations.observation_text`, which the
analyst's first request must start with, analyst/execution.py `_record_first_request`), rebuilt from the base case's
understanding.json with each described person's attributes replaced by that arm's answer of that run (a failed call
= no attributes, as the service stores it). Which persons are described is the base case's; nothing is run again.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import ARMS as B_ARMS  # noqa: E402
from common import DATA, DEMO, StoredCase, arm_prompt, prompt_hashes, read  # noqa: E402
from judge import JUDGE_A, JUDGE_B, PROMPT_V2, TRUTH  # noqa: E402
from run import CONTEXT_HEADER, spent  # noqa: E402
from stage1 import CALLS, PAIR, THIRD  # noqa: E402
from stage2 import ARMS as A_ARMS  # noqa: E402
from stage2 import CALLS as A_CALLS  # noqa: E402

from privframe.core.analyst.observations import observation_text  # noqa: E402
from privframe.core.video.observations import understanding as views  # noqa: E402
from privframe.core.video.observations.understanding import build_targets  # noqa: E402

REPO = "../../../experiments/vlm-person-input"  # from DATA
WHO_KO = {"target": "대상", "misassigned": "**오지정**", "uncertain": "불확실", "unknown": "알 수 없음", None: "—"}
WHO_RAW = {"target": "대상", "other": "다른 사람", "mixed": "섞임", "unknown": "알 수 없음"}
JUDGE_SHORT = {"claude-sonnet-5-5": "Sonnet", "gpt-5.4": "GPT", "claude-opus-5-5": "Opus"}
ARMS = (*B_ARMS, *A_ARMS)  # experiment B, then experiment A (stage2/README.md)
ARM_KO = {"B0": "B0 · 지금 (프레임 + 상자 없는 크롭)", "B1": "B1 · 프레임 + 상자 친 크롭", "B3": "B3 · 상자 친 크롭만",
          "A0": "A0 · B3 그대로 (실험 A)", "A-up": "A-up · 작은 크롭을 768로 확대", "A-cap": "A-cap · 크롭 상한 1536",
          "A-q95": "A-q95 · JPEG 품질 95"}
ROLE = {"R01": "데모", "R02": "데모", "R03": "데모", "R04": "데모", "S01": "스트레스", "S04": "스트레스"}


def cell(text: Any) -> str:
    return str(text if text is not None else "—").replace("|", "\\|").replace("\n", " ")


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f} %"


def rel(path: str, depth: int) -> str:
    return "../" * depth + path


# ---------- first message ----------


def first_message(case: StoredCase, answers: dict[str, dict | None]) -> str:
    und = views.load(case.dir / "understanding.json").model_copy(deep=True)
    for person in und.persons:
        if person.id in answers:
            person.attributes = dict(answers[person.id] or {})
    for row in (und.linked_observations or {}).get("people") or []:
        if row.get("source_person_id") in answers:
            row["attributes"] = dict(answers[row["source_person_id"]] or {})
    return observation_text(und, [t.wire() for t in build_targets(und)], case.asset.meta.duration_s, asset=case.asset)


# ---------- pages ----------


def load() -> dict[str, Any]:
    truth = read(TRUTH / "truth-v2.json")
    calls = read(CALLS) if CALLS.exists() else {}
    calls.update(read(A_CALLS) if A_CALLS.exists() else {})  # keys carry the arm, so B and A never collide
    score = read(DATA / "stage1" / "score.json") if (DATA / "stage1" / "score.json").exists() else None
    score_a = read(DATA / "stage2" / "score.json") if (DATA / "stage2" / "score.json").exists() else None
    verdicts = {j: read(JUDGE_B / f"{j}.json") for j in (*PAIR, THIRD) if (JUDGE_B / f"{j}.json").exists()}
    rows = {r["key"]: r for s in (score, score_a) if s for r in s["rows"]}
    population = read(DATA / "stage0" / "population.json")
    return {"truth": truth, "calls": calls, "score": score, "score_a": score_a, "verdicts": verdicts, "rows": rows, "population": population,
            "judge_a": JUDGE_A}


def call_links(c: dict[str, Any], depth: int) -> str:
    folder = DATA / c["path"]
    base = rel(c["path"], depth)
    images = sorted((folder / "images").glob("*.jpg"))
    responses = sorted(folder.glob("response-*.json"))
    parts = [f"[입력]({base}/input.json)", " ".join(f"[이미지 {i}]({base}/images/{p.name})" for i, p in enumerate(images, 1)),
             " ".join(f"[원응답 {i}]({base}/{p.name})" for i, p in enumerate(responses, 1)), f"[채택]({base}/result.json)"]
    return " · ".join(p for p in parts if p)


def verdict_text(key: str, data: dict[str, Any]) -> str:
    row = data["rows"].get(key)
    if row is None or row.get("who") is None:
        return "판정 전" if data["calls"][key]["status"] == "ok" else "—"
    by = row.get("who_by") or {}
    raw = " · ".join(f"{JUDGE_SHORT[j]} {WHO_RAW.get(by.get(j), '—')}" for j in (*PAIR, THIRD) if by.get(j))
    return f"{WHO_KO[row['who']]} ({raw})"


def group_section(video: str, pop: dict[str, Any], data: dict[str, Any], depth: int) -> list[str]:
    person = pop["person"]
    group = f"{video}/{person}"
    t = data["truth"][group]
    out = [f'<a id="{person}"></a>', "", f"## {person} · {t['who']}", ""]
    meta = [f"실재: {t['depiction']}", f"정체성: `{t['identity']}`", f"gold 대상: {pop['gold_target'] or '없음'}",
            f"대상 크기(긴 변 중앙값): {pop['target_long_side_median']}px", f"크롭: {', '.join('×'.join(map(str, c['size'])) for c in pop['crops'])}"]
    if t.get("excluded"):
        meta.append("**주 지표에서 제외** (" + cell(t.get("excluded")) + ")")
    out += [" · ".join(meta), ""]
    sheet = rel(f"stage0/truth/sheets/{group}.jpg", depth)
    out += [f'<img src="{sheet}" width="560" alt="정답 보기 {group}">', "",
            "정답 보기: 위는 원본 프레임 전체, 아래는 다른 시점의 넓은 크롭. 초록 상자가 대상이다 (판정자가 보는 이미지).", ""]
    if t["appearance"] or t["context"]:
        out += ["| 단서 | 내용 |", "|---|---|"]
        out += [f"| A{i} 외형 | {cell(c)} |" for i, c in enumerate(t["appearance"], 1)]
        out += [f"| C{i} 맥락 | {cell(c)} |" for i, c in enumerate(t["context"], 1)]
        out.append("")
    keys = {(c["arm"], c["run"]): k for k, c in data["calls"].items() if c["video"] == video and c["person"] == person}
    first = {arm: keys.get((arm, 1)) for arm in ARMS}
    out += ["**보낸 이미지** (세 회차 모두 같은 바이트다. 1회차 것을 보인다)", "", "| 조건 | 이미지 |", "|---|---|"]
    for arm in ARMS:
        k = first[arm]
        if not k:
            out.append(f"| {ARM_KO[arm]} | {'입력이 A0와 바이트 단위로 같아 돌리지 않았다' if arm in A_ARMS and arm != 'A0' else '아직 없음'} |")
            continue
        folder = DATA / data["calls"][k]["path"]
        imgs = " ".join(f'<img src="{rel(data["calls"][k]["path"], depth)}/images/{p.name}" height="150">' for p in sorted((folder / "images").glob("*.jpg")))
        out.append(f"| {ARM_KO[arm]} | {imgs} |")
    out += ["", "**응답과 판정**", "",
            "| 조건 · 회차 | 대상 판정 (최종 · 판정자별) | 실재 | 단서 A · C | 심각 오기술 | 시도 · 비용 | 인물 설명 (`description_ko`) |",
            "|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        for n in (1, 2, 3):
            k = keys.get((arm, n))
            if not k:
                continue
            c = data["calls"][k]
            row = data["rows"].get(k, {})
            answer = read(DATA / c["path"] / "result.json").get("result") if c["status"] == "ok" else None
            clues = f"{row['clues_present']['A']}/{row['clues_total']['A']} · {row['clues_present']['C']}/{row['clues_total']['C']}" if row and answer and not t.get("excluded") else "—"
            serious = "; ".join(f"{s['label']}: {s['text']}" for s in row.get("serious_items") or []) if row.get("who") == "target" else "—"
            desc = cell(answer.get("description_ko")) if answer else f"**최종 실패** ({', '.join(map(str, c['finishes']))})"
            out.append(f"| {arm} · {n}<br>{call_links(c, depth)} | {verdict_text(k, data)} | {cell(answer.get('depiction') if answer else None)} · {cell(answer.get('age_band') if answer else None)} "
                       f"| {clues} | {cell(serious or '없음')} | {c['attempts']}회 · ${c['usd']:.4f} | {desc} |")
    out.append("")
    return out


def video_page(video: str, data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    pops = [p for p in data["population"] if p["video"] == video]
    case_id = pops[0]["case"]
    case = StoredCase(case_id)
    m = case.asset.meta
    depth = 2  # DATA/videos/<V>/
    case_rel = rel(f"../../cases/{case_id}", depth)
    lines = [f"# {video} · 인물 VLM 입력 (실험 B: B0 · B1 · B3, 실험 A: B3 위의 해상도 요인)", "",
             f"역할: **{ROLE.get(video, '?')} 영상** ({'선택용 · R0n 거부 규칙의 기준' if video in DEMO else '선택용 · 일반화 확인'}) · "
             f"기준 관찰 `{case_id}` (프로필 v3, 분석가 앞에서 멈춤) · 길이 {m.duration_s:g}초 · {m.display_width}×{m.display_height} · {m.avg_frame_rate} fps · 프레임 {m.frame_count}", "",
             f"[원본 영상]({case_rel}/original.mp4) · [축소본]({case_rel}/proxy.mp4) · [이해 자료 understanding.json]({case_rel}/understanding.json) · "
             f"[추적 tracks.json]({case_rel}/perception/tracks.json) · [인물 묶음 persons.json]({case_rel}/perception/persons.json)", ""]
    # summary grid
    lines += ["## 묶음별 결과", "", "| 묶음 | 정답 대상 | " + " | ".join(f"{a} 1 · 2 · 3" for a in ARMS) + " |", "|---|---|" + "---|" * len(ARMS)]
    by_key = {(c["person"], c["arm"], c["run"]): k for k, c in data["calls"].items() if c["video"] == video}
    for p in pops:
        t = data["truth"][f"{video}/{p['person']}"]
        cells = []
        for arm in ARMS:
            marks = []
            for n in (1, 2, 3):
                k = by_key.get((p["person"], arm, n))
                if not k:
                    marks.append("·")
                    continue
                c = data["calls"][k]
                row = data["rows"].get(k, {})
                mark = "실패" if c["status"] != "ok" else {"target": "○", "misassigned": "**✗**", "uncertain": "?"}.get(row.get("who"), "제외" if t.get("excluded") else "판정 전")
                marks.append(f"[{mark}]({rel(c['path'], depth)}/result.json)")
            cells.append(" ".join(marks))
        lines.append(f"| [{p['person']}](#{p['person']}) | {cell(t['who'])}{' (제외)' if t.get('excluded') else ''} | " + " | ".join(cells) + " |")
    lines += ["", "○ 대상을 설명 · **✗** 다른 사람을 설명(오지정) · ? 판정자가 갈리고 세 번째 판정도 정하지 못함 · 실패 = 재호출까지 응답 없음 · "
              "· = 돌리지 않음(실험 A에서 입력이 A0와 같은 묶음). 칸을 누르면 채택 응답이 열린다.", ""]
    # first messages
    fm_dir = DATA / "videos" / video / "first-message"
    fm_dir.mkdir(parents=True, exist_ok=True)
    base_text = first_message(case, {})
    (fm_dir / "base.txt").write_text(base_text + "\n", encoding="utf-8")
    sizes = {"base": len(base_text)}
    persons = [p["person"] for p in pops]
    for arm in ARMS:
        for n in (1, 2, 3):
            keys = [by_key.get((pid, arm, n)) for pid in persons]
            if arm in A_ARMS and any(keys):
                # a factor's untouched groups have A0's input: A0's answer; groups A did not run (excluded from the
                # metrics) have B3's input: B3's answer of the same run
                keys = [k or by_key.get((pid, "A0", n)) or by_key.get((pid, "B3", n)) for k, pid in zip(keys, persons, strict=True)]
            if not all(keys):
                continue
            answers = {pid: (read(DATA / data["calls"][k]["path"] / "result.json").get("result") if data["calls"][k]["status"] == "ok" else None)
                       for pid, k in zip(persons, keys, strict=True)}
            text = first_message(case, answers)
            (fm_dir / f"{arm}-run{n}.txt").write_text(text + "\n", encoding="utf-8")
            sizes[f"{arm}-run{n}"] = len(text)
    lines += ["## 분석가 첫 메시지 (영상 관찰 부분)", "",
              "기준 관찰의 `understanding.json`에서, 설명된 인물의 속성만 그 조건 · 회차의 응답으로 바꿔 다시 만든 글이다. "
              "분석가의 첫 요청은 이 글로 시작한다. 분석가는 돌리지 않았다. "
              "실험 A의 요인 조건에서 그 요인이 입력을 바꾸지 않는 인물은 같은 회차 A0의 응답을 넣었다(입력이 같다). "
              "실험 A가 돌리지 않은 제외 묶음은 같은 회차 B3의 응답을 넣었다(A0와 입력이 같다).", "",
              "| 글 | 글자 수 |", "|---|---:|", f"| [기준 관찰 그대로 (0단계, 업체 고정 없음)](first-message/base.txt) | {sizes['base']:,} |"]
    lines += [f"| [{name}](first-message/{name}.txt) | {size:,} |" for name, size in sizes.items() if name != "base"]
    lines.append("")
    for p in pops:
        lines += group_section(video, p, data, depth)
    return "\n".join(lines) + "\n", {"case": case_id, "groups": len(pops), "calls": sum(1 for c in data["calls"].values() if c["video"] == video)}


def prompts_page(data: dict[str, Any]) -> str:
    hashes = prompt_hashes()
    sample = next((c for c in data["calls"].values() if c["video"] == "R02" and c["person"] == "person-5" and c["arm"] == "B1"), None)
    lines = ["# 지시문 전문", "",
             "인물 VLM이 읽는 글 (조건마다 첫 문단만 다르다, 설계 §4.8) 과 판정자가 읽는 글. 모델이 읽는 글이라 바꾸려면 승인이 필요하다.", ""]
    for arm in B_ARMS:
        lines += [f"## {ARM_KO[arm]} — sha256 앞 12자리 `{hashes[arm]}`", "", "```text", arm_prompt(arm), "```", ""]
    lines += [f"실험 A의 네 조건(A0 · A-up · A-cap · A-q95)은 모두 B3의 지시문(`{hashes['B3']}`)을 쓴다. 이미지만 다르다.", ""]
    lines += ["## 지시문 뒤에 붙는 이미지 목록 (예: R02 person-5, B1)", "",
              f"지시문 뒤에 `{CONTEXT_HEADER.strip()}` 머리와 함께 이미지 순서 · 프레임 · 상자 좌표가 JSON으로 붙는다.", ""]
    if sample:
        prompt = read(DATA / sample["path"] / "input.json")["prompt"]
        lines += ["```text", prompt[len(arm_prompt('B1')):].strip(), "```", ""]
    lines += ["## 판정 지시문 v2 (Sonnet 5.5 · GPT-5.4 · Opus 5.5 공통)", "",
              f"근거와 검증: [judge-v2.md]({REPO}/stage0/judge-v2.md). `{{who}}` 등은 묶음의 정답 자료로, `{{claims}}`는 설명을 번호 붙인 항목으로 채운다.", "",
              "```text", PROMPT_V2, "```", ""]
    return "\n".join(lines)


def index_page(data: dict[str, Any], videos: dict[str, dict[str, Any]]) -> str:
    score = data["score"]
    lines = ["# 인물 VLM 입력 실험 (B → A) · 실호출 기록", "",
             f"[설계]({REPO}/design.md) · [0단계 결과]({REPO}/stage0/README.md) · [판정 방법 v2]({REPO}/stage0/judge-v2.md) · "
             f"**[1단계(실험 B) 규칙과 결과]({REPO}/stage1/README.md)** · **[2단계(실험 A) 규칙과 결과]({REPO}/stage2/README.md)** · "
             "[지시문 전문](prompts.md) · [지출 장부](spend.jsonl) · [B 채점 전체](stage1/score.json) · [A 채점 전체](stage2/score.json)", ""]
    if score and "candidates" in score.get("rules", {}):
        lines += ["## 실험 B 결과 (선택용 주 묶음 23개 × 3회)", "", "| 지표 | B0 지금 | B1 크롭에도 상자 | B3 크롭만 |", "|---|---:|---:|---:|"]
        arms = score["arms"]

        def row(label, get):
            lines.append(f"| {label} | " + " | ".join(get(arms[a]) for a in B_ARMS) + " |")
        row("대상 오지정률 (불확실 = 오류)", lambda a: pct(a["all"]["misassigned_rate"]["uncertain_as_error"]))
        row("대상 오지정률 (불확실 뺌)", lambda a: pct(a["all"]["misassigned_rate"]["uncertain_left_out"]))
        row("　R0n (데모) · 불확실 = 오류", lambda a: pct(a["R0n"]["misassigned_rate"]["uncertain_as_error"]))
        row("　S0n · 불확실 = 오류", lambda a: pct(a["S0n"]["misassigned_rate"]["uncertain_as_error"]))
        row("단서 포착률 · 외형", lambda a: pct(a["all"]["clue_capture"]["A"]))
        row("단서 포착률 · 맥락", lambda a: pct(a["all"]["clue_capture"]["C"]))
        row("최종 실패", lambda a: f"{a['all']['failed']}/{a['all']['calls']}")
        row("첫 시도 성공률", lambda a: pct(a["all"]["first_attempt_ok_rate"]))
        row("실물 구분 오류율 (참고)", lambda a: pct(a["all"]["depiction_error_rate"]))
        row("틀린 묘사 비율 (참고)", lambda a: pct(a["all"]["wrong_claim_rate"]))
        row("심각한 오기술 (대상 설명 중)", lambda a: f"{a['all']['serious']['descriptions']}/{a['all']['serious']['of_target']}")
        row("호출당 비용", lambda a: f"${a['all']['usd_per_call']:.4f}")
        row("호출 시간 중앙값", lambda a: f"{a['all']['seconds_median']}초")
        cands = score["rules"]["candidates"]
        names = {"1_misassignment_down": "1 오지정이 준다 (묶음 단위 95 % 구간)", "2_clues_kept": "2 단서를 잃지 않는다 (5 %p)",
                 "4_leave_one_video_out": "4 영상 하나를 빼도 나빠지지 않는다", "5_demo_veto": "5 R0n 거부 규칙", "6_failures_not_up": "6 최종 실패가 늘지 않는다 (3 %p)"}
        lines += ["", "| 미리 정한 규칙 | B1 | B3 |", "|---|---|---|"]
        for key, label in names.items():
            lines.append(f"| {label} | " + " | ".join("통과" if cands[c][key]["pass"] else "**걸림**" for c in ("B1", "B3")) + " |")
        lines.append("| 보류: 심각한 오기술 | " + " | ".join("**보류**" if cands[c]["hold_serious_misdescription"]["hold"] else "해당 없음" for c in ("B1", "B3")) + " |")
        lines += ["", f"선택: **{score['rules']['choice']['arm']}** — {score['rules']['choice']['why']}. 규칙별 수치는 [1단계 기록]({REPO}/stage1/README.md) §7, 검수에서 정할 것은 §11.", ""]
        findings = DATA / "stage1" / "findings.md"
        if findings.exists():
            lines += [findings.read_text(encoding="utf-8").strip(), ""]
    score_a = data.get("score_a")
    if score_a and "question1" in score_a and "stopped" not in score_a["question1"]:
        arms_a = [a for a in A_ARMS if a in score_a["arms"]]
        lines += ["## 실험 A 결과 (B3 위에서 요인 하나씩, 요인 조건은 입력이 바뀌는 묶음만)", "",
                  "| 지표 | " + " | ".join(ARM_KO[a] for a in arms_a) + " |", "|---|" + "---:|" * len(arms_a)]

        def row_a(label, get):
            lines.append(f"| {label} | " + " | ".join(get(score_a["arms"][a]["all"]) for a in arms_a) + " |")
        row_a("호출", lambda t: str(t["calls"]))
        row_a("대상 오지정", lambda t: f"{t['mis']} (+ 불확실 {t['unc']})")
        row_a("단서 포착률 · 외형", lambda t: pct(t["clue_capture"]["A"]))
        row_a("단서 포착률 · 맥락", lambda t: pct(t["clue_capture"]["C"]))
        row_a("실물 구분 오류율", lambda t: pct(t["depiction_error_rate"]))
        row_a("최종 실패", lambda t: f"{t['failed']}/{t['calls']}")
        q1 = score_a["question1"]
        lines += ["", "| 질문 1 (같은 묶음의 A0 대비) | " + " | ".join(ARM_KO[f] for f in q1) + " |", "|---|" + "---|" * len(q1)]
        for key, label in (("1_clues_up", "1 단서가 오른다 (95 % 구간이 0보다 위)"), ("2_misassignment", "2 오지정이 A0 최악 회차 이하"),
                           ("3_demo_veto", "3 R0n 거부 규칙"), ("4_failures", "4 최종 실패 +3 %p 이내")):
            lines.append(f"| {label} | " + " | ".join("통과" if q1[f][key]["pass"] else "**걸림**" for f in q1) + " |")
        lines.append("| 보류: 심각한 오기술 | " + " | ".join("**보류**" if q1[f]["hold_serious"]["hold"] else "해당 없음" for f in q1) + " |")
        final = score_a["final"]
        lines += ["", f"최종 후보: **{final['candidate']}** — {final.get('why', '')}. 수치와 해석은 [2단계 기록]({REPO}/stage2/README.md) §6~§8, "
                  f"검수에서 정할 것은 §10.", ""]
    lines += ["## 영상별 실호출 기록", "", "| 영상 | 역할 | 인물 묶음 | 호출 | 입력 · 이미지 · 원응답 · 판정 · 첫 메시지 |", "|---|---|---:|---:|---|"]
    for video, v in videos.items():
        lines.append(f"| {video} | {ROLE.get(video, '?')} | {v['groups']} | {v['calls']} | [{video} 기록](videos/{video}/README.md) |")
    lines += ["| R04 | 데모 | 0 | 0 | 기준 관찰에 인물 VLM 입력 묶음이 없다 |",
              "| S02 · S05 | 확인용 | — | — | 조건 선택이 끝날 때까지 열지 않는다 (설계 §4.5) |", ""]
    lines += ["## 조건", "",
              "1. **B0 (지금 서비스):** 축소본 프레임 1장(대상에 빨간 상자) + 원본 크롭 최대 3장(상자 없음).",
              "2. **B1:** B0와 같은 이미지에, 크롭에도 검출 상자 바로 바깥에 빨간 띠를 그린다. 띠 굵기는 보내는 이미지에서 상자 짧은 변의 5.5 %(1~3px). 그린 뒤 한 번만 JPEG 80으로 저장한다.",
              "3. **B3:** B1의 크롭만 보낸다(프레임 없음).",
              "", "지시문은 이미지를 설명하는 첫 문단만 다르다([전문](prompts.md)). 프레임 고르기 · 크롭 영역 · 이미지 수는 서비스의 `person_image_plan` 그대로다. "
              "모델 `qwen/qwen3.6-35b-a3b`, 업체 CoreWeave(fp8) 고정(대체 없음), 서비스와 같은 요청 본문과 출력 한도 사다리(4,000 → 8,000 → 16,000). "
              "252회를 고정한 시드로 섞어 4개씩 동시에 보냈다.", "",
              "판정: Sonnet 5.5와 GPT-5.4가 모든 설명을 조건을 모른 채 판정하고, 대상 판정(대상 / 오지정 / 알 수 없음)이 갈리면 Opus 5.5가 따로 판정한다. "
              "단서와 묘사 항목은 GPT-5.4. 판정자 점검용 미끼 22개가 섞여 있다([목록](stage1/decoys.json)).", "",
              "**실험 A** (B3 위에서, 지시문은 B3 그대로): A0 = B3 · A-up = 긴 변 768 미만 크롭을 3차 보간으로 768까지 키우고 띠도 같은 배율로 · "
              "A-cap = 크롭 상한 768 → 1536 · A-q95 = JPEG 품질 95. 입력이 A0와 바이트 단위로 같은 묶음은 돌리지 않았다. "
              "제외 묶음 5개는 돌리지 않았다. 210회, 판정과 미끼는 실험 B와 같다.", "",
              "## 재현", "", "저장소 루트에서:", "",
              "    P=experiments/vlm-person-input/scripts",
              "    uv run --no-sync python $P/stage1.py calls            # 유료, 이어 하기 가능",
              "    uv run --no-sync python $P/stage1.py items",
              "    uv run --no-sync python $P/stage1.py judge claude-sonnet-5-5 && uv run --no-sync python $P/stage1.py judge gpt-5.4   # 유료",
              "    uv run --no-sync python $P/stage1.py third            # 유료",
              "    uv run --no-sync python $P/score_b.py && uv run --no-sync python $P/report.py",
              "    uv run --no-sync python $P/stage2.py inputs && uv run --no-sync python $P/stage2.py calls   # 실험 A, 유료",
              "    uv run --no-sync python $P/stage2.py items && uv run --no-sync python $P/stage2.py judge claude-sonnet-5-5 && uv run --no-sync python $P/stage2.py judge gpt-5.4",
              "    uv run --no-sync python $P/stage2.py third && uv run --no-sync python $P/score_a.py && uv run --no-sync python $P/report.py", "",
              f"[B 호출 목록](stage1/calls.json) · [B 호출 로그](stage1/calls.log) · [A 호출 목록](stage2/calls.json) · [A 호출 로그](stage2/calls.log) · "
              f"[A 이미지 sha256 · 크기](stage2/inputs.json) · 지출 장부 합계 ${spent():.4f}", ""]
    return "\n".join(lines)


def main() -> None:
    data = load()
    videos = {}
    for video in sorted({p["video"] for p in data["population"]}, key=lambda v: (v not in DEMO, v)):
        page, info = video_page(video, data)
        folder = DATA / "videos" / video
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "README.md").write_text(page, encoding="utf-8")
        videos[video] = info
        print(folder / "README.md", info)
    (DATA / "prompts.md").write_text(prompts_page(data), encoding="utf-8")
    (DATA / "README.md").write_text(index_page(data, videos), encoding="utf-8")
    print(DATA / "README.md")


if __name__ == "__main__":
    main()
