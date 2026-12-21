"""Explicit import of ONE stored measurement as dataset evidence, including records without call timestamps."""

import argparse
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx

from privframe.core.infra.settings import CoreSettings
from . import export
from .hub import Hub, identity
from .trace import stable


def selected(path, row, pointer):
    if row is not None:
        if row < 1:
            raise ValueError("row numbers start at 1")
        with path.open(encoding="utf8") as src:
            for n, line in enumerate(src, 1):
                if n == row:
                    return json.loads(line)
        raise ValueError("row not found")
    data = json.loads(path.read_text(encoding="utf8"))
    if pointer != "" and not pointer.startswith("/"):
        raise ValueError("use a JSON Pointer starting with /")
    for key in pointer.split("/")[1:]:
        key = key.replace("~1", "/").replace("~0", "~")
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def record(case_root, value, with_case):
    out = {"measurement": value}
    case = value.get("case") if isinstance(value, dict) else None
    if with_case:
        if not isinstance(case, str) or Path(case).name != case or case in {".", ".."}:
            raise ValueError("selected measurement has no valid case id")
        root = (case_root / case).resolve()
        if not root.is_relative_to(case_root.resolve()) or not root.is_dir():
            raise ValueError("case files missing")
        for key, name in (
            ("events", "events.jsonl"),
            ("firstModelInput", "analyst/first-model-input.json"),
            ("retrieval", "analyst/retrieval-trace.jsonl"),
        ):
            file = root / name
            if file.is_file() and file.resolve().is_relative_to(root):
                if name.endswith(".jsonl"):
                    out[key] = [json.loads(line) for line in file.read_text().splitlines() if line.strip()]
                else:
                    out[key] = json.loads(file.read_text())
    return out


def write_example(client, dest, t, tier, key, source, payload, receipt_marker):
    name = "privframe-archive-" + key
    auth = export.headers(dest, t, tier)
    url = t.url.rstrip("/")
    example = {"importReceipt": receipt_marker, "source": source, "observedRecord": payload}
    if dest == "phoenix":
        res = client.post(
            url + "/v1/datasets/upload",
            headers=auth,
            params={"sync": "true"},
            json={"name": name, "action": "create", "inputs": [example]},
        )
        res.raise_for_status()
        return res.json()["data"]["dataset_id"]
    res = client.post(
        url + "/api/public/v2/datasets",
        headers=auth,
        json={"name": "PrivFrame archive", "description": "Selected stored measurements"},
    )
    res.raise_for_status()
    item = str(uuid.UUID(hex=key))
    client.post(
        url + "/api/public/dataset-items",
        headers=auth,
        json={
            "datasetName": "PrivFrame archive",
            "id": item,
            "input": example,
            "metadata": {"type": "observed historical result"},
        },
    ).raise_for_status()
    return item


def recover_example(client, dest, target, entry):
    """Recover a lost acknowledgment by reading the original request marker, never by another upload."""
    marker = entry["receipt"]
    if not marker:
        return None
    url = target.url.rstrip("/")
    auth = export.headers(dest, target, entry["tier"])
    if dest == "langfuse":
        item = str(uuid.UUID(hex=entry["id"]))
        response = client.get(f"{url}/api/public/dataset-items/{item}", headers=auth)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return item if response.json()["input"].get("importReceipt") == marker else None
    name = "privframe-archive-" + entry["id"]
    response = client.get(url + "/v1/datasets", headers=auth, params={"name": name})
    response.raise_for_status()
    for dataset in response.json()["data"]:
        if dataset["name"] == name:
            item = dataset["id"]
            current = client.get(f"{url}/v1/datasets/{quote(item, safe='')}/examples", headers=auth)
            current.raise_for_status()
            if any(e["input"].get("importReceipt") == marker for e in current.json()["data"]["examples"]):
                return item
    return None


def expire_one(client, hub):
    """Expire only copies claimed by this ledger and reconcile interrupted imports before deleting."""
    with hub.db() as db:
        entries = db.execute(
            "SELECT * FROM imports WHERE expires<? ORDER BY expires", (time.time(),)
        ).fetchall()
    for entry in entries:
        dest = entry["dest"]
        target = hub.settings.targets.get(dest)
        if not target or identity(dest, target, entry["tier"]) != entry["target"]:
            continue
        try:
            receipt = (
                entry["receipt"] if entry["state"] == "sent" else recover_example(client, dest, target, entry)
            )
            if not receipt:
                continue
            path = ("/v1/datasets/" if dest == "phoenix" else "/api/public/dataset-items/") + quote(
                receipt, safe=""
            )
            url = target.url.rstrip("/") + path
            auth = export.headers(dest, target, entry["tier"])
            if entry["state"] != "sent":
                with hub.db() as db:
                    db.execute("UPDATE imports SET state='sent',receipt=? WHERE id=?", (receipt, entry["id"]))
            if dest == "phoenix":
                examples = client.get(url + "/examples", headers=auth)
                if examples.status_code != 404:
                    examples.raise_for_status()
                    if len(examples.json()["data"]["examples"]) > 1:
                        # A team member has reused the dedicated import dataset. Preserve their additions.
                        continue
            res = client.delete(url, headers=auth)
            if not res.is_success and res.status_code != 404:
                continue
            check = client.get(url, headers=auth)
            if check.status_code == 404 and "not available" not in check.text.lower():
                with hub.db() as db:
                    db.execute("DELETE FROM imports WHERE id=?", (entry["id"],))
        except httpx.HTTPError:
            continue


def archived_measurement(data):
    """Keep absolute recorded times. Relative event offsets alone cannot anchor a model span."""
    from datetime import datetime

    row = data["measurement"]
    if not isinstance(row, dict):
        raise ValueError("a timestamped measurement row is required for trace mode")

    def nanos(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return round(value * 1e9)
        if isinstance(value, str):
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo:
                return round(stamp.timestamp() * 1e9)
        return None

    points = []
    when = nanos(row.get("at"))
    if when is not None:
        process = row.get("process") or {}
        meta = {k: process[k] for k in ("tokensIn", "tokensOut") if k in process}
        cost = row.get("costUsd", row.get("usd"))
        if isinstance(cost, (float, int)):
            meta["costUsd"] = cost
        points.append(
            dict(
                id="measurement",
                parent=None,
                kind="EVALUATOR",
                name="archive.measurement",
                start=when,
                end=when,
                meta=meta,
            )
        )
        points.append(
            dict(
                id="original",
                parent=None,
                kind="CHAIN",
                name="archive.original",
                start=when,
                end=when,
                meta={},
                output=row,
                detailOnly=True,
            )
        )
    searches = list(data.get("retrieval", []))
    if "steps" in row and "result" in row:
        searches.append(row)
    for i, search in enumerate(searches):
        at = nanos(search.get("at"))
        if at is not None:
            points.append(
                dict(
                    id=f"retrieval-{i}",
                    parent=None,
                    kind="RETRIEVER",
                    name="archive.rag.search",
                    start=at,
                    end=at,
                    meta={},
                    input=search.get("queries"),
                    output=search,
                )
            )
    if not points:
        raise ValueError("no original absolute timestamp; choose --format dataset")
    # Only a recorded score timestamp may anchor a score. Preserve untimed results in dataset mode.
    scores = (
        [
            {"evaluator": "archive", "metric": k, "value": v}
            for k, v in (row.get("lines") or {}).items()
            if isinstance(v, (int, float))
        ]
        if when is not None
        else []
    )
    if when is not None and "costUsd" in meta:
        scores.append({"evaluator": "archive", "metric": "recordedCostUsd", "value": meta["costUsd"]})
    return points, scores, when


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    select = parser.add_mutually_exclusive_group(required=True)
    select.add_argument("--row", type=int, help="one-based JSONL row")
    select.add_argument("--pointer", help="JSON Pointer to a single stored result")
    parser.add_argument(
        "--case-files",
        action="store_true",
        help="include locally retained events, first input and search ranks for this row",
    )
    parser.add_argument("--destination", choices=["phoenix", "langfuse"])
    parser.add_argument(
        "--send",
        action="store_true",
        help="explicitly send the selected detail to the configured destination",
    )
    parser.add_argument("--format", choices=["dataset", "trace"], default="dataset")
    args = parser.parse_args()
    val = selected(args.file, args.row, args.pointer)
    core = CoreSettings()
    data = record(core.data_dir / "cases", val, args.case_files)
    src = {
        "file": args.file.name,
        "row": args.row,
        "pointer": args.pointer,
        "sha256": hashlib.sha256(args.file.read_bytes()).hexdigest(),
    }
    print(
        json.dumps(
            {"source": src, "included": list(data), "nativeObject": args.format, "send": args.send},
            ensure_ascii=False,
        )
    )
    if args.format == "trace":
        archived_measurement(data)
    if not args.send:
        return
    if not args.destination or not os.getenv("PRIVFRAME_OBSERVABILITY_CONFIG"):
        parser.error("--send requires one destination and an explicit server configuration")
    hub = Hub(core, core.data_dir / "observability")
    try:
        dest = args.destination
        target = hub.settings.targets.get(dest)
        if not target or not target.detail_project or not hub.worker:
            parser.error("a detailed destination with working local receipt storage is required")
        # Key includes the actual selected evidence so identical imports are idempotent even if a sibling row changes.
        safe = hub.text.clean(data)
        if args.format == "trace":
            from .policy import Recording

            rows, scores, at = archived_measurement(safe)
            src_id = stable(src["file"], src["row"], src["pointer"], safe["measurement"])
            case_id = "archive-" + src_id
            policy = Recording(level="detail", destinations=[dest])
            tags = {"caseId": case_id, "sourceMode": "archive", "sourceSha256": src["sha256"]}
            hub.submit(
                src_id,
                case_id,
                policy,
                tags,
                min(r["start"] for r in rows),
                max(r["end"] for r in rows),
                rows,
                "RECORDED",
            )
            if scores:
                hub.scores(case_id, scores, export.timestamp(at))
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                with hub.db() as db:
                    pending = db.execute(
                        "SELECT count(*) FROM jobs j JOIN traces t ON j.trace=t.trace AND j.dest=t.dest WHERE t.case_id=?",
                        (case_id,),
                    ).fetchone()[0]
                if not pending:
                    break
                time.sleep(0.2)
            print(json.dumps(hub.links(case_id), ensure_ascii=False))
            return
        target_id = identity(dest, target, "detail")
        key = stable("observed-record-v1", target_id, args.file.name, args.row, args.pointer, safe)
        receipt_marker = uuid.uuid4().hex
        with hub.db() as db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO imports VALUES(?,?,?,?,?,?,?)",
                (
                    key,
                    dest,
                    target_id,
                    "detail",
                    time.time() + hub.settings.detail_days * 86400,
                    "sending",
                    receipt_marker,
                ),
            ).rowcount
        if not inserted:
            print("Existing import receipt or pending delivery:", key)
            return
        try:
            with httpx.Client(timeout=30, trust_env=False) as client:
                receipt = write_example(client, dest, target, "detail", key, src, safe, receipt_marker)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            with hub.db() as db:
                db.execute("DELETE FROM imports WHERE id=?", (key,))
            raise
        except Exception:
            with hub.db() as db:
                db.execute("UPDATE imports SET state='unknown' WHERE id=?", (key,))
            raise
        with hub.db() as db:
            db.execute("UPDATE imports SET state='sent',receipt=? WHERE id=?", (receipt, key))
        print(dest, receipt)
    finally:
        hub.close()


if __name__ == "__main__":
    main()
