"""Upload registered videos to the production app and save reproducible live acceptance evidence."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient
from privframe.core.infra.settings import CoreSettings
from privframe.core.video.io import sha256_file
from privframe.service.app import create_app
from privframe.service.runner import RunManager

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/linked-v2"))
from dataset import read, write  # noqa: E402


class AcceptanceManager(RunManager):
    """Use production create; select the supported experiment stopping boundary and bypass artifact hits."""

    def __init__(self, *args, full_video: str, **kwargs):
        self.full_video = full_video
        super().__init__(*args, **kwargs)

    def create(self, source, filename, **kwargs):
        stop = (
            None if Path(filename).stem == self.full_video else {"after": ["perceive"], "shown": "perceive"}
        )
        return super().create(source, filename, reuse=False, stop=stop, **kwargs)


def registered():
    clips = {}
    for registry in sorted((ROOT / "data/datasets").glob("*/dataset.json")):
        for entry in read(registry)["items"]:
            source = registry.parent / "videos" / entry["filename"]
            if sha256_file(source) != entry["sha256"]:
                raise ValueError(f"등록 SHA-256 불일치 {source}")
            if source.stem in clips and clips[source.stem]["sha256"] != entry["sha256"]:
                raise ValueError(f"같은 영상 ID의 등록 원본이 다릅니다 {source.stem}")
            clips[source.stem] = {"source": str(source.relative_to(ROOT)), "sha256": entry["sha256"]}
    return clips


def response_ok(response):
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.url.path} HTTP {response.status_code}: {response.text[:1500]}")
    return response.json()


def continue_full(client, detail, review_dir):
    status = detail["status"]
    if status == "AWAITING_IDENTITY":
        route, payload = "identity", {"value": "unknown"}
    elif status == "AWAITING_ANSWERS":
        route, payload = (
            "answers",
            {"answers": [{"questionId": q["id"], "value": "unknown"} for q in detail["questions"]]},
        )
    elif status == "AWAITING_REVIEW":
        route, payload = "review", {"decisions": []}
    elif status == "AWAITING_AUDIT_CONFIRM":
        route, payload = (
            "audit",
            {"resolutions": [{"findingId": f["id"], "action": "apply"} for f in detail["findings"]]},
        )
    else:
        return False
    reply = client.post(f"/api/cases/{detail['id']}/{route}", json=payload)
    with (review_dir / "interactions.jsonl").open("a") as stream:
        stream.write(
            json.dumps({"status": status, "route": route, "payload": payload, "http": reply.status_code})
            + "\n"
        )
    response_ok(reply)
    return True


def run(args):
    output = args.output.resolve()
    settings = CoreSettings()
    clips = registered()
    selected = args.ids or sorted(clips, key=lambda name: (name != args.full, name))
    if not set(selected) <= clips.keys():
        raise ValueError("미등록 데이터셋 ID")
    manager = AcceptanceManager(
        settings, cases_dir=output / "cases", max_parallel=args.jobs, full_video=args.full, recover=False
    )
    if manager.service_profile() != "service-yolo" or manager.fixture is not None:
        raise RuntimeError("서비스 기본 프로필과 실 YOLO 설정을 확인하세요.")
    with TestClient(create_app(settings, manager=manager)) as client:
        ids = {}
        for name in selected:
            saved = output / "videos" / name
            saved.mkdir(parents=True, exist_ok=True)
            record = saved / "run.json"
            if record.is_file():
                prior = read(record)
                if prior["sha256"] != clips[name]["sha256"]:
                    raise ValueError(f"{name} 이전 실행과 원본이 다릅니다")
                previous_case = manager.get(prior["case_id"])
                if not (args.retry_failed and previous_case.status == "FAILED"):
                    ids[name] = prior["case_id"]
                    continue
                archive = output / "attempts" / name / previous_case.id
                archive.parent.mkdir(parents=True, exist_ok=True)
                saved.rename(archive)
                saved.mkdir()
                write(archive / "service-detail.json", previous_case.detail)
                print(f"{name} 앞선 실패 기록 보존 {previous_case.id}", flush=True)
            source = ROOT / clips[name]["source"]
            with source.open("rb") as video:
                uploaded = client.post("/api/cases", files={"file": (source.name, video, "video/mp4")})
                detail = response_ok(uploaded)
                if uploaded.status_code != 201:
                    raise ValueError(f"{name} 업로드 응답 {uploaded.status_code}")
            case = manager.get(detail["id"])
            ids[name] = case.id
            write(
                record,
                {
                    "id": name,
                    **clips[name],
                    "case_id": case.id,
                    "created_at": detail["createdAt"],
                    "entry": "POST /api/cases multipart file",
                    "profile": case.meta["profileId"],
                    "config_hash": case.meta["configHash"],
                    "reuse": case.meta["reuse"],
                    "stop_after": case.meta["stopAfter"],
                    "overrides": case.meta["overrides"],
                    "params": case.meta["params"],
                    "fixture": False,
                    "run_mode": "full" if name == args.full else "perception",
                },
            )
            print(f"{name} 업로드 HTTP {uploaded.status_code} {case.id}", flush=True)
        pending = dict(ids)
        previous = {}
        while pending:
            for name, case_id in list(pending.items()):
                case = manager.get(case_id)
                if previous.get(name) != case.status:
                    print(f"{name} {case.status}", flush=True)
                    previous[name] = case.status
                if case.running:
                    continue
                if case.status in {"QUEUED", "RUNNING"} and not case.waiting:
                    continue
                saved = output / "videos" / name
                detail = response_ok(client.get(f"/api/cases/{case_id}"))
                if name == args.full and continue_full(client, detail, saved):
                    continue
                write(saved / "service-detail.json", detail)
                if (case.dir / "understanding.json").exists():
                    geom = client.get(f"/api/cases/{case_id}/geometry")
                    response_ok(geom)
                    write(saved / "service-geometry.json", geom.json())
                if name == args.full and detail["status"] == "COMPLETED":
                    download = client.get(f"/api/cases/{case_id}/media/output?download=true")
                    download.raise_for_status()
                    write(
                        saved / "download.json",
                        {
                            "http": download.status_code,
                            "bytes": len(download.content),
                            "content_type": download.headers["content-type"],
                            "report_status": client.get(f"/api/cases/{case_id}/report.json").status_code,
                        },
                    )
                del pending[name]
            if pending:
                time.sleep(1)
    manager.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--ids", nargs="+")
    cli.add_argument(
        "--retry-failed",
        action="store_true",
        help="archive a failed case and repeat the original multipart upload",
    )
    cli.add_argument("--jobs", type=int, default=3)
    cli.add_argument(
        "--full", default="R01", help="one video to take through review, render and verification"
    )
    run(cli.parse_args())
