"""One Markdown page with every VLM answer of the baseline run (run.py): scene, person and candidate check, the images
each call was given, the attempts behind each answer, field fill rates across R01–R04, the observation part of the
analyst's first message, and the prompts as sent. Reads stored files only (free).

    uv run --no-sync python experiments/vlm-fields/scripts/report.py
"""
from __future__ import annotations

import hashlib
import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from privframe.core.analyst.linked_observations import LABELS
from privframe.core.analyst.observations import observation_text
from privframe.core.infra.settings import ROOT
from privframe.core.video.analysis.person.prompts import PERSON_PROMPT_V2_BOXED_CROPS
from privframe.core.video.analysis.scene.prompts import SCENE_PROMPT_V2
from privframe.core.video.analysis.text_plate.prompts import CANDIDATE_CHECK_PROMPT, CANDIDATE_WHAT, PLATE_LETTERING_PROMPT
from privframe.core.video.observations import understanding as views
from privframe.core.video.observations.understanding import build_targets

sys.path.insert(0, str(ROOT / "experiments" / "vlm-person-input" / "scripts"))
from common import StoredCase  # noqa: E402

CASES_JSON = ROOT / "data" / "experiments" / "vlm-fields" / "cases.json"
PAGE = ROOT / "experiments" / "vlm-fields" / "baseline.md"
CASE_LINK = "../../data/cases"  # from PAGE

SCENE_FIELDS = ("label_ko", "place_type", "setting", "scene_description", "privacy_contexts", "contextual_cues",
                "recording_context", "person_descriptions", "uncertainties")
PERSON_FIELDS = ("depiction", "age_band", "position_ko", "appearance", "description_ko", "role_cues", "observed_actions",
                 "privacy_contexts", "linked_cues", "uncertainties")
ENUMS = {"place_type", "depiction", "age_band"}
NODE_KO = {"perceive/describe_segments": "장면", "perceive/describe_persons": "인물", "perceive/check_candidates": "후보 확인"}


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def cell(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text.replace("|", "\\|").replace("\n", " ")


def label(key: str) -> str:
    return f"`{key}` ({LABELS[key]})" if key in LABELS else f"`{key}`"


# ---------- stored calls ----------


def attempts(case_dir: Path, request_dir: str | None) -> list[dict[str, Any]]:
    if not request_dir:
        return []
    folder = case_dir / request_dir
    rows = [json.loads(line) for line in (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        response = folder / f"response-{row['attempt']:02d}.json"
        row["provider"] = None
        if response.exists():
            try:
                body = json.loads(read(response).get("text", "").strip())
                row["provider"] = body.get("provider")
            except (json.JSONDecodeError, AttributeError):
                pass
    return rows


def attempt_line(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "호출 기록 없음"
    parts = [f"{r['attempt']}차 {r['status']} (끝 이유 {r.get('finish')}, 입력 {r.get('tokens_in')} · 출력 {r.get('tokens_out')} 토큰, {r.get('provider') or '?'})" for r in rows]
    usd = sum(float(r.get("usd") or 0) for r in rows)
    return " → ".join(parts) + f" · ${usd:.4f}"


def thumbs(case_id: str, request_dir: str | None, width: int) -> str:
    if not request_dir:
        return ""
    folder = ROOT / "data" / "cases" / case_id / request_dir / "images"
    if not folder.exists():
        return ""
    return " ".join(f'<img src="{CASE_LINK}/{case_id}/{request_dir}/images/{p.name}" width="{width}">' for p in sorted(folder.glob("*.jpg")))


def image_line(images: list[dict[str, Any]]) -> str:
    return ", ".join(f"{i.get('track_id') or i['segment_id']} 프레임 {i['frame_index']}" for i in images)


# ---------- field rendering ----------


def field_rows(obj: dict[str, Any], order: tuple[str, ...]) -> list[str]:
    lines = ["| 필드 | 값 |", "|---|---|"]
    keys = [k for k in order if k in obj] + [k for k in obj if k not in order]
    for key in keys:
        value = obj[key]
        if key == "appearance" or key == "person_descriptions":
            lines.append(f"| {label(key)} | {len(value)}개 (아래 표) |" if value else f"| {label(key)} | [] |")
        elif isinstance(value, list):
            lines.append(f"| {label(key)} | " + ("<br>".join(f"• {cell(v)}" for v in value) if value else "[]") + " |")
        else:
            lines.append(f"| {label(key)} | {cell(value)} |")
    return lines


def appearance_table(items: list[dict[str, Any]]) -> list[str]:
    lines = ["| kind | description | body_region | visual_salience |", "|---|---|---|---|"]
    lines += [f"| {cell(i.get('kind'))} | {cell(i.get('description'))} | {cell(i.get('body_region'))} | {cell(i.get('visual_salience'))} |" for i in items]
    return lines


def scene_people_table(items: list[dict[str, Any]]) -> list[str]:
    lines = ["| ref | description |", "|---|---|"]
    lines += [f"| {cell(i.get('ref'))} | {cell(i.get('description'))} |" for i in items]
    return lines


# ---------- field fill rates across videos ----------


def fill_table(objs: list[dict[str, Any]], order: tuple[str, ...]) -> list[str]:
    lines = ["| 필드 | 채워진 수 | 값 분포 · 길이 |", "|---|---:|---|"]
    for key in order:
        values = [o.get(key) for o in objs]
        filled = [v for v in values if v not in (None, "", [])]
        if key in ENUMS:
            detail = ", ".join(f"{k} {n}" for k, n in Counter(map(str, values)).most_common())
        elif key == "appearance":
            items = [i for v in filled for i in v]
            kinds = ", ".join(f"{k} {n}" for k, n in Counter(i.get("kind") for i in items).most_common())
            salience = ", ".join(f"{k} {n}" for k, n in Counter(i.get("visual_salience") for i in items).most_common())
            detail = f"항목 {len(items)}개 (인물당 중앙값 {statistics.median([len(v) for v in values if isinstance(v, list)] or [0]):g}) · kind: {kinds} · visual_salience: {salience}"
        elif any(isinstance(v, list) for v in values):
            counts = [len(v) for v in values if isinstance(v, list)]
            chars = [len(str(i)) for v in filled for i in v]
            detail = f"항목 수 중앙값 {statistics.median(counts or [0]):g} (최대 {max(counts or [0])}) · 항목 길이 중앙값 {statistics.median(chars) if chars else 0:g}자"
        else:
            chars = [len(str(v)) for v in filled]
            detail = f"길이 중앙값 {statistics.median(chars) if chars else 0:g}자 (최소 {min(chars or [0])} · 최대 {max(chars or [0])})"
        lines.append(f"| {label(key)} | {len(filled)}/{len(objs)} | {detail} |")
    return lines


# ---------- one video ----------


def video(name: str, entry: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    case_id = entry["case"]
    case = StoredCase(case_id)
    und = views.load(case.dir / "understanding.json")
    raw = read(case.dir / "understanding.json")
    ledger = raw.get("linked_observations") or {}
    scenes = {row["segment_id"]: row for row in ledger.get("scenes") or []}
    people = ledger.get("people") or []
    events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    llm = [e for e in events if e.get("kind") == "llm" and e.get("node") in NODE_KO]
    checks = [c for c in raw.get("checks") or []]
    first = observation_text(und, [t.wire() for t in build_targets(und)], case.asset.meta.duration_s, asset=case.asset)

    calls = Counter(NODE_KO[e["node"]] for e in llm)
    all_attempts = [a for row in [*scenes.values(), *people] for a in attempts(case.dir, row.get("request_dir"))]
    stats = {
        "case": case_id, "duration": case.asset.meta.duration_s, "segments": len(und.segments), "groups": len(und.persons),
        "described": sum(1 for r in people if r.get("attributes")), "checks_vlm": sum(1 for c in checks if c.get("basis") == "vlm"),
        "checks": len(checks), "calls": dict(calls), "attempts": len(all_attempts),
        "length_stops": sum(1 for a in all_attempts if a.get("finish") == "length"),
        "vlm_usd": round(sum(float(e.get("costUsd") or 0) for e in llm), 4),
        "vlm_s": round(sum(float(e.get("ms") or 0) for e in llm) / 1000, 1),
        "first_chars": len(first), "status": entry["status"],
        "scene_objs": [s.description for s in und.segments if s.description],
        "person_objs": [r["attributes"] for r in people if r.get("attributes")],
    }

    out = [f"## {name}", "",
           f"케이스 `{case_id}` · 길이 {stats['duration']:g}초 · 장면 {stats['segments']}개 · 추적 인물 그룹 {stats['groups']}개 · "
           f"[원본 영상]({CASE_LINK}/{case_id}/original.mp4) · [understanding.json]({CASE_LINK}/{case_id}/understanding.json)", ""]

    out += ["### 장면", ""]
    for segment in und.segments:
        row = scenes.get(segment.id, {})
        out += [f"#### {segment.id} · {segment.start:g}~{segment.end:g}초", "",
                f"상태 {row.get('status', '—')} · 보낸 프레임 {len(row.get('images') or [])}장 ({image_line(row.get('images') or [])})", "",
                f"시도: {attempt_line(attempts(case.dir, row.get('request_dir')))}", ""]
        pics = thumbs(case_id, row.get("request_dir"), 150)
        if pics:
            out += [pics, ""]
        if segment.description:
            out += field_rows(segment.description, SCENE_FIELDS) + [""]
            if segment.description.get("person_descriptions"):
                out += ["장면 속 임시 인물 (`person_descriptions`)", ""] + scene_people_table(segment.description["person_descriptions"]) + [""]
        else:
            out += ["장면 설명 없음", ""]

    out += ["### 인물", ""]
    described_ids = {r.get("person_id") for r in people}
    for index, row in enumerate(people):
        source, target = row.get("source_person_id"), row.get("person_id")
        head = f"#### {source}" + (f" (처리 대상 {target})" if target != source else "")
        out += [head, "",
                f"상태 {row.get('status')}{(' · ' + row['reason']) if row.get('reason') else ''} · 트랙 {', '.join(row.get('track_ids') or [])} · "
                f"{'처음 6명' if index < 6 else '7번째 이후'} · 보낸 크롭 {len(row.get('images') or [])}장 ({image_line(row.get('images') or [])})", "",
                f"시도: {attempt_line(attempts(case.dir, row.get('request_dir')))}", ""]
        pics = thumbs(case_id, row.get("request_dir"), 120)
        if pics:
            out += [pics, ""]
        attrs = row.get("attributes")
        if attrs:
            out += field_rows(attrs, PERSON_FIELDS) + [""]
            if attrs.get("appearance"):
                out += ["외형 (`appearance`)", ""] + appearance_table(attrs["appearance"]) + [""]
        else:
            out += ["설명 없음", ""]
    missing = [p.id for p in und.persons if p.id not in described_ids]
    if missing:
        out += [f"인물 VLM을 부르지 않은 그룹: {', '.join(missing)}", ""]
    if not people:
        out += ["인물 그룹 없음", ""]

    out += ["### 후보 확인 (글자 · 번호판)", ""]
    if checks:
        out += ["| 대상 | 종류 | 판독값(대표) | 결정 | 근거 | VLM 판정 | 신뢰도 | 이유 · VLM 관찰 |", "|---|---|---|---|---|---|---:|---|"]
        out += [f"| {c.get('target')} | {c.get('kind')} | {cell(c.get('text') or '')} | {c.get('status')} | {c.get('basis')} | {c.get('verdict') or '—'} | "
                f"{'' if c.get('confidence') is None else c['confidence']} | {cell(c.get('reason') or '')} |" for c in checks]
        out += ["", "근거 `reading`은 판독값만으로 정해져 VLM을 부르지 않은 것, `vlm`은 VLM 답으로 정해진 것이다.", ""]
    else:
        out += ["후보 없음", ""]

    out += ["### 분석가 첫 메시지의 관찰 부분", "",
            f"<details><summary>펼치기 ({len(first):,}자)</summary>", "", "```text", first, "```", "", "</details>", ""]
    return out, stats


# ---------- page ----------


def prompt_example(entries: dict[str, Any]) -> tuple[str, str] | None:
    """One person request as sent: the prompt plus the image list the service appends."""
    for entry in entries.values():
        case_dir = ROOT / "data" / "cases" / entry["case"]
        for folder in sorted((case_dir / "perception" / "vlm_v2" / "person").glob("*/*")):
            data = read(folder / "input.json")
            return f"{entry['case']} · {data.get('target')}", data["prompt"]
    return None


def page(entries: dict[str, Any]) -> str:
    sections, stats = [], {}
    for name, entry in entries.items():
        lines, stats[name] = video(name, entry)
        sections += lines
    profile = next(iter(entries.values()))["profile"]
    config = next((json.loads(line) for line in (ROOT / "data" / "cases" / next(iter(entries.values()))["case"] / "events.jsonl").read_text(encoding="utf-8").splitlines()
                   if '"run.start"' in line), {})
    total_usd = sum(s["vlm_usd"] for s in stats.values())

    head = [
        "# VLM 필드 기준 결과 (R01~R04, 서비스 기본값)",
        "",
        f"VLM 필드 프롬프트 작업 전에, 지금 서비스 기본값이 내는 VLM 답을 영상마다 한 번씩 새로 받아 모았다. "
        f"프로필 `{profile}` (설정 해시 `{config.get('configHash', '?')}`), 모델 `qwen/qwen3.6-35b-a3b` (OpenRouter, 서버 업체 고정 없음). "
        "분석가 앞(`intake`)에서 멈췄고 분석가는 돌리지 않았다. 모든 단계를 다시 계산했다(`reuse=False`).",
        "",
        "재현: `uv run --no-sync python experiments/vlm-fields/scripts/run.py` (유료, VLM만) → `uv run --no-sync python experiments/vlm-fields/scripts/report.py` (무료, 이 파일). "
        "이미지와 원응답은 `data/cases/` 아래에 있어 이 저장소를 받은 다른 컴퓨터에서는 보이지 않는다.",
        "",
        "## 요약",
        "",
        "| 영상 | 케이스 | 길이 | 장면 | 인물 그룹 / 설명됨 | 후보 / VLM 확인 | VLM 호출 (장면 · 인물 · 후보 확인) | 시도 / 출력 한도에서 잘림 | VLM 비용 · 시간 | 첫 메시지 관찰 부분 |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for name, s in stats.items():
        calls = " · ".join(str(s["calls"].get(k, 0)) for k in ("장면", "인물", "후보 확인"))
        head.append(f"| {name} | `{s['case']}` | {s['duration']:g}초 | {s['segments']} | {s['groups']} / {s['described']} | {s['checks']} / {s['checks_vlm']} | "
                    f"{calls} | {s['attempts']} / {s['length_stops']} | ${s['vlm_usd']:.4f} · {s['vlm_s']:g}초 | {s['first_chars']:,}자 |")
    head += ["", f"VLM 비용 합계 ${total_usd:.4f}. 시도 수와 잘림은 장면 · 인물 호출만 센다(후보 확인은 시도 기록을 남기지 않는다).", ""]

    head += [
        "## 이 결과를 읽는 법",
        "",
        "| 모듈 | 프롬프트 | 부르는 단위 | 보내는 이미지 | 분석가에게 가는 것 |",
        "|---|---|---|---|---|",
        f"| 장면 | `SCENE_PROMPT_V2` (`{short_hash(SCENE_PROMPT_V2)}`) | 장면마다 1번 | 축소본 프레임 최대 8장, 긴 변 768 | 모든 필드를 값 그대로 (이름표만 한글) |",
        f"| 인물 | `PERSON_PROMPT_V2_BOXED_CROPS` (`{short_hash(PERSON_PROMPT_V2_BOXED_CROPS)}`) | 추적 인물 그룹마다 1번 | 원본에서 자르고 인물에 빨간 상자를 친 크롭 최대 3장 | 모든 필드를 값 그대로 (이름표만 한글) |",
        "| 후보 확인 | `CANDIDATE_CHECK_PROMPT` · `PLATE_LETTERING_PROMPT` | 판독값만으로 정해지지 않은 글자 · 번호판 후보마다 | 상자 친 축소본 프레임 + 원본 크롭 | `observed`만 `영상 모델 확인:` 뒤에 (그대로 확인됐다는 말이면 생략) |",
        "",
        "- 장면 · 인물 필드의 한글 이름표는 `core/analyst/linked_observations.py`의 `LABELS`다. 각 표의 필드 이름 옆 괄호가 그것이다.",
        "- 원응답의 키는 알파벳 순으로 오기도 하지만, 저장된 답(`understanding.json`)과 분석가 첫 메시지는 프롬프트의 순서다. 이 문서의 표도 그 순서다.",
        "- 인물 표의 `처리 대상`이 원관찰 id와 같으면 생략했다.",
        "",
        "## 필드별 채움 현황 (R01~R04 합)",
        "",
        f"### 인물 (설명된 {sum(len(s['person_objs']) for s in stats.values())}명)",
        "",
        *fill_table([o for s in stats.values() for o in s["person_objs"]], PERSON_FIELDS),
        "",
        f"### 장면 ({sum(len(s['scene_objs']) for s in stats.values())}개)",
        "",
        *fill_table([o for s in stats.values() for o in s["scene_objs"]], SCENE_FIELDS),
        "",
    ]

    tail = ["## 부록 · 프롬프트 원문", "",
            f"### 장면 `SCENE_PROMPT_V2` (`{short_hash(SCENE_PROMPT_V2)}`)", "", "```text", SCENE_PROMPT_V2, "```", ""]
    example = prompt_example(entries)
    if example:
        tail += [f"### 인물 `PERSON_PROMPT_V2_BOXED_CROPS` (`{short_hash(PERSON_PROMPT_V2_BOXED_CROPS)}`)", "",
                 f"서비스가 실제로 보낸 글 한 건 ({example[0]}). 프롬프트 뒤에 이미지 목록(프레임 번호, 상자 좌표)이 붙는다.", "",
                 "```text", example[1], "```", ""]
    tail += ["### 후보 확인 `CANDIDATE_CHECK_PROMPT`", "", f"`{{what}}` 자리에는 {', '.join(f'{k} → {v}' for k, v in CANDIDATE_WHAT.items())}가 들어가고, `{{{{ }}}}`는 중괄호 하나로 나간다.", "",
             "```text", CANDIDATE_CHECK_PROMPT, "```", "", "### 번호판 글자 확인 `PLATE_LETTERING_PROMPT`", "", "```text", PLATE_LETTERING_PROMPT, "```", ""]
    return "\n".join(head + sections + tail)


def main() -> int:
    entries = read(CASES_JSON)
    PAGE.write_text(page(entries), encoding="utf-8")
    print(PAGE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
