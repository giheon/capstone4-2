"""Per-video reading copies of the recorded VLM prompts and answers."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from dataset import read

TITLES = {"scene": "장면", "person": "인물"}
PROMPT_BOUNDARY = "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n"
LABELS = {
    "description_ko": "인물 설명",
    "position_ko": "화면 속 위치",
    "depiction": "등장 방식",
    "age_band": "외형상 연령대",
    "appearance": "외형적 특징",
    "role_cues": "역할 단서",
    "observed_actions": "관찰한 행동",
    "privacy_contexts": "사생활 관련 맥락",
    "linked_cues": "주변 단서와의 관계",
    "scene_person_matches": "모델이 제안한 장면 인물 연결",
    "uncertainties": "불확실한 점",
    "label_ko": "장면명",
    "scene_description": "장면 설명",
    "place_type": "장소 유형",
    "setting": "공간과 배경",
    "recording_context": "촬영 맥락",
    "contextual_cues": "주변 단서",
    "person_descriptions": "장면 속 임시 인물",
    "description": "관찰 내용",
    "kind": "종류",
    "body_region": "신체 부위",
    "visual_salience": "시각적 두드러짐",
    "segment_id": "장면",
    "ref": "장면 내 임시 인물",
    "basis": "연결 근거",
}


def literal(value):
    """Keep model text as visible text, including literal Markdown and HTML."""
    if not isinstance(value, str) or not value:
        return json.dumps(value, ensure_ascii=False)
    return re.sub(r"([\\*_`\[\]|])", r"\\\1", html.escape(value, quote=False))


def field_lines(data):
    # Put the model's description first, then keep the remaining recorded fields in order.
    preferred = ["description_ko", "label_ko", "scene_description"]
    keys = dict.fromkeys([key for key in preferred if key in data] + list(data))
    lines = []
    for key in keys:
        value = data[key]
        lines.extend([f"### {LABELS.get(key, key)}", ""])
        if isinstance(value, list) and value:
            for number, entry in enumerate(value, 1):
                if isinstance(entry, dict) and entry:
                    for i, (name, item) in enumerate(entry.items()):
                        bullet = f"{number}. " if i == 0 else " " * (len(str(number)) + 2) + "- "
                        lines.append(f"{bullet}**{LABELS.get(name, name)}**  {literal(item)}")
                else:
                    lines.append(f"- {literal(entry)}")
        else:
            lines.append(literal(value))
        lines.append("")
    return lines


def instruction_lines(text):
    """Display the embedded schema example as JSON and let instruction paragraphs wrap."""
    lines = text.split("\n")
    if "{" in lines and "}" in lines:
        start = lines.index("{")
        stop = len(lines) - list(reversed(lines)).index("}")
        if start < stop:
            return [*lines[:start], "```json", *lines[start:stop], "```", *lines[stop:], ""]
    return [text, ""]


def request_links(folder, case, stem, attempts):
    labels = {"accepted": "채택", "invalid_response": "형식 검증 실패", "provider_error": "공급자 오류"}
    links = []
    for file in sorted(folder.glob(f"{stem}-*.json")):
        number = int(file.stem.split("-")[-1])
        status = attempts.get(number, "")
        name = f"{'요청' if stem == 'request' else '원응답'} {number}"
        if stem == "response" and status:
            name += " · " + labels.get(status, status)
        links.append(f"[{name}](../{file.relative_to(case).as_posix()})")
    return links


def input_lines(inp, folder, case, attempts, target, kind, instructions, shared_scenes):
    rel = "../" + folder.relative_to(case).as_posix()
    if not inp:
        return ["전송한 프롬프트가 기록되지 않았다.", ""]
    inputs = []
    ref = "prompt.txt" if (folder / "prompt.txt").is_file() else "input.json"
    inputs.extend(
        [
            " · ".join(
                [
                    f"[실제 프롬프트 원문]({rel}/{ref})",
                    f"[이 대상의 출력]({kind}-output.md#{target.lower()})",
                    *request_links(folder, case, "request", attempts),
                ]
            ),
            "",
        ]
    )
    prefix, boundary, payload = inp["prompt"].rpartition(PROMPT_BOUNDARY)
    if boundary:
        number = instructions.setdefault(prefix, len(instructions) + 1)
        context = json.loads(payload)
        refs = [f"[모델 지시문](#지시문-{number})"]
        for sid, description in context.get("scene_descriptions", {}).items():
            signature = (sid, json.dumps(description, sort_keys=True, ensure_ascii=False))
            index = shared_scenes.setdefault(signature, len(shared_scenes) + 1)
            refs.append(f"[전달된 {sid} 장면 설명](#참조-장면-{index})")
        inputs.extend([" · ".join(refs), ""])
        inputs.extend([f"**전송 대상** {literal(context['target_id'])}", ""])
        if "scene_descriptions" in context and not context["scene_descriptions"]:
            inputs.extend(["전달된 장면 설명 `{}`", ""])
    else:
        number = instructions.setdefault(inp["prompt"], len(instructions) + 1)
        inputs.extend([f"[모델 지시문 전문](#지시문-{number})", ""])
        context = {}
    if inp["images"]:
        inputs.extend(
            [
                "| 순서 | 장면 | 프레임 | 시각(초) | 트랙 | 보낸 이미지 |",
                "|---:|---|---:|---:|---|---|",
            ]
        )
        for image in inp["images"]:
            role = {"scene": "장면", "boxed": "대상을 표시한 전체 프레임", "crop": "크롭"}.get(
                image["role"], image["role"]
            )
            inputs.append(
                f"| {image['image_index']} | {image['segment_id']} | {image['frame_index']} | {image['time_s']:.3f} | {image['track_id'] or '—'} | [{role}]({rel}/{image['file']}) |"
            )
        inputs.append("")
    if context:
        # The compact frame table is for scanning. Keep *every* transmitted coordinate,
        # timestamp and current or future context field in the expanded version.
        details = {k: v for k, v in context.items() if k != "scene_descriptions"}
        inputs.extend(
            [
                "<details><summary>이미지별 좌표·PTS를 포함한 전송 데이터</summary>",
                "",
                "```json",
                json.dumps(details, ensure_ascii=False, indent=2),
                "```",
                "",
                "</details>",
                "",
            ]
        )
    return inputs


def write_readable(case: Path) -> None:
    run = read(case / "run.json")
    ledger = read(case / "perception/linked_observations.json")
    destination = case / "review"
    destination.mkdir(exist_ok=True)
    for kind, title in TITLES.items():
        rows = ledger["scenes" if kind == "scene" else "people"]
        key = "segment_id" if kind == "scene" else "source_person_id"
        called = [row for row in rows if row.get("request_dir")]
        skipped = [row for row in rows if not row.get("request_dir")]
        inputs = [f"# {run['id']} · {title} 설명 입력 프롬프트", ""]
        outputs = [f"# {run['id']} · {title} 설명 출력", ""]
        nav = " · ".join(f"[{row[key]}](#{row[key].lower()})" for row in called)
        for page, action, label in [(inputs, "output", "출력"), (outputs, "input", "입력 프롬프트")]:
            page.extend([f"[영상 검수](../README.md) · [{title} 설명 {label}]({kind}-{action}.md)", ""])
            if nav:
                page.extend([nav, ""])
            else:
                page.extend([f"이 영상의 {title} VLM 호출은 0건이다.", ""])
        instructions = {}
        shared_scenes = {}
        for row in called:
            target = row[key]
            folder = case / row["request_dir"]
            rel = "../" + folder.relative_to(case).as_posix()
            inp = read(folder / "input.json") if (folder / "input.json").exists() else None
            result = read(folder / "result.json")
            log = folder / "attempts.jsonl"
            entries = map(json.loads, log.read_text(encoding="utf-8").splitlines()) if log.exists() else []
            attempts = {entry["attempt"]: entry["status"] for entry in entries}
            audit_link = f"[시도별 상태]({rel}/attempts.jsonl)" if log.exists() else ""
            for page in (inputs, outputs):
                page.extend([f"## {target}", ""])
                if kind == "person" and row["person_id"] != target:
                    page.extend([f"원 추적 그룹 **{target}** · 통합 후 처리 그룹 **{row['person_id']}**", ""])
            inputs.extend(input_lines(inp, folder, case, attempts, target, kind, instructions, shared_scenes))
            sources = [
                f"[이 대상의 입력 프롬프트]({kind}-input.md#{target.lower()})",
                f"[결과 JSON]({rel}/result.json)",
                *request_links(folder, case, "response", attempts),
            ]
            if audit_link:
                sources.append(audit_link)
            outputs.extend([" · ".join(sources), ""])
            if result.get("status") == "failed":
                outputs.extend(
                    [
                        "**인물 설명 실패**" if kind == "person" else "**장면 설명 실패**",
                        "",
                        literal(result["error"]),
                        "",
                    ]
                )
            elif "result" in result:
                outputs.extend(field_lines(result["result"]))
        for (sid, encoded), number in shared_scenes.items():
            inputs.extend([f"## 참조 장면 {number}", "", f"**장면 ID** {sid}", ""])
            inputs.extend(field_lines(json.loads(encoded)))
        for text, number in instructions.items():
            inputs.extend([f"## 지시문 {number}", "", *instruction_lines(text)])
        if skipped:
            for page in (inputs, outputs):
                page.extend(
                    [
                        f"## 설명 미선정 {len(skipped)}개 그룹",
                        "",
                        "| 원 인물 그룹 | 처리 그룹 | 사유 |",
                        "|---|---|---|",
                    ]
                )
                for row in skipped:
                    reason = row.get("reason") or row["status"]
                    reason = (
                        "인물 설명 선정 범위 밖" if reason == "outside_description_scope" else literal(reason)
                    )
                    page.append(f"| {row[key]} | {row.get('person_id') or '—'} | {reason} |")
                page.append("")
        for action, page in [("input", inputs), ("output", outputs)]:
            (destination / f"{kind}-{action}.md").write_text(
                "\n".join(page).rstrip() + "\n", encoding="utf-8"
            )
