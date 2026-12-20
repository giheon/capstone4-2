"""OTLP/HTTP for Phoenix and Langfuse; LangSmith uses its native run and feedback APIs."""
import json
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest, ExportTraceServiceResponse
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
    return f"{base}/runs/{uuid.UUID(hex=trace)}" if target.ui else None


def span_id(trace, key):
    return stable(trace, key)[:16]


def kv(key, val):
    if isinstance(val, bool):
        attr = AnyValue(bool_value=val)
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
    resource.resource.attributes.extend([kv("service.name", "privframe"), kv("openinference.project.name", proj)])
    scope = resource.scope_spans.add()
    scope.scope.name = "privframe.observability"
    trace = doc["trace"]
    for row in doc["rows"]:
        kind = row["kind"]
        meta = row["meta"]
        attrs = {"openinference.span.kind": kind if kind != "MODEL_TEXT" else "CHAIN",
                 "langfuse.observation.type": {"LLM": "generation", "MODEL_TEXT": "span"}.get(kind, kind.lower()),
                 "session.id": doc["case"], "langfuse.session.id": doc["case"],
                 "metadata": {**doc["tags"], **meta, "tier": doc["tier"], "canonical": doc.get("canonical")}}
        for key in ("input", "output"):
            if key in row:
                attrs[key+".value"] = json.dumps(row[key], ensure_ascii=False)
                attrs[key+".mime_type"] = "application/json"
        if kind == "LLM":
            if "model" in meta:
                attrs["llm.model_name"] = meta["model"]
            if "tokensIn" in meta:
                i, o = meta["tokensIn"], meta.get("tokensOut", 0)
                attrs.update({"llm.token_count.prompt": i, "llm.token_count.completion": o, "llm.token_count.total": i+o,
                              "langfuse.observation.usage_details": json.dumps({"input": i, "output": o, "total": i+o})})
            if "costUsd" in meta:
                attrs.update({"llm.cost.total": meta["costUsd"], "langfuse.observation.cost_details": json.dumps({"total": meta["costUsd"]})})
        if kind in ("RETRIEVER", "RERANKER") and isinstance(row.get("output"), dict):
            for n, chunk in enumerate(row["output"].get("result", [])):
                attrs[f"retrieval.documents.{n}.document.id"] = chunk
        if kind == "RERANKER":
            attrs["langfuse.observation.type"] = "retriever"
        if row["id"] == "root":
            attrs["langfuse.trace.name"] = row["name"]
        span = scope.spans.add(trace_id=bytes.fromhex(trace), span_id=bytes.fromhex(span_id(trace, row["id"])),
                               name=row["name"], kind=Span.SPAN_KIND_INTERNAL,
                               start_time_unix_nano=row["start"], end_time_unix_nano=row["end"],
                               status=Status(code=Status.STATUS_CODE_ERROR if row.get("error") else Status.STATUS_CODE_OK))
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


def deliver(client, dest, target, doc, action):
    url = target.url.rstrip("/")
    tier, trace = doc["tier"], doc["trace"]
    auth = headers(dest, target, tier)
    if action == "delete":
        path = {"langfuse": "/api/public/traces/", "phoenix": "/v1/traces/", "langsmith": "/runs/"}[dest]
        res = client.delete(url+path+(str(uuid.UUID(hex=trace)) if dest=="langsmith" else trace), headers=auth)
        if res.status_code != 404:
            res.raise_for_status()
        return
    if action == "score":
        score = doc["score"]
        if dest == "phoenix":
            data = {"trace_id":trace, "name": score["name"], "annotator_kind":"CODE",
                    "result":{"score":score["value"]}, "identifier":"privframe"}
            res = client.post(url+"/v1/trace_annotations", headers=auth, json={"data":[data]})
        elif dest == "langfuse":
            res = client.post(url+"/api/public/scores", headers=auth, json={"id":score["id"], "traceId":trace, "name":score["name"],
                              "value":score["value"], "dataType":"NUMERIC", "timestamp":score["at"]})
        else:
            data = {"id":score["id"], "run_id":str(uuid.UUID(hex=trace)), "key":score["name"], "score":score["value"]}
            res = client.post(url+"/feedback", headers=auth, json=data)
            if res.status_code == 409:
                res = client.patch(url+"/feedback/"+score["id"], headers=auth, json={"score":score["value"]})
        res.raise_for_status()
        return
    if dest == "langsmith":
        rows = doc["rows"]
        ids = {r["id"]:str(uuid.UUID(hex=trace if r["id"]=="root" else stable(trace, r["id"]))) for r in rows}
        def order(row):
            moment = datetime.fromtimestamp(row["start"]/1e9, UTC).strftime("%Y%m%dT%H%M%S%fZ")
            return moment+ids[row["id"]]
        orders = {r["id"]: order(r) for r in rows}
        parents = {r["id"]:r["parent"] for r in rows}
        runs = []
        for r in rows:
            p = r["parent"]
            lineage = [orders[r["id"]]]
            while p:
                lineage.append(orders[p])
                p = parents[p]
            runs.append(dict(id=ids[r["id"]], trace_id=ids["root"], parent_run_id=ids.get(r["parent"]),
                             dotted_order=".".join(reversed(lineage)), session_name=project(target,tier), name=r["name"],
                             run_type={"LLM":"llm","TOOL":"tool","RETRIEVER":"retriever"}.get(r["kind"],"chain"),
                             inputs={"value":r["input"]} if "input" in r else {}, outputs={"value":r["output"]} if "output" in r else {},
                             error="error" if r.get("error") else None, start_time=timestamp(r["start"]), end_time=timestamp(r["end"]),
                             extra={"metadata":{**doc["tags"], **r["meta"]}}))
        client.post(url+"/runs/batch", headers=auth, json={"post":runs}).raise_for_status()
        return
    receiver = target.detail_receiver if tier=="detail" else target.basic_receiver
    endpoint = receiver or (url+("/v1/traces" if dest=="phoenix" else "/api/public/otel/v1/traces"))
    res = client.post(endpoint, headers={**({} if receiver else auth), "Content-Type":"application/x-protobuf"},
                      content=otlp(doc,dest,project(target,tier)))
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
