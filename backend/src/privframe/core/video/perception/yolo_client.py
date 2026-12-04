"""Vision Lab image API contract. Server boxes are xywh in uploaded-image pixels."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import math
import re
import time
from collections.abc import Sequence
from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any
from urllib.parse import urlsplit

import cv2
import httpx
import numpy as np

from privframe.core.infra.settings import CoreSettings, secret
from privframe.core.video.perception.common import PerceptionError, iou


_ROUTES = {"face": "v1/faces", "plate": "v1", "person": "v1/bodies"}
_CLASS_NAMES = {"face": "face", "plate": "License_Plate", "person": "person"}
_PUBLIC_MODEL_FIELDS = ("id", "weights_file", "weights_sha256", "pipeline", "classes",
                        "vehicle", "defaults", "runtime", "server_version")
_RETRYABLE = {408, 409, 429, 500, 502, 503, 504}
_MAX_IMAGES = 32
MAX_IMAGE_SIDE = 4096
_MAX_BODY_BYTES = 32 * 1024**2
_SESSION_IDLE_S = 600


@dataclass(frozen=True)
class Detection:
    box: tuple[float, float, float, float]
    score: float
    track_id: int | None = None
    ambiguous_index: int | None = None  # position in the unmodified frame's detections when this ID is shared


@dataclass(frozen=True)
class _TrackState:
    last_frame: int
    next_id: int
    request_started_at: float


def _positive_size(value: Any) -> bool:
    return type(value) is int and 320 <= value <= 1920 and value % 32 == 0


def _finite(value: Any) -> bool:
    if type(value) is int:
        return value.bit_length() < 1024
    return type(value) is float and math.isfinite(value)


def _valid_classes(kind: str, classes: Any) -> bool:
    if kind != "person":
        return classes == {"0": _CLASS_NAMES[kind]}
    # The people endpoint keeps the underlying vehicle model's person class ID.
    if not isinstance(classes, dict) or len(classes) != 1:
        return False
    class_id, name = next(iter(classes.items()))
    return name == "person" and re.fullmatch(r"0|[1-9][0-9]*", class_id) is not None


def _base_url(value: str) -> str:
    if not value or any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in value):
        raise PerceptionError("PLATE_API_URL에 올바른 서버 주소를 설정하세요.")
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        url.port  # Also validate the port before constructing the client.
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if (not host or url.username is not None or url.password is not None or url.query
                or url.fragment or not (url.scheme == "https" or url.scheme == "http" and loopback)):
            raise ValueError
    except ValueError:
        raise PerceptionError("PLATE_API_URL에는 HTTPS 또는 로컬 HTTP 서버 주소를 입력하세요.") from None
    return value.rstrip("/") + "/"


class YoloClient:
    def __init__(self, base_url: str, key: str, *, transport: httpx.BaseTransport | None = None):
        url = _base_url(base_url)
        if not key or not key.isascii() or any(not (33 <= ord(c) <= 126) for c in key):
            raise PerceptionError("PLATE_API_KEY가 없거나 형식이 잘못되었습니다.")
        self._http = httpx.Client(base_url=url, headers={"Authorization": "Bearer " + key},
                                  transport=transport, follow_redirects=False, trust_env=False,
                                  timeout=httpx.Timeout(90, connect=8))
        self.endpoint_sha256 = hashlib.sha256(url.encode()).hexdigest()
        self._models: dict[str, dict] = {}
        self._track_state: dict[tuple[str, str], _TrackState] = {}
        self.last_raw: dict[str, dict[int, dict]] = {}
        self.batches: list[dict] = []

    @classmethod
    def from_env(cls, settings: CoreSettings | None = None) -> YoloClient:
        settings = settings or CoreSettings()
        return cls(settings.plate_api_url or "", secret(settings.plate_api_key) or "")

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> YoloClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _request(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        stateful = body is not None and "track" in body
        # The detectors share a GPU queue. A concurrent video job can hold it
        # for several seconds, while an unreachable host should fail promptly.
        for attempt in range(9):
            delay = min(6.0, 0.5 * 2**attempt)
            try:
                response = self._http.request(method, path, json=body)
            except httpx.TransportError as exc:
                # A lost response may already have advanced the server's frame counter.
                if stateful and not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
                    raise PerceptionError(f"{path} 추적 요청의 처리 상태를 확인할 수 없습니다. 실험을 다시 실행하세요.") from None
                if attempt >= 2:
                    raise PerceptionError(f"{path} 네트워크 오류. 서버 연결과 응답 시간을 확인하세요.") from None
            else:
                if response.status_code in (200, 413):
                    return response
                if response.status_code in (409, 429):
                    if attempt == 8:
                        raise PerceptionError(f"{path} 검출 서버가 사용 중입니다 (HTTP {response.status_code}).")
                    retry_after = response.headers.get("Retry-After", "")
                    if retry_after.isdigit():
                        delay = max(delay, min(6.0, float(retry_after)))
                elif stateful or response.status_code not in _RETRYABLE or attempt >= 2:
                    raise PerceptionError(f"{path} 호출 실패 (HTTP {response.status_code}).")
            time.sleep(delay)
        raise AssertionError("unreachable")

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        try:
            obj = response.json()
        except ValueError:
            obj = None
        if not isinstance(obj, dict):
            raise PerceptionError("검출 서버가 JSON 객체를 반환하지 않았습니다.")
        return obj

    def model(self, kind: str) -> dict:
        if kind not in _ROUTES:
            raise PerceptionError("지원하는 검출기는 face, plate, body입니다.")
        if kind not in self._models:
            path = _ROUTES[kind] + "/model"
            response = self._request("GET", path)
            if response.status_code != 200:
                raise PerceptionError(f"{path} 호출 실패 (HTTP {response.status_code}).")
            model = self._json(response)
            if (not _valid_classes(kind, model.get("classes")) or not isinstance(model.get("id"), str)
                    or not model["id"]
                    or not re.fullmatch("[0-9a-fA-F]{64}", str(model.get("weights_sha256", "")))
                    or not isinstance(model.get("defaults"), dict)
                    or not _positive_size(model["defaults"].get("imgsz"))):
                raise PerceptionError(f"{path} 모델 클래스·가중치·입력 크기를 확인할 수 없습니다.")
            if "vehicle" in model and (not isinstance(model["vehicle"], dict) or not re.fullmatch(
                    "[0-9a-fA-F]{64}", str(model["vehicle"].get("weights_sha256", "")))):
                raise PerceptionError(f"{path} 차량 모델 가중치를 확인할 수 없습니다.")
            self._models[kind] = {k: model[k] for k in _PUBLIC_MODEL_FIELDS if k in model}
        return self._models[kind]

    def detect(self, kind: str, encoded: tuple[list[dict], dict], *, min_score: float | None = None,
               imgsz: int | None = None, track_session: str | None = None) -> dict[int, list[Detection]]:
        """Return every timeline index. A tracking session accepts ascending original frame numbers."""
        if kind not in _ROUTES:
            raise PerceptionError("지원하는 검출기는 face, plate, body입니다.")
        self.last_raw.pop(kind, None)
        self.batches = []
        images, sizes = encoded
        if not images:
            return {}
        if len(images) > _MAX_IMAGES:
            raise PerceptionError("검출 요청 한 번에 보낼 수 있는 프레임은 최대 32장입니다.")
        options: dict[str, float | int] = {"workers": 1}
        if min_score is not None:
            if not _finite(min_score) or not 0 <= min_score <= 1:
                raise PerceptionError("min_score는 0~1 사이의 유한한 값이어야 합니다.")
            if kind == "person" and min_score < 0.01:
                raise PerceptionError("몸 검출 min_score는 0.01 이상이어야 합니다.")
            options["min_score"] = min_score
        if imgsz is not None:
            if not _positive_size(imgsz):
                raise PerceptionError("imgsz는 320~1920 사이 32의 배수여야 합니다.")
            options["imgsz"] = imgsz
        track_key = (kind, track_session) if track_session is not None else None
        if track_key and (not track_session or any(a["frame"] >= b["frame"] for a, b in pairwise(images))):
            raise PerceptionError("추적 세션에 원본 프레임을 번호가 증가하는 순서로 보내야 합니다.")
        model = self.model(kind)
        class_id = next(iter(model["classes"]))
        pending = [images]
        raw: dict[int, dict] = {}
        boxes: dict[int, list[Detection]] = {}
        sub_batches = []
        while pending:
            batch = pending.pop()
            body = {"images": batch, "options": options}
            started_at = time.monotonic()
            previous = self._track_state.get(track_key) if track_key else None
            if track_key:
                if previous and batch[0]["frame"] <= previous.last_frame:
                    raise PerceptionError("추적 세션에서 이미 처리한 프레임 번호입니다.")
                if previous and started_at - previous.request_started_at >= _SESSION_IDLE_S:
                    raise PerceptionError("검출 서버의 추적 세션 유지 시간을 넘겼습니다.")
                body["track"] = {"session": track_session, "reset": previous is None}
            # Base64 is ASCII without JSON escapes. Measure the exact UTF-8 payload
            # without materializing a second copy of a potentially 32 MiB request.
            headers_only = {**body, "images": [{**image, "data": ""} for image in batch]}
            size = len(json.dumps(headers_only, ensure_ascii=False, separators=(",", ":")).encode()) + sum(len(image["data"]) for image in batch)
            response = self._request("POST", _ROUTES[kind] + "/detect", body) if size <= _MAX_BODY_BYTES else None
            if response is None or response.status_code == 413:
                if len(batch) == 1:
                    raise PerceptionError(f"{batch[0]['id']} 무손실 프레임이 검출 서버의 업로드 한도를 초과합니다 (요청 최대 32 MiB).")
                middle = len(batch) // 2
                pending.extend((batch[middle:], batch[:middle]))
                continue
            obj = self._json(response)
            actual = obj.get("model")
            vehicle = model.get("vehicle", {})
            if (not isinstance(actual, dict) or actual.get("id") != model["id"]
                    or actual.get("weights_sha256") != model["weights_sha256"]
                    or actual.get("imgsz") != options.get("imgsz", model["defaults"]["imgsz"])
                    or vehicle and actual.get("vehicle_weights_sha256") != vehicle.get("weights_sha256")):
                raise PerceptionError(f"{kind} 응답 모델·가중치·입력 크기가 실험 설정과 다릅니다.")
            meta = {k: v for k, v in obj.items() if k != "results"}
            next_track_id = None
            if track_key:
                track = _read_track_response(obj, track_session, batch, previous)
                next_track_id = track["next_track_id"]
                meta["track"] = track
            batch_boxes, batch_rows, collisions = _read_batch(obj, batch, sizes, kind, class_id, next_track_id=next_track_id)
            if track_key:
                self._track_state[track_key] = _TrackState(batch[-1]["frame"], next_track_id, started_at)
            sub_batches.append({"frames": [image["frame"] for image in batch], "options": options,
                                "tracking_request": body.get("track"), "response_meta": meta,
                                "id_collisions": collisions})
            boxes.update(batch_boxes)
            raw.update(batch_rows)
        self.last_raw[kind] = raw
        self.batches = sub_batches
        return boxes


def encode_frames(frames: Sequence[tuple[int, np.ndarray]]) -> tuple[list[dict], dict[str, tuple[int, int, int]]]:
    images = []
    sizes = {}
    for index, frame in frames:
        if type(index) is not int or index < 0:
            raise PerceptionError("프레임 번호는 0 이상의 정수여야 합니다.")
        frame_id = f"f{index:08d}"
        if frame_id in sizes:
            raise PerceptionError(f"중복된 입력 프레임 {index}.")
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
                or frame.shape[2] != 3 or frame.size == 0):
            raise PerceptionError(f"프레임 {index}은 uint8 BGR 이미지여야 합니다.")
        h, w = frame.shape[:2]
        if max(w, h) > MAX_IMAGE_SIDE:
            raise PerceptionError(f"프레임 {index}의 크기 {w}×{h}px이 검출 API 한 변 {MAX_IMAGE_SIDE}px 한도를 넘습니다.")
        ok, encoded = cv2.imencode(".png", frame, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            raise PerceptionError(f"프레임 {index}의 PNG 인코딩에 실패했습니다.")
        sizes[frame_id] = (index, w, h)
        images.append({"id": frame_id, "frame": index,
                       "data": base64.b64encode(encoded).decode("ascii")})
    return images, sizes


def _read_track_response(obj: dict, session: str, batch: list[dict], previous: _TrackState | None) -> dict:
    track = obj.get("track")
    if (not isinstance(track, dict) or track.get("session") != session
            or type(track.get("first_frame")) is not int or track["first_frame"] != batch[0]["frame"]
            or type(track.get("last_frame")) is not int or track["last_frame"] != batch[-1]["frame"]
            or type(track.get("next_track_id")) is not int or track["next_track_id"] < 1):
        raise PerceptionError("검출 서버가 요청과 일치하는 추적 세션·프레임 범위를 반환하지 않았습니다.")
    if previous and (track["next_track_id"] < previous.next_id
                     or time.monotonic() - previous.request_started_at >= _SESSION_IDLE_S):
        raise PerceptionError("검출 서버의 추적 세션이 이어졌는지 확인할 수 없습니다.")
    return track


def _read_batch(obj: dict, batch: list[dict], sizes: dict, kind: str, class_id: str, *, next_track_id: int | None = None
                ) -> tuple[dict[int, list[Detection]], dict[int, dict], list[dict]]:
    boxes = {}
    raw = {}
    collisions = []
    rows = obj.get("results")
    if not isinstance(rows, list):
        raise PerceptionError(f"{kind} 응답에 results 배열이 없습니다.")
    remaining = {image["id"] for image in batch}
    for row in rows:
        frame_id = row.get("id") if isinstance(row, dict) else None
        if not isinstance(frame_id, str) or frame_id not in remaining:
            raise PerceptionError(f"{kind} 응답에 중복되거나 요청과 다른 프레임 ID가 있습니다.")
        remaining.remove(frame_id)
        index, w, h = sizes[frame_id]
        if (type(row.get("width")) is not int or type(row.get("height")) is not int
                or (row["width"], row["height"]) != (w, h)):
            raise PerceptionError(f"{kind} {frame_id} 응답의 프레임 크기가 다릅니다.")
        if "frame" in row and (type(row["frame"]) is not int or row["frame"] != index):
            raise PerceptionError(f"{kind} {frame_id} 응답의 원본 프레임 번호가 다릅니다.")
        dets = row.get("detections")
        if not isinstance(dets, list):
            raise PerceptionError(f"{kind} {frame_id} 응답에 detections 배열이 없습니다.")
        parsed = [_detection(d, w, h, class_id, _CLASS_NAMES[kind], frame_id, next_track_id) for d in dets]
        if next_track_id is not None and len({det.track_id for det in parsed}) != len(parsed):
            parsed, events = _resolve_duplicate_ids(parsed, index)
            collisions.extend(events)
        boxes[index] = parsed
        raw[index] = row
    if remaining:
        raise PerceptionError(f"{kind} 응답에 프레임 ID가 누락되었습니다 ({', '.join(sorted(remaining))}).")
    return boxes, raw, collisions


def _same_detection(a: Detection, b: Detection) -> bool:
    """Matching all four edges within half a proxy pixel and at least 98% overlap."""
    x, y, w, h = a.box
    left, top, width, height = b.box
    edge_diffs = (x-left, y-top, (x+w)-(left+width), (y+h)-(top+height))
    return max(abs(value) for value in edge_diffs) <= 0.5 and iou(a.box, b.box) >= 0.98


def _resolve_duplicate_ids(detections: list[Detection], frame: int) -> tuple[list[Detection], list[dict]]:
    """A vehicle ID may own several plate boxes. Preserve distinct locations without assigning an identity."""
    indices = defaultdict(list)
    for index, det in enumerate(detections):
        indices[det.track_id].append(index)
    kept = dict(enumerate(detections))
    events = []
    for server_id, members in indices.items():
        if len(members) == 1:
            continue
        clusters: list[list[int]] = []
        for index in members:
            cluster = next((g for g in clusters if all(_same_detection(detections[index], detections[j]) for j in g)), None)
            if cluster is None:
                clusters.append([index])
            else:
                cluster.append(index)
        retained = []
        for cluster in clusters:
            best = max(cluster, key=lambda j: detections[j].score)
            retained.append(best)
            for index in cluster:
                if index != best:
                    del kept[index]
            if len(clusters) > 1:
                kept[best] = replace(detections[best], ambiguous_index=best)
        events.append({"frame_index": frame, "server_track_id": server_id, "raw_indices": members,
                       "clusters": clusters, "retained_indices": retained, "removed_count": len(members) - len(retained),
                       "status": "ambiguous_server_id" if len(clusters) > 1 else "same_box",
                       "reason": "distinct_boxes_share_server_id" if len(clusters) > 1 else "same_edges_and_iou"})
    return list(kept.values()), events


def _detection(det: dict, width: int, height: int, class_id: str, class_name: str, frame_id: str,
               next_track_id: int | None) -> Detection:
    if (not isinstance(det, dict) or type(det.get("class_id")) is not int
            or str(det["class_id"]) != class_id or det.get("class_name") != class_name):
        raise PerceptionError(f"{frame_id} 응답의 검출 클래스가 다릅니다.")
    score = det.get("score")
    box = det.get("box")
    if (not _finite(score) or not 0 <= score <= 1 or not isinstance(box, list)
            or len(box) != 4 or not all(_finite(v) for v in box)):
        raise PerceptionError(f"{frame_id} 응답의 점수 또는 박스 좌표가 잘못되었습니다.")
    x, y, w, h = box
    # Server independently rounds x, y, w and h to hundredths of a pixel.
    eps = 0.011
    if (w <= 0 or h <= 0 or x < -eps or y < -eps or x >= width or y >= height
            or x + w > width + eps or y + h > height + eps or x + w <= 0 or y + h <= 0):
        raise PerceptionError(f"{frame_id} 검출 박스가 프레임의 픽셀 범위를 벗어났습니다.")
    left, top = max(0., x), max(0., y)
    w = min(w + min(0., x), width - left)
    h = min(h + min(0., y), height - top)
    track_id = det.get("track_id") if next_track_id is not None else None
    if next_track_id is not None and (type(track_id) is not int or not 1 <= track_id < next_track_id):
        raise PerceptionError(f"{frame_id} 응답에 유효한 추적 ID가 없습니다.")
    return Detection((left, top, w, h), float(score), track_id)
