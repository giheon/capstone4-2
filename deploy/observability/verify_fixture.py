"""Run three synthetic clips through the normal graph and existing evaluator; emit only to local dashboards."""
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "tests"))
from conftest import manager_for, workspace
from privframe.service import evaluation
from privframe.service.experiments import run_metrics
from privframe.core.infra import stages


def main():
    config = Path(os.environ["PRIVFRAME_OBSERVABILITY_CONFIG"])
    cfg = json.loads(config.read_text())
    if set(cfg["targets"]) != {"langfuse","phoenix"} or any(urlparse(t["url"]).hostname not in ("localhost","127.0.0.1") for t in cfg["targets"].values()):
        raise SystemExit("Use the loopback synthetic verification config")
    root = ROOT / "data" / "observability" / "verification" / time.strftime("%Y%m%d-%H%M%S")
    root.mkdir(parents=True)
    settings, clip = workspace.__wrapped__(root)
    manager = manager_for(settings)
    results = {}
    try:
        for level in ("off","basic","detail"):
            c = manager.create(clip, "synthetic.mp4", profile_id="baseline-v2", kind="exp", start=False, reuse=False,
                               autopilot=True, autopilot_answers={"purpose.publication_scope":"public"},
                               notes={"observability":{"level":level,"destinations":["phoenix","langfuse"]},"labRun":level,"variantId":"baseline"})
            manager.begin(c)
            status = manager.wait(c)
            c.thread.join(60)
            assert status=="COMPLETED", (status,c.detail.get("error"))
            sections = stages.span("perception","perception")
            metrics = run_metrics(manager,c,sections,{})
            context = evaluation.RunContext(sections=("perception",),results=metrics,state=manager.state(c),
                          item={"expected":{"people":1,"plates":0,"scenes":2}},directory=c.dir)
            scores, errors = evaluation.evaluate(context)
            assert not errors
            manager.observer.scores(c.id,scores,c.detail["createdAt"])
            llm = [e for e in c.events if e["kind"]=="llm"]
            results[level] = dict(case=c.id,status=status,profile=c.meta["configHash"], calls=len(llm),
                                 tokensIn=sum(e["tokensIn"] for e in llm),tokensOut=sum(e["tokensOut"] for e in llm),
                                 costUsd=sum(e["costUsd"] for e in llm),scores=[(s["metric"],s["value"]) for s in scores],
                                 decisions=[(a.get("id"),a.get("targets"),a.get("scope")) for a in c.detail.get("requirements",[])])
        for _ in range(90):
            with manager.observer.db() as db:
                if not db.execute("SELECT count(*) FROM jobs").fetchone()[0]:
                    break
            time.sleep(1)
        for result in results.values():
            result["links"] = manager.observer.links(result["case"])
        file = root / "comparison.json"
        file.write_text(json.dumps(results,indent=2,ensure_ascii=False))
        print(file,flush=True)
        for level,r in results.items():
            print(level,r["status"],r["calls"],r["scores"],[(x["destination"],x["level"],x["status"]) for x in r["links"]],flush=True)
        for k in ("profile","calls","tokensIn","tokensOut","costUsd","scores","decisions"):
            assert results["off"][k]==results["basic"][k]==results["detail"][k], k
        assert all(l["status"]=="sent" for r in results.values() for l in r["links"])
    finally:
        manager.close()


if __name__=="__main__":
    main()
