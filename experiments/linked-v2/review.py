"""Verify raw provider responses against the actual received analyst request, and index by video."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from privframe.core.analyst.linked_observations import LAYOUT

from dataset import LOCAL_YOLO_STUDY, ROOT, read, write
from detection_video import ensure_detection_video
from readable import write_readable


def pointer(value, location):
    for part in location.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def leaves(value, path=""):
    if isinstance(value, (dict, list)) and value:
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            token = str(key).replace("~", "~0").replace("/", "~1")
            yield from leaves(item, path + "/" + token)
    else:
        yield path, value


def same(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(
        b, sort_keys=True, ensure_ascii=False
    )


def markdown(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def exact_text_copy(path, value):
    """Materialize a missing convenience copy; verify an existing copy without overwriting it."""
    content = value.encode("utf-8")
    if not path.exists():
        path.write_bytes(content)
    return path.read_bytes() == content


def update_json(path, data):
    if not path.is_file() or read(path) != data:
        write(path, data)


def at_message_value(lines, location, expected):
    if not location:
        return False
    try:
        literal = json.JSONDecoder().raw_decode(lines[location["line"] - 1][location["column"] :])[0]
        return same(expected, pointer(literal, location["pointer"]))
    except (IndexError, KeyError, ValueError, TypeError):
        return False


def table_text(value):
    return str(value or "—").replace("|", "&#124;").replace("\n", " ")


def verify(case):
    understanding = read(case / "understanding.json")
    ledger = read(case / "perception/linked_observations.json")
    first = read(case / "analyst/first-model-input.json")
    dispatch = read(case / "analyst/model-start.json")
    reply = read(case / "analyst/model-reply.json")
    text = first["human_text"]
    lines = text.split("\n")
    checked, issues, protocol_changes, stats = [], [], [], Counter()

    def check(test, description):
        if not test:
            issues.append(description)

    check(same(ledger, understanding["linked_observations"]), "통합 전후 연결 정보 불일치")
    humans = [m for batch in dispatch["messages"] for m in batch if m["type"] == "human"]
    actual = humans[0]["content"]
    if isinstance(actual, list):
        actual = "".join(b.get("text", "") if isinstance(b, dict) else b for b in actual)
    check(
        actual == text and dispatch["human_text_sha256"] == hashlib.sha256(text.encode()).hexdigest(),
        "실제 모델 입력 첫 메시지 불일치",
    )
    check(
        dispatch["run_id"] == reply["run_id"] and bool(reply["result"]["generations"]),
        "모델 응답 영수증 불일치",
    )
    check(exact_text_copy(case / "analyst/first-message.txt", text), "첫 메시지 텍스트 사본 불일치")
    scene_results = {s["id"]: s["description"] for s in understanding["segments"]}
    sources = [
        ("scene", s["segment_id"], s, f"/segments/{idx}/description")
        for idx, s in enumerate(ledger["scenes"])
    ]
    sources += [
        ("person", p["source_person_id"], p, f"/linked_observations/people/{idx}/attributes")
        for idx, p in enumerate(ledger["people"])
    ]
    run = read(case / "run.json")
    code_record = run.get("code_record", "provenance.json")
    try:
        video = ensure_detection_video(case).relative_to(case).as_posix()
    except FileNotFoundError:
        # A portable evidence archive can still be reviewed without the source video or proxy.
        video = None
    video_links = [
        f"**[탐지 결과 영상 재생 (MP4)]({video})**" if video else "탐지 영상 생성에 필요한 파일 미확보"
    ]
    original = next((ROOT / name for name in run["source"]["paths"] if (ROOT / name).is_file()), None)
    if original:
        video_links.append(f"[원본 영상]({quote(os.path.relpath(original, case))})")
    if video:
        video_links.append("[박스·트랙 범례](review/detections.json)")
    index = [
        "# " + run["id"] + " 실행 검수",
        "",
        " · ".join(video_links),
        "",
        "**[분석가에게 실제로 전달된 첫 메시지 전문](analyst/first-message.txt)**",
        "",
        "| 모델 | 입력 프롬프트 | 출력 결과 |",
        "|---|---|---|",
        "| 장면 설명 VLM | [장면별 입력 프롬프트](review/scene-input.md) | [장면별 출력 전문](review/scene-output.md) |",
        "| 인물 설명 VLM | [인물별 입력 프롬프트](review/person-input.md) | [인물별·항목별 출력 전문](review/person-output.md) |"
        if any(row.get("request_dir") for row in ledger["people"])
        else "| 인물 설명 VLM (호출 없음) | [입력 없음](review/person-input.md) | [출력 없음](review/person-output.md) |",
    ]
    evidence_rows = [
        "| 단계·대상 | 결과 | 입력·보낸 이미지 | 호출별 요청과 원응답 |",
        "|---|---|---|---|",
    ]
    tracks = {t["id"]: t for t in understanding["tracks"]}
    pts = read(case / "pts.json")
    person_inputs, unselected = [], []
    for kind, key, item, source in sources:
        if not item.get("request_dir"):
            stats["undescribed"] += 1
            unselected.append(f"| {key} | {item.get('person_id')} | {item.get('reason')} |")
            continue
        rel = item["request_dir"]
        folder = case / rel
        inp = read(folder / "input.json") if (folder / "input.json").exists() else {}
        out = read(folder / "result.json")
        logs = (
            [json.loads(line) for line in (folder / "attempts.jsonl").read_text().splitlines()]
            if (folder / "attempts.jsonl").exists()
            else []
        )
        requests = sorted(folder.glob("request-*.json"))
        responses = sorted(folder.glob("response-*.json"))
        anchors = [f"[요청{p.stem[-2:]}]({rel}/{p.name})" for p in requests] + [
            f"[응답{p.stem[-2:]}]({rel}/{p.name})" for p in responses
        ]
        if logs:
            anchors.append(f"[채택·재시도 이력]({rel}/attempts.jsonl)")
        images = inp.get("images", [])
        links = [f"[{i['role']}·{i['segment_id']}·f{i['frame_index']}]({rel}/{i['file']})" for i in images]
        prompt_link = f"[전문]({rel}/input.json)" if inp else "요청 전 중단"
        evidence_rows.append(
            f"| {kind} {key} | [{out['status']}]({rel}/result.json) | {prompt_link} {' '.join(links)} | {' '.join(anchors)} |"
        )
        if inp:
            check(exact_text_copy(folder / "prompt.txt", inp["prompt"]), f"{key} 보관된 프롬프트 전문 불일치")
            prompt_context = json.loads(inp["prompt"].rsplit("\n", 1)[-1])
            input_images = [
                {k: v for k, v in image.items() if k not in {"file", "sha256", "size_bytes"}}
                for image in images
            ]
            check(
                prompt_context["target_id"] == key and same(prompt_context["images"], input_images),
                f"{key} 프롬프트 대상·이미지 순서 불일치",
            )
            if kind == "scene":
                check(
                    "scene_descriptions" not in prompt_context
                    and all(i.get("track_id") is None for i in images),
                    f"{key} 독립 장면 입력 불일치",
                )
            else:
                check(
                    same(prompt_context.get("scene_descriptions"), inp["scene_descriptions"]),
                    f"{key} 프롬프트와 인물별 장면 정보 불일치",
                )
            if kind == "person":
                scenes_copy = folder / "supplied-scenes.json"
                if not scenes_copy.exists():
                    write(scenes_copy, inp["scene_descriptions"])
                check(
                    same(read(scenes_copy), inp["scene_descriptions"]), f"{key} 보관된 장면 설명 사본 불일치"
                )
                person_inputs.append((key, item, rel, inp))
        for image in images:
            frame = image["frame_index"]
            check(0 <= frame < len(pts) and image["pts"] == pts[frame], f"{key} f{frame} 원본 PTS 불일치")
            if kind == "person":
                track = tracks.get(image["track_id"])
                check(
                    bool(
                        track
                        and track["segment"] == image["segment_id"]
                        and any(p["f"] == frame and p["score"] > 0 for p in track["points"])
                    ),
                    f"{key} f{frame} 직접 검출 근거 없음",
                )
            check(
                hashlib.sha256((folder / image["file"]).read_bytes()).hexdigest() == image["sha256"],
                f"{key} JPEG 해시 불일치",
            )
        for request in requests:
            body = read(request)["body"]
            check(body["model"] == inp["model"], f"{key} 요청 모델 불일치")
            if inp["adapter"] == "openrouter":
                fmt = body.get("response_format", {})
                schema = fmt.get("json_schema", {})
                check(
                    fmt.get("type") == "json_schema"
                    and schema.get("strict") is True
                    and schema.get("schema") == inp["answer_schema"],
                    f"{key} 공급자 스키마 불일치",
                )
                number = int(request.stem.split("-")[-1])
                two_lengths = (
                    number == 3 and len(logs) >= 2 and all(a.get("finish") == "length" for a in logs[:2])
                )
                expected_limit = 4000 if number == 1 else (16000 if two_lengths else 8000)
                if body.get("max_tokens") != expected_limit:
                    protocol_changes.append(
                        {
                            "request": str(request.relative_to(case)),
                            "actual_max_tokens": body.get("max_tokens"),
                            "final_max_tokens": expected_limit,
                        }
                    )
            blocks = [b for msg in body["messages"] for b in msg["content"]]
            check(any(b.get("text") == inp["prompt"] for b in blocks), f"{key} 요청 지시문 불일치")
            refs = [
                b["image_url"]["url"] if b["type"] == "image_url" else b["source"]["data"]
                for b in blocks
                if b["type"] in {"image_url", "image"}
            ]
            check(
                [r.get("$data_url", r.get("$base64")) for r in refs] == [i["file"] for i in images]
                and [r["sha256"] for r in refs] == [i["sha256"] for i in images],
                f"{key} 전송 이미지 순서·해시 불일치",
            )
        if kind == "person":
            represented = {i["segment_id"] for i in images}
            check(
                set(inp.get("scene_descriptions", {})) == represented & scene_results.keys(),
                f"{key} 직접 관측 장면 중 누락",
            )
            check(
                all(
                    s in represented and v == scene_results.get(s)
                    for s, v in inp.get("scene_descriptions", {}).items()
                ),
                f"{key} 인물에게 전달한 장면 설명·구간 불일치",
            )
        stats["images"] += len(images)
        stats["provider_requests"] += len(requests)
        stats["rejected_attempts"] += sum(log["status"] != "accepted" for log in logs)
        stats[kind + "_attempted"] += 1
        if out["status"] != "ok":
            stats["failed_sources"] += 1
            issues.append(f"{kind}/{key} 채택 가능한 출력 없음 ({out['status']}, 원시 시도 보존)")
            continue
        stats[kind] += 1
        accepted = [log for log in logs if log["status"] == "accepted"]
        if len(accepted) != 1:
            issues.append(f"{key} 원응답 채택 이력 불일치")
            continue
        hit = accepted[0]
        envelope = json.loads(read(folder / f"response-{hit['attempt']:02d}.json")["text"])
        returned = (
            envelope["choices"][0]["message"]["content"]
            if "choices" in envelope
            else next(b["text"] for b in envelope["content"] if b["type"] == "text")
        )
        check(returned == hit["text"], f"{key} 공급자 응답 본문 불일치")
        raw = json.loads(returned)
        check(
            same(raw, out["result"]) and same(raw, pointer(understanding, source)),
            f"{key} 원응답에서 통합 관찰로 전달 중 값 변경",
        )
        for tail, value in leaves(raw):
            path = source + tail
            loc = first["coverage"].get(path)
            identical = at_message_value(lines, loc, value)
            check(identical, f"{key} {path} 첫 메시지 값 불일치")
            checked.append(
                {
                    "source": f"{rel}/response-{hit['attempt']:02d}.json",
                    "response_pointer": tail,
                    "understanding_pointer": path,
                    "message_location": loc,
                    "identical": identical,
                }
            )
    stats["leaves"] = len(checked)
    stats["same_leaves"] = sum(x["identical"] for x in checked)
    stats["first_chars"] = len(text)
    stats["groups"] = len(ledger["people"])
    links = ledger.get("links") or []  # independent-v2 keeps no links: the scenes are not matched to the groups
    counts = Counter(r["status"] for r in links)
    if person_inputs:
        index.extend(
            [
                "",
                "## 인물에게 전달된 장면 설명",
                "",
                "| 원 인물 그룹 | 처리 그룹 | 출현 후보 장면 | 이미지를 보낸 장면 | 매핑 검증 | 입력 원문 |",
                "|---|---|---|---|---|---|",
            ]
        )
        for key, item, rel, inp in person_inputs:
            statuses = sorted({link["status"] for link in links if link["source_person_id"] == key})
            claim_status = ", ".join(statuses) or (
                "인물 설명 실패" if item["status"] == "failed" else "연결 제안 없음"
            )
            index.append(
                f"| {key} | {item['person_id']} | {', '.join(inp['eligible_segments'])} | {', '.join(inp['selected_segments'])} | {claim_status} | [장면 설명]({rel}/supplied-scenes.json) · [전체 지시문]({rel}/prompt.txt) |"
            )
    index.extend(["", "## 장면 인물과 추적 그룹의 대응", ""])
    if links:
        index.extend(
            [
                "| 장면과 임시 인물 | 원 그룹 → 처리 그룹 | 상태 | 검증 사유 | 모델이 제시한 근거 전문 |",
                "|---|---|---|---|---|",
            ]
        )
    else:
        index.append("장면에 대응시킬 임시 인물이나 모델의 연결 제안이 없었다.")
    for i, link in enumerate(links):
        index.append(
            f"| {link['segment_id']} / {link['ref']} | {table_text(link['source_person_id'])} → {table_text(link['person_id'])} | {link['status']} | {link['reason']} | {table_text(link['basis'])} |"
        )
        root = f"/linked_observations/links/{i}"
        if first.get("observation_layout") == LAYOUT and link["status"] != "matched":
            check(root in first["audit_only"] and all(root + tail not in first["coverage"] for tail, _ in leaves(link)),
                  f"첫 메시지에서 제외한 매핑의 검수 기록 불일치 {root}")
            continue
        for tail, value in leaves(link):
            path = root + tail
            check(
                at_message_value(lines, first["coverage"].get(path), value),
                f"매핑 검증 값 전달 불일치 {path}",
            )
    report = {
        "counts": dict(stats),
        "mapping": dict(counts),
        "issues": issues,
        "request_differences_from_final_policy": protocol_changes,
        "fields": checked,
    }
    update_json(case / "audit.json", report)
    evidence_files = {
        case / "pts.json",
        case / "understanding.json",
        case / "run.json",
        case / "events.jsonl",
        *(case / "perception").glob("*.json"),
        *(case / "analyst").glob("*.json"),
        case / "analyst/first-message.txt",
        *(path for path in (case / "perception/vlm_v2").rglob("*") if path.is_file()),
    }
    if run.get("profile") == "service-yolo":
        evidence_files.add(case / "prepared-inputs.json")
        evidence_files.update((case / "perception/yolo-api").glob("*.json*"))
    digests = {}
    for path in sorted(evidence_files):
        with path.open("rb") as evidence_file:
            digests[str(path.relative_to(case))] = hashlib.file_digest(evidence_file, "sha256").hexdigest()
    update_json(case / "evidence-sha256.json", digests)

    index.extend(
        [
            "",
            f"원응답과 첫 메시지의 값이 같은 필드 {stats['same_leaves']}/{stats['leaves']}개. 비교 단위에 빈 배열·빈 문자열도 포함한다.",
            "",
            "매핑 상태는 같은 장면 안에서 임시 인물과 추적 그룹의 시각적 대응을 검증한 결과다.",
            "",
            *["- " + issue for issue in issues],
        ]
    )
    if run.get("profile") == "service-yolo":
        index.extend(
            [
                "",
                "[이번 YOLO 검출과 입력 파일 해시 대조](prepared-inputs.json) · "
                "[얼굴·몸·번호판 서버 모델](perception/yolo-api/models.json) · "
                "[전송 프레임과 원본 좌표](perception/yolo-api/samples.jsonl) · "
                "[배치별 서버 추적 응답](perception/yolo-api/batches.jsonl) · "
                "[서버 ID와 캡스톤 트랙 대응](perception/yolo-api/track-map.json)",
            ]
        )
    if unselected:
        index.extend(
            [
                "",
                f"<details><summary>인물 설명 범위 밖 {len(unselected)}개 원그룹</summary>",
                "",
                "| 원 인물 그룹 | 처리 그룹 | 사유 |",
                "|---|---|---|",
                *unselected,
                "",
                "</details>",
            ]
        )
    index.extend(
        [
            "",
            "## 실행 근거",
            "",
            "<details><summary>전송 이미지와 호출별 요청·원응답·재시도 이력</summary>",
            "",
            *evidence_rows,
            "",
            "</details>",
            "",
            "[통합 관찰 전체](understanding.json) · [매핑 검증](perception/linked_observations.json) · [필드별 원문 대조](audit.json)",
            "",
            "[분석가 시스템 지시·도구·필드 위치](analyst/first-model-input.json) · [실제 요청](analyst/model-start.json) · [첫 응답](analyst/model-reply.json)",
            "",
            "[검출 트랙](perception/tracks.json) · [인물 그룹](perception/persons.json) · [OCR](perception/texts.json) · [글자·번호판 후보 확인](perception/candidates.json)",
            "",
            f"[영상 SHA와 실행 시각](run.json) · [코드 스냅샷·설정](../../../{code_record}) · [원본 파일 SHA-256](evidence-sha256.json) · [실행 이벤트](events.jsonl)",
        ]
    )
    if (case / "final-code-check.json").is_file():
        index.extend(["", "[최종 코드로 재계산한 인물 선정·매핑·메시지 대조](final-code-check.json)"])
    history = sorted(f for f in case.parent.glob("*/run.json") if f.parent != case)
    if history:
        index.extend(
            [
                "",
                "다른 실행 시도 "
                + " · ".join(f"[{f.parent.name}](../{f.parent.name}/run.json)" for f in history),
            ]
        )
    write_readable(case)
    markdown(case / "README.md", index)
    return report


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    output = args.output.resolve()
    profile_id = read(output / "provenance.json")["baseline"]
    detector_note = {
        "service-yolo": "이번 실험에서 세 YOLO API로 얼굴·몸·번호판을 검출하고 서버에서 추적했다. 각 영상의 검출·그룹·OCR 입력은 같은 영상의 이번 실행 파일과 해시가 일치한다. ",
        LOCAL_YOLO_STUDY: "세 YOLO API에 서버 추적 없이 보낸 실제 프레임과 원응답을 대조했다. 캡스톤에서 로컬 추적·그룹핑·OCR을 실행했으며 서비스 캐시 재사용을 껐다. ",
    }.get(profile_id, "검출·추적·OCR은 동일 입력·설정의 서비스 캐시를 사용할 수 있다. ")
    source_snapshot = output / "review-source.py"
    if not source_snapshot.exists():
        source_snapshot.write_bytes(Path(__file__).read_bytes())
    rows = read(output / "inventory.json")
    summary = {}
    index = [
        "# 영상별 실험 결과",
        "",
        "| 검수 페이지 | 탐지 결과 영상 | 장면 설명 VLM | 인물 설명 VLM | 분석가 입력 |",
        "|---|---|---|---|---|",
    ]
    metrics = [
        "| 영상 | 장면 출력 | 인물 출력 / 원그룹 | 원응답 → 첫 메시지 동일 필드 | 매핑 (성립/경합/미연결/무효) |",
        "|---|---:|---:|---:|---|",
    ]
    history = []
    for row in rows:
        latest = output / "videos" / row["id"] / "latest.json"
        if not latest.exists() and not row["registered"]:
            continue
        if not latest.exists() or read(latest)["status"] != "received":
            index.append(f"| {row['id']} | — | — | — | 실제 응답 미확인 |")
            continue
        case = latest.parent / read(latest)["attempt"]
        for attempt in sorted(latest.parent.glob("*/run.json")):
            if attempt.parent != case and read(attempt)["status"] == "received":
                old = verify(attempt.parent)
                history.append(
                    f"- [{row['id']} · {attempt.parent.name}]({attempt.parent.relative_to(output)}/README.md) · 채택한 장면 {old['counts'].get('scene', 0)}개, 인물 {old['counts'].get('person', 0)}개, 최종 미응답 {old['counts'].get('failed_sources', 0)}개"
                )
        report = verify(case)
        s = report["counts"]
        m = report["mapping"]
        summary[row["id"]] = {"attempt": case.name, **{k: v for k, v in report.items() if k != "fields"}}
        rel = case.relative_to(output)
        person_links = (
            f"[입력 프롬프트]({rel}/review/person-input.md) · [출력 전문]({rel}/review/person-output.md)"
            if s.get("person_attempted")
            else f"[입력 없음]({rel}/review/person-input.md) · [출력 없음]({rel}/review/person-output.md)"
        )
        movie_link = (
            f"[박스 영상 재생]({rel}/review/detections.mp4)"
            if (case / "review/detections.mp4").is_file()
            else "영상 파일 미확보"
        )
        index.append(
            f"| [{row['id']}]({rel}/README.md) | {movie_link} "
            f"| [입력 프롬프트]({rel}/review/scene-input.md) · [출력 전문]({rel}/review/scene-output.md) "
            f"| {person_links} | [첫 메시지 전문]({rel}/analyst/first-message.txt) |"
        )
        metrics.append(
            f"| [{row['id']}]({case.relative_to(output)}/README.md) | {s.get('scene', 0)} | {s.get('person', 0)} / {s['groups']} | {s['same_leaves']} / {s['leaves']} | "
            + " / ".join(str(m.get(k, 0)) for k in ("matched", "ambiguous", "unmatched", "invalid"))
            + " |"
        )
    totals = Counter()
    for row in summary.values():
        totals.update(row["counts"])
    index.extend(
        [
            "",
            "## 전달 및 매핑 검증",
            "",
            f"실제 분석가 첫 응답 {len(summary)}개 영상 · 장면 출력 {totals['scene']}/{totals['scene_attempted']} · 인물 출력 {totals['person']}/{totals['person_attempted']} · 첫 메시지에서 값 일치 {totals['same_leaves']:,}/{totals['leaves']:,}개",
            "",
            *metrics,
            "",
            "대상은 데이터셋 등록부의 활성 영상이다. 보관 원본·등록 전 후보와 동일 SHA의 별칭은 [파일 인벤토리](inventory.json)에 따로 남겼다.",
            "",
            "[최초 실행 조건과 소스 해시](provenance.json) · [최초 코드 스냅샷](source.tar.gz) · [기계 판독 결과](summary.json)",
            "",
            detector_note
            + "장면·인물 설명은 실호출이다. 본인·동의 질문은 미응답, 불확실한 동일인 질문은 모름으로 처리했다. 분석가가 첫 응답을 돌려준 시점까지만 측정했다.",
        ]
    )
    exceptions = [f"- {name} · {issue}" for name, row in summary.items() for issue in row["issues"]]
    if exceptions:
        index.extend(["", "## 검수 시 확인할 항목", "", *exceptions])
    if history:
        index.extend(["", "## 이전 실호출", "", *history])
    extras = [
        (filename, title)
        for filename, title in (
            ("final-code-check.json", "최종 코드 재계산 결과"),
            ("regression-final.log", "백엔드 회귀 시험 로그"),
        )
        if (output / filename).exists()
    ]
    if extras:
        index.extend(["", " · ".join(f"[{title}]({filename})" for filename, title in extras)])
    update_json(output / "summary.json", summary)
    markdown(output / "README.md", index)


if __name__ == "__main__":
    main()
