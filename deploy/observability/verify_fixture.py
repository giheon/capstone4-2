"""Run three synthetic clips through the normal graph and existing evaluator; emit only to local dashboards."""

import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

from privframe.core.analyst.fixture import FixtureAnalyst
from privframe.core.infra.fixture import Fixture
from privframe.service import evaluation
from privframe.service.experiments import run_metrics
from privframe.core.infra import stages


ROOT = Path(__file__).resolve().parents[2]


class MeteredAnalyst(FixtureAnalyst):
    """Non-zero synthetic meter values let a second billing projection be detected."""

    def _generate(self, *args, **kwargs):
        result = super()._generate(*args, **kwargs)
        for generation in result.generations:
            generation.message.usage_metadata = {
                "input_tokens": 120,
                "output_tokens": 18,
                "total_tokens": 138,
            }
            generation.message.response_metadata["cost"] = 0.0017
        return result


class MeteredFixture(Fixture):
    def chat(self, slot):
        if slot == "llm.analyst":
            return MeteredAnalyst()
        return super().chat(slot)


def main():
    sys.path.insert(0, str(ROOT / "backend" / "tests"))
    from conftest import manager_for, workspace

    config = Path(os.environ["PRIVFRAME_OBSERVABILITY_CONFIG"])
    cfg = json.loads(config.read_text())
    if set(cfg["targets"]) != {"langfuse", "phoenix"} or any(
        urlparse(t["url"]).hostname not in ("localhost", "127.0.0.1") for t in cfg["targets"].values()
    ):
        raise SystemExit("Use the loopback synthetic verification config")
    root = ROOT / "data" / "observability" / "verification" / time.strftime("%Y%m%d-%H%M%S")
    root.mkdir(parents=True)
    settings, clip = workspace.__wrapped__(root)
    from privframe.core.infra.pipeline import parts_hash
    from privframe.core.rag.retrieval import RERANKERS

    class SyntheticReranker:
        def __init__(self, *_):
            pass

        def score(self, query, texts):
            return [float(i) for i in range(len(texts))]

    RERANKERS["verification-reranker"] = SyntheticReranker
    manager = manager_for(settings, MeteredFixture())
    resolve_fixture = manager._resolver

    def measured_profile(profile_id):
        base = resolve_fixture(profile_id)
        parts = dict(base.parts)
        original = parts["rag.reranker"]
        parts["rag.reranker"] = replace(
            original,
            candidate=replace(original.candidate, adapter="verification-reranker", id="synthetic-reranker"),
        )
        return replace(base, parts=parts, config_hash=parts_hash(parts, base.params))

    manager._resolver = measured_profile
    results = {}
    try:
        for level in ("off", "basic", "detail"):
            c = manager.create(
                clip,
                "synthetic.mp4",
                profile_id="baseline-v2",
                kind="exp",
                start=False,
                reuse=False,
                autopilot=True,
                autopilot_answers={"purpose.publication_scope": "public"},
                experiment="synthetic-" + root.name,
                notes={
                    "fullRecords": True,
                    "datasetItem": "synthetic/clip",
                    "observability": {"level": level, "destinations": ["phoenix", "langfuse"]},
                    "labRun": level,
                    "variantId": "baseline",
                },
            )
            manager.begin(c)
            status = manager.wait(c)
            c.thread.join(60)
            assert status == "COMPLETED", (status, c.detail.get("error"))
            sections = stages.span("perception", "perception")
            metrics = run_metrics(manager, c, sections, {})
            context = evaluation.RunContext(
                sections=("perception",),
                results=metrics,
                state=manager.state(c),
                item={"expected": {"people": 1, "plates": 0, "scenes": 2}},
                directory=c.dir,
            )
            scores, errors = evaluation.evaluate(context)
            assert not errors
            manager.observer.scores(c.id, scores, c.detail["createdAt"])
            llm = [e for e in c.events if e["kind"] == "llm"]
            results[level] = dict(
                case=c.id,
                status=status,
                profile=c.meta["configHash"],
                calls=len(llm),
                tokensIn=sum(e["tokensIn"] for e in llm),
                tokensOut=sum(e["tokensOut"] for e in llm),
                costUsd=sum(e["costUsd"] for e in llm),
                scores=[(s["metric"], s["value"]) for s in scores],
                decisions=[
                    (a.get("id"), a.get("targets"), a.get("scope")) for a in c.detail.get("requirements", [])
                ],
            )
        for _ in range(90):
            with manager.observer.db() as db:
                if not db.execute("SELECT count(*) FROM jobs").fetchone()[0]:
                    break
            time.sleep(1)
        for result in results.values():
            result["links"] = manager.observer.links(result["case"])
        file = root / "comparison.json"
        file.write_text(json.dumps(results, indent=2, ensure_ascii=False))
        print(file, flush=True)
        for level, r in results.items():
            print(
                level,
                r["status"],
                r["calls"],
                r["scores"],
                [(x["destination"], x["level"], x["status"]) for x in r["links"]],
                flush=True,
            )
        for k in ("profile", "calls", "tokensIn", "tokensOut", "costUsd", "scores", "decisions"):
            assert results["off"][k] == results["basic"][k] == results["detail"][k], k
        assert all(link["status"] == "sent" for r in results.values() for link in r["links"])
    finally:
        manager.close()


if __name__ == "__main__":
    main()
