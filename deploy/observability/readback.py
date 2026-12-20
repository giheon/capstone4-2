"""Read native APIs and compare the persisted evidence from a completed synthetic verification."""

import argparse
import json
from pathlib import Path

import httpx

from privframe.observability.export import headers
from privframe.observability.policy import Settings


def pages(client, url, auth, params, cursor_key):
    rows = []
    cursor = None
    while True:
        resp = client.get(url, headers=auth, params={**params, **({"cursor": cursor} if cursor else {})})
        resp.raise_for_status()
        body = resp.json()
        rows.extend(body["data"])
        cursor = (body.get("meta", {}) if cursor_key == "cursor" else body).get(cursor_key)
        if not cursor:
            return rows


def decode(val):
    if isinstance(val, str):
        try:
            return json.loads(val)
        except ValueError:
            return val
    return val


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    parser.add_argument("--config", type=Path, default=Path("data/observability/deployment/observer.json"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    conf = Settings.model_validate_json(args.config.read_bytes())
    comparison = json.loads(args.comparison.read_bytes())
    report = {}
    with httpx.Client(timeout=20, trust_env=False) as client:
        for level, local in comparison.items():
            expected = {"off": 0, "basic": 2, "detail": 4}[level]
            assert len(local["links"]) == expected
            for observation in local["links"]:
                dest, tier, trace = (observation[k] for k in ("destination", "level", "trace"))
                target = conf.targets[dest]
                auth = headers(dest, target, tier)
                proj = target.detail_project if tier == "detail" else target.basic_project
                if dest == "phoenix":
                    base = target.url + "/v1/projects/" + proj
                    spans = pages(
                        client, base + "/spans", auth, {"trace_id": trace, "limit": 100}, "next_cursor"
                    )
                    assert all(x["context"]["trace_id"] == trace for x in spans)
                    scores = pages(
                        client, base + "/trace_annotations", auth, {"trace_ids": trace}, "next_cursor"
                    )
                    scores = {s["name"]: s["result"]["score"] for s in scores}
                    attrs = [s["attributes"] for s in spans]
                    usage = (
                        sum(a.get("llm.token_count.prompt", 0) for a in attrs),
                        sum(a.get("llm.token_count.completion", 0) for a in attrs),
                    )
                    usd = sum(a.get("llm.cost.total", 0) for a in attrs)
                    io = [
                        (s["name"], s["attributes"].get("input.value"), s["attributes"].get("output.value"))
                        for s in spans
                    ]
                else:
                    base = target.url + "/api/public"
                    spans = pages(
                        client,
                        base + "/v2/observations",
                        auth,
                        {"traceId": trace, "fields": "core,basic,usage,io,metadata", "limit": 100},
                        "cursor",
                    )
                    assert all(x["traceId"] == trace for x in spans)
                    scores = pages(client, base + "/v3/scores", auth, {"traceId": trace}, "cursor")
                    scores = {s["name"]: s["value"] for s in scores}
                    usage = (
                        sum(s.get("inputUsage") or 0 for s in spans),
                        sum(s.get("outputUsage") or 0 for s in spans),
                    )
                    usd = sum(s.get("totalCost") or 0 for s in spans)
                    io = [(s["name"], s.get("input"), s.get("output")) for s in spans]
                assert spans
                expected_scores = (
                    {"expected/" + name + "/perception": val for name, val in local["scores"]}
                    if tier == "basic"
                    else {}
                )
                assert scores == expected_scores, (dest, tier, scores)
                assert usage == ((local["tokensIn"], local["tokensOut"]) if tier == "basic" else (0, 0)), (
                    dest,
                    tier,
                    usage,
                )
                assert abs(usd - (local["costUsd"] if tier == "basic" else 0)) < 1e-8, (dest, tier, usd)
                bodies = [(n, i, o) for n, i, o in io if i is not None or o is not None]
                rank_matches = None
                checked_stages = []
                cited_count = None
                if tier == "basic":
                    assert not bodies, (dest, tier, [b[0] for b in bodies][:3])
                else:
                    file = (
                        args.comparison.parent
                        / "data"
                        / "cases"
                        / local["case"]
                        / "analyst"
                        / "retrieval-trace.jsonl"
                    )
                    original = [json.loads(line) for line in file.read_text().splitlines()]
                    rankings = [decode(o) for n, _, o in io if n == "rag.search"]
                    assert original and sorted(original, key=lambda x: x["at"]) == sorted(
                        rankings, key=lambda x: x["at"]
                    ), dest
                    rank_matches = len(rankings)
                    for stage in ("dense","bm25","fused","reranked"):
                        expected_ranks=[step[stage] for rec in original for step in rec["steps"] if step.get(stage) is not None]
                        observed=[decode(o) for name,_,o in io if name=="rag."+stage]
                        assert sorted(json.dumps(v["ranking"]) for v in observed)==sorted(json.dumps(v) for v in expected_ranks),(dest,stage)
                        for rank in observed:
                            assert rank["result"]==[v if isinstance(v,str) else v[0] for v in rank["ranking"]]
                        if observed:
                            checked_stages.append(stage)
                    case=json.loads((file.parents[1]/"case.json").read_bytes())
                    cited=[a.get("citations",[]) for a in case["detail"]["analyses"]]
                    assert any(decode(o)==cited for n,_,o in io if n=="analyst.citations"),dest
                    cited_count=sum(len(row) for row in cited)

                report[f"{level}/{dest}/{tier}"] = {
                    "trace": trace,
                    "url": observation["url"],
                    "observations": len(spans),
                    "inputTokens": usage[0],
                    "outputTokens": usage[1],
                    "costUsd": round(usd, 8),
                    "scores": scores,
                    "observationsWithBody": len(bodies),
                    "identicalRetrievalRecords": rank_matches,
                    "verifiedRankingStages": checked_stages,
                    "matchedCitations": cited_count,
                }
    result = json.dumps(
        {"source": args.comparison.as_posix(), "nativeReadback": report}, ensure_ascii=False, indent=2
    )
    if args.output:
        args.output.write_text(result + "\n")
    else:
        print(result)


if __name__ == "__main__":
    main()
