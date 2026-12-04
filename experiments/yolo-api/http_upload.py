"""Exercise an unmodified RunManager via a real loopback socket, with an empty case/artifact store."""
from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from privframe.core.infra.settings import CoreSettings
from privframe.core.video.io import sha256_file
from privframe.service.app import create_app
from privframe.service.runner import RunManager

ROOT = Path(__file__).resolve().parents[2]


def check(source: Path, output: Path, expected_profile: str = "service-yolo", expect_single_plate: bool = False):
    output.mkdir(parents=True, exist_ok=False)
    settings = CoreSettings()
    manager = RunManager(settings, cases_dir=output / "cases")
    assert manager.fixture is None and manager.service_profile() == expected_profile
    app = create_app(settings, manager=manager)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False) as client:
                end = time.monotonic() + 60
                while not server.started:
                    if not thread.is_alive() or time.monotonic() >= end:
                        raise RuntimeError("Uvicorn startup failed")
                    time.sleep(0.1)
                with source.open("rb") as infile:
                    res = client.post("/api/cases", files={"file": (source.name, infile, "video/mp4")})
                assert res.status_code == 201, res.status_code
                case_id = res.json()["id"]
                print(f"HTTP 201 {case_id}", flush=True)
                case = output / "cases" / case_id
                deadline = time.monotonic() + 1800
                states = []
                while time.monotonic() < deadline:
                    reply = client.get(f"/api/cases/{case_id}")
                    reply.raise_for_status()
                    status = reply.json()["status"]
                    if not states or states[-1] != status:
                        states.append(status)
                    if status.startswith("AWAITING_") or status in {"FAILED", "COMPLETED", "CANCELLED"}:
                        break
                    time.sleep(1)
                assert (case / "understanding.json").is_file() and status != "FAILED", (case_id, status)
                observations = json.loads((case / "understanding.json").read_text())
                assert observations["provenance"]["perception.plate_detector"] == "yolo-plate-api"
                evidence = case / "perception/yolo-api"
                assert all((evidence / name).is_file() for name in ("samples.jsonl", "models.json", "batches.jsonl", "track-map.json"))
                assert sum(1 for _ in (evidence / "samples.jsonl").open()) > 0
                geometry = client.get(f"/api/cases/{case_id}/geometry")
                preview = client.get(f"/api/cases/{case_id}/frame", params={"t": 1, "w": 640})
                assert geometry.is_success and preview.is_success and preview.content.startswith(b"\xff\xd8")
                (output / "frame.jpg").write_bytes(preview.content)
                record = {"case": case_id, "file": source.name, "sha256": sha256_file(source),
                          "profile": manager.get(case_id).meta["profileId"], "upload_http": res.status_code,
                          "states": states, "geometry_http": geometry.status_code, "preview_http": preview.status_code,
                          "provenance": observations["provenance"]}
                if expect_single_plate:
                    targets = reply.json()["targets"]
                    plates = [item for item in targets if item["kind"] == "plate"]
                    assert len(plates) == 1 and not any(item["kind"] == "text" for item in targets)
                    plate = plates[0]
                    plan = {"decisions": [{"id": "verify-plate", "scope": "plate", "targetId": plate["id"],
                                           "ranges": plate["ranges"], "shape": "box"}]}
                    posted = client.post(f"/api/cases/{case_id}/geometry", json=plan)
                    posted.raise_for_status()
                    projection = posted.json()
                    runs = projection["decisions"]["verify-plate"]["runs"]
                    frames = [i for first, boxes in runs for i in range(first, first + len(boxes))]
                    assert frames and len(frames) == len(set(frames))
                    for name, data in (("targets", targets), ("geometry-request", plan), ("geometry-response", projection)):
                        (output / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                    record.update(target=plate["id"], sources=plate["tracks"], geometry_post_http=posted.status_code,
                                  single_region_frames=len(frames), original_frames=len(projection["frames"]))
                (output / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
                print(json.dumps(record, ensure_ascii=False), flush=True)
        finally:
            server.should_exit = True
            thread.join(timeout=60)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--expect-profile", default="service-yolo")
    cli.add_argument("--expect-single-plate", action="store_true", help="Check a clip known to contain one plate and no other text.")
    args = cli.parse_args()
    check(args.input.resolve(), args.output.resolve(), args.expect_profile, args.expect_single_plate)
