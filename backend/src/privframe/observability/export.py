"""OTLP/HTTP for Phoenix and Langfuse; LangSmith uses its native run and feedback APIs."""

import json
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.trace.v1.trace_pb2 import Span, Status

from .trace import stable


def timestamp(ns):
    return datetime.fromtimestamp(ns / 1e9, UTC).isoformat()


def project(target, tier):
    return target.basic_project if tier == "basic" else target.detail_project


def link(dest, target, tier, trace):
    base = (target.ui or target.url).rstrip("/")
    if dest == "phoenix":
        return f"{base}/redirects/traces/{trace}"
    if dest == "langfuse":
        return f"{base}/project/{quote(project(target, tier), safe='')}/traces/{trace}"
    project_ui = target.basic_project_ui if tier == "basic" else target.detail_project_ui
    return f"{project_ui.rstrip('/')}/r/{uuid.UUID(hex=trace)}" if project_ui else None


def span_id(trace, key):
    return stable(trace, key)[:16]


def kv(key, val):
    if isinstance(val, bool):
        attr = AnyValue(bool_value=val)
    elif isinstance(val, list) and all(isinstance(x, str) for x in val):
        attr = AnyValue()
        attr.array_value.values.extend(AnyValue(string_value=x) for x in val)
    elif isinstance(val, int):
        attr = AnyValue(int_value=val)
    elif isinstance(val, float):
        attr = AnyValue(double_value=val)
    else:
        attr = AnyValue(string_value=val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))
    return KeyValue(key=key, value=attr)


def otlp(doc, dest, proj):
    req = ExportTraceServiceRequest()
    resource = req.resource_spans.add()
    resource.resource.attributes.extend(
        [kv("service.name", "privframe"), kv("openinference.project.name", proj)]
    )
    scope = resource.scope_spans.add()
    scope.scope.name = "privframe.observability"
    trace = doc["trace"]
    for row in doc["rows"]:
        kind = row["kind"]
        meta = row["meta"]
        tags = (
            doc["tags"]
            if row["id"] == "root"
            else {k: v for k, v in doc["tags"].items() if k not in ("components", "configuredModels")}
        )
        attrs = {
            "openinference.span.kind": kind if kind != "MODEL_TEXT" else "CHAIN",
            "langfuse.observation.type": {"LLM": "generation", "MODEL_TEXT": "span"}.get(kind, kind.lower()),
            "session.id": doc["case"],
            "langfuse.session.id": doc["case"],
            "metadata": {**tags, **meta, "tier": doc["tier"], "canonical": doc.get("canonical")},
        }
        attrs["langfuse.observation.metadata"] = attrs["metadata"]
        for key in (
            "profileId",
            "configHash",
            "variantId",
            "labRun",
            "experiment",
            "datasetItem",
            "harnessVersion",
            "promptSourceVersion",
        ):
            if key in doc["tags"]:
                attrs["privframe." + key] = doc["tags"][key]
        if row["id"] == "root":
            attrs["langfuse.trace.tags"] = [
                str(doc["tags"][key])
                for key in ("profileId", "configHash", "variantId")
                if key in doc["tags"]
            ]
        for key in ("input", "output"):
            if key in row:
                attrs[key + ".value"] = json.dumps(row[key], ensure_ascii=False)
                attrs[key + ".mime_type"] = "application/json"
        if kind == "LLM":
            if "model" in meta:
                attrs["llm.model_name"] = meta["model"]
            if "tokensIn" in meta:
                i, o = meta["tokensIn"], meta.get("tokensOut", 0)
                attrs.update(
                    {
                        "llm.token_count.prompt": i,
                        "llm.token_count.completion": o,
                        "llm.token_count.total": i + o,
                        "langfuse.observation.usage_details": json.dumps(
                            {"input": i, "output": o, "total": i + o}
                        ),
                    }
                )
            if "costUsd" in meta:
                attrs.update(
                    {
                        "llm.cost.total": meta["costUsd"],
                        "langfuse.observation.cost_details": json.dumps({"total": meta["costUsd"]}),
                    }
                )
        if kind in ("RETRIEVER", "RERANKER") and isinstance(row.get("output"), dict):
            for n, chunk in enumerate(row["output"].get("result", [])):
                attrs[f"retrieval.documents.{n}.document.id"] = chunk
        if kind == "RERANKER":
            attrs["langfuse.observation.type"] = "retriever"
        tags = doc["tags"]
        if (
            doc["tier"] == "basic"
            and doc["rows"][0]["meta"].get("status") == "COMPLETED"
            and all(tags.get(k) for k in ("experiment", "variantId", "datasetItem", "labRun"))
        ):
            dataset, _, _ = tags["datasetItem"].partition("/")
            attrs.update(
                {
                    "langfuse.experiment.id": stable(tags["experiment"], tags["variantId"], dataset),
                    "langfuse.experiment.name": tags["experiment"] + " / " + tags["variantId"],
                    "langfuse.experiment.dataset.id": dataset,
                    "langfuse.experiment.item.id": tags["datasetItem"] + "/" + tags["labRun"],
                    "langfuse.experiment.item.root_observation_id": span_id(trace, "root"),
                }
            )
        if row["id"] == "root":
            attrs["langfuse.trace.name"] = row["name"]
        span = scope.spans.add(
            trace_id=bytes.fromhex(trace),
            span_id=bytes.fromhex(span_id(trace, row["id"])),
            name=row["name"],
            kind=Span.SPAN_KIND_INTERNAL,
            start_time_unix_nano=row["start"],
            end_time_unix_nano=row["end"],
            status=Status(code=Status.STATUS_CODE_ERROR if row.get("error") else Status.STATUS_CODE_OK),
        )
        if row["parent"]:
            span.parent_span_id = bytes.fromhex(span_id(trace, row["parent"]))
        span.attributes.extend(kv(k, v) for k, v in attrs.items())
    return req.SerializeToString()


def headers(dest, target, tier):
    key = target.detail_key if tier == "detail" and target.detail_key else target.key
    token = key.get_secret_value() if key else ""
    if dest == "langsmith":
        return {"x-api-key": token}
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    if dest == "langfuse":
        auth.update({"langfuse-project-id": project(target, tier), "x-langfuse-ingestion-version": "4"})
    return auth


def has_root(client, dest, target, tier, trace):
    """Probe the native root by its exact ID; a missing or unreadable receipt never authorizes replay."""
    url = target.url.rstrip("/")
    auth = headers(dest, target, tier)
    if dest == "langsmith":
        res = client.get(url + "/runs/" + str(uuid.UUID(hex=trace)), headers=auth)
        if res.status_code == 404:
            return False
        res.raise_for_status()
        return res.json().get("id") == str(uuid.UUID(hex=trace))
    root_id = span_id(trace, "root")
    if dest == "phoenix":
        res = client.get(
            url + "/v1/projects/" + quote(project(target, tier), safe="") + "/spans",
            headers=auth,
            params={"trace_id": trace, "span_id": root_id, "limit": 1},
        )
        res.raise_for_status()
        return any(
            x["context"]["span_id"] == root_id and x["context"]["trace_id"] == trace
            for x in res.json()["data"]
        )
    res = client.get(
        url + "/api/public/v2/observations",
        headers=auth,
        params={"traceId": trace, "name": "PrivFrame", "limit": 100},
    )
    res.raise_for_status()
    return any(x["id"] == root_id and x["traceId"] == trace for x in res.json()["data"])


def deliver(client, dest, target, doc, action):
    url = target.url.rstrip("/")
    tier, trace = doc["tier"], doc["trace"]
    auth = headers(dest, target, tier)
    if action == "delete" and dest == "langsmith":
        reply = client.get(
            url + "/sessions", headers=auth, params={"name": project(target, tier), "limit": 2}
        )
        reply.raise_for_status()
        match = [p for p in reply.json() if p["name"] == project(target, tier)]
        if len(match) != 1:
            raise ValueError("cannot identify the LangSmith project")
        client.post(
            url + "/runs/delete/traces",
            headers=auth,
            json={"session_id": match[0]["id"], "trace_ids": [str(uuid.UUID(hex=trace))]},
        ).raise_for_status()
        return
    if action == "delete":
        path = {"langfuse": "/api/public/traces/", "phoenix": "/v1/traces/", "langsmith": "/runs/"}[dest]
        res = client.delete(
            url + path + (str(uuid.UUID(hex=trace)) if dest == "langsmith" else trace), headers=auth
        )
        if res.status_code != 404 or "not available" in res.text.lower():
            res.raise_for_status()
        return
    if action == "score":
        score = doc["score"]
        if dest == "phoenix":
            data = {
                "trace_id": trace,
                "name": score["name"],
                "annotator_kind": "CODE",
                "result": {"score": score["value"]},
                "identifier": "privframe",
            }
            res = client.post(url + "/v1/trace_annotations", headers=auth, json={"data": [data]})
        elif dest == "langfuse":
            res = client.post(
                url + "/api/public/scores",
                headers=auth,
                json={
                    "id": score["id"],
                    "traceId": trace,
                    "name": score["name"],
                    "value": score["value"],
                    "dataType": "NUMERIC",
                    "timestamp": score["at"],
                },
            )
        else:
            data = {
                "id": score["id"],
                "run_id": str(uuid.UUID(hex=trace)),
                "key": score["name"],
                "score": score["value"],
            }
            res = client.post(url + "/feedback", headers=auth, json=data)
            if res.status_code == 409:
                res = client.patch(
                    url + "/feedback/" + score["id"], headers=auth, json={"score": score["value"]}
                )
        res.raise_for_status()
        return
    if dest == "langsmith":
        rows = doc["rows"]
        ids = {
            r["id"]: str(uuid.UUID(hex=trace if r["id"] == "root" else stable(trace, r["id"]))) for r in rows
        }

        def order(row):
            moment = datetime.fromtimestamp(row["start"] / 1e9, UTC).strftime("%Y%m%dT%H%M%S%fZ")
            return moment + ids[row["id"]]

        orders = {r["id"]: order(r) for r in rows}
        parents = {r["id"]: r["parent"] for r in rows}
        runs = []
        for r in rows:
            p = r["parent"]
            lineage = [orders[r["id"]]]
            while p:
                lineage.append(orders[p])
                p = parents[p]
            runs.append(
                dict(
                    id=ids[r["id"]],
                    trace_id=ids["root"],
                    parent_run_id=ids.get(r["parent"]),
                    dotted_order=".".join(reversed(lineage)),
                    session_name=project(target, tier),
                    name=r["name"],
                    run_type={"LLM": "llm", "TOOL": "tool", "RETRIEVER": "retriever"}.get(r["kind"], "chain"),
                    inputs={"value": r["input"]} if "input" in r else {},
                    outputs={"value": r["output"]} if "output" in r else {},
                    error="error" if r.get("error") else None,
                    start_time=timestamp(r["start"]),
                    end_time=timestamp(r["end"]),
                    extra={"metadata": {**doc["tags"], **r["meta"]}},
                )
            )
        client.post(url + "/runs/batch", headers=auth, json={"post": runs}).raise_for_status()
        return
    receiver = target.detail_receiver if tier == "detail" else target.basic_receiver
    endpoint = receiver or (url + ("/v1/traces" if dest == "phoenix" else "/api/public/otel/v1/traces"))
    res = client.post(
        endpoint,
        headers={**({} if receiver else auth), "Content-Type": "application/x-protobuf"},
        content=otlp(doc, dest, project(target, tier)),
    )
    res.raise_for_status()
    if res.content:
        if "json" in res.headers.get("content-type", ""):
            body = res.json()
            if body.get("partialSuccess", {}).get("rejectedSpans") not in (None, 0, "0"):
                raise ValueError("OTLP partial receipt")
            if dest == "langfuse" and body.get("name") == "otel-ingestion-job":
                return
            if not body or "partialSuccess" in body:
                return
            raise ValueError("unexpected OTLP receipt")
        ack = ExportTraceServiceResponse.FromString(res.content)
        if ack.partial_success.rejected_spans:
            raise ValueError("OTLP partial receipt")
