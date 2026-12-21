"""Design 39 §3.1: are the new runs comparable with design 38's M2a and P1 runs? (free: code, profiles, records, local index)

C1 code on the run path vs the commit that holds design 38's measured code (f59834c); allowed: the P6 registration and
   the VLM V3 work (perception only, not run by a fork).
C2 the v6 profile with each arm's rules: the resolved parts differ from m2a only in analyst.rules, and m2a · P1 resolve
   to the config hashes design 38's runs recorded.
C3 the m2a and P1 texts hash as design 38 pinned them.
C4 the observation projection each base run gives the analyst, rebuilt with today's code, hashes as in design 38's
   first model inputs (the whole first message is checked again on the smoke runs).
C5 the index fingerprint, and the search replay of design 38's M2a and P1 runs: per call, the returned evidence id set
   compared with the log (design 38's method, retrieval_attribution.py) and, as information only, the order; each run
   is compared with design 38's own replay verdict, and only a run that was the same then and differs now stops us.
C6 the responder and judge texts hash as at design 38.
C7 the analyst model, effort, output, timeout and budgets of the profile.

Writes 39-records/setup/comparability.json and comparability.md, and code/ (HEAD, uncommitted patch, untracked list).
Usage (repository root): PRIVFRAME_TORCH_DEVICE=mps uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/p6_comparability.py [--no-replay]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import CASES, OUT, REPO, RUNS  # noqa: E402

M3 = HERE.parent
R38 = M3 / "38-records"
R39 = M3 / "39-records"
MEASURED_COMMIT = "f59834c"  # feat(harness): design 38's tools, committed right after its measurement
RUN_PATH = ["backend/src/privframe/core/analyst", "backend/src/privframe/core/rag", "backend/src/privframe/core/workflow", "backend/src/privframe/core/infra",
            "backend/src/privframe/core/contracts", "backend/src/privframe/core/video", "backend/src/privframe/service", "backend/src/privframe/harness", "configs/pipeline"]
ALLOWED = {  # file -> why it may differ from design 38's code
    "backend/src/privframe/core/analyst/prompts.py": "P6 등록 (상수 추가만)",
    "backend/src/privframe/core/analyst/agents/casework_m1.py": "P6 등록 (FAMILY · RULESETS 추가만)",
    "configs/pipeline/catalog.yaml": "P6 · VLM V3 후보 추가 (기존 후보 그대로)",
    "backend/src/privframe/core/contracts/video.py": "VLM V3 (인식 단계, 분기 실행은 지나가지 않음)",
    "backend/src/privframe/core/infra/prompt_tools.py": "VLM V3 프롬프트 도구 (revised 추가)",
    "backend/src/privframe/core/video/analysis/person/prompts.py": "VLM V3 프롬프트 (상수 추가)",
    "backend/src/privframe/core/video/analysis/scene/prompts.py": "VLM V3 프롬프트 (상수 추가)",
    "backend/src/privframe/core/video/observations/understanding.py": "VLM V3 답의 kind 없음 처리 (C4로 확인)",
    "backend/src/privframe/core/video/vlm/client.py": "VLM V3 선택 (v6은 v2 그대로)",
    "backend/src/privframe/core/video/vlm/linked.py": "VLM V3 답 스키마 추가",
}
ARMS38 = {"m3-m2a": "m2a", "m3-p1": "m2a-p1"}
ARMS39 = {"m3-p6a": "m2a-p6a", "m3-p6b": "m2a-p6b", "m3-p6c": "m2a-p6c"}
PROFILE = "service-yolo-plate-fusion-v6"


def sh(*args: str) -> str:
    return subprocess.run(args, cwd=REPO, check=True, capture_output=True, text=True).stdout


def sha(text: str | bytes, n: int = 64) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()[:n]


def lines_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def c1() -> dict[str, Any]:
    changed = [f for f in sh("git", "diff", "--name-only", MEASURED_COMMIT, "--", *RUN_PATH).split() if f]
    untracked = [f for f in sh("git", "ls-files", "--others", "--exclude-standard", "--", *RUN_PATH).split() if f]
    unexpected = [f for f in changed if f not in ALLOWED] + [f for f in untracked if not f.startswith("configs/pipeline/profiles/service-yolo-plate-fusion-v7")]
    # the added lines of the two analyst files must be additions only (no measured line removed or changed)
    removed = {}
    for f in ("backend/src/privframe/core/analyst/prompts.py", "backend/src/privframe/core/analyst/agents/casework_m1.py"):
        diff = sh("git", "diff", "-U0", MEASURED_COMMIT, "--", f)
        removed[f] = [line for line in diff.splitlines() if line.startswith("-") and not line.startswith("---")]
    code = R39 / "setup" / "code"
    code.mkdir(parents=True, exist_ok=True)
    (code / "HEAD.txt").write_text(sh("git", "rev-parse", "HEAD"), encoding="utf-8")
    (code / "uncommitted.patch").write_text(sh("git", "diff", "HEAD"), encoding="utf-8")
    (code / "untracked-files.txt").write_text(sh("git", "ls-files", "--others", "--exclude-standard"), encoding="utf-8")
    ok = not unexpected and removed["backend/src/privframe/core/analyst/prompts.py"] == [] and all(
        line.startswith("-FAMILY =") for line in removed["backend/src/privframe/core/analyst/agents/casework_m1.py"])
    return {"ok": ok, "against": MEASURED_COMMIT, "changed": {f: ALLOWED.get(f, "예상 밖") for f in changed}, "untracked": untracked, "unexpected": unexpected, "removedLines": removed}


def c2() -> dict[str, Any]:
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.settings import CoreSettings

    directory = CoreSettings().pipeline_dir
    catalog, spec = load_catalog(directory), load_profile(directory, PROFILE)
    base = resolve(catalog, spec, {"analyst.rules": "m2a"})
    out: dict[str, Any] = {"profileHash": resolve(catalog, spec).config_hash, "arms": {}}
    recorded = {label: sorted({r.get("configHash") for r in lines_of(RUNS / f"{label}.jsonl")}) for label in ARMS38}
    ok = True
    for label, rules in {**ARMS38, **ARMS39}.items():
        p = resolve(catalog, spec, {"analyst.rules": rules})
        differs = sorted(k for k in p.parts if p.parts[k].candidate.id != base.parts[k].candidate.id)
        row = {"rules": rules, "configHash": p.config_hash, "partsDifferingFromM2a": differs, "paramsSame": p.params == base.params}
        if label in recorded:
            row["recordedIn38"] = recorded[label]
            ok &= recorded[label] == [p.config_hash]
        ok &= row["paramsSame"] and differs in ([], ["analyst.rules"])
        out["arms"][label] = row
    out["ok"] = ok and out["profileHash"] == "108bce49"
    return out


def c3() -> dict[str, Any]:
    from privframe.core.analyst import prompts as P

    def digest(value: object) -> str:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
        return sha(text, 16)

    pinned = {"M2_SYSTEM_PROMPT": "c9e2216c5a010e24", "M2A_FIELDS": "ecf8f10fcb4f37ce", "M2A_P1_SYSTEM_PROMPT": "bc19fd75884835ee", "M2A_P1_FIELDS": "ecf8f10fcb4f37ce"}
    now = {k: digest(getattr(P, k)) for k in pinned}
    tools = sha(json.dumps(P.M1_TOOLS, ensure_ascii=False, sort_keys=True), 16)
    return {"ok": now == pinned, "pinned": pinned, "now": now, "m1Tools": tools}


def c4() -> dict[str, Any]:
    from privframe.core.analyst.linked_observations import project
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.video.api import asset_from_state, understanding_from_state
    from privframe.service.runner import RunManager

    bases = json.loads((R38 / "setup" / "bases.json").read_text(encoding="utf-8"))["bases"]
    first38: dict[str, set[str]] = {}
    for label in ARMS38:
        for r in lines_of(RUNS / f"{label}.jsonl"):
            first = json.loads((CASES / r["case"] / "analyst" / "first-model-input.json").read_text(encoding="utf-8"))
            first38.setdefault(r["item"].partition("/")[2], set()).add(first["observation_text_sha256"])
    manager = RunManager(CoreSettings(), recover=False)
    rows, ok = {}, True
    try:
        for item, row in bases.items():
            state = manager.state(manager.get(row["case"]))
            asset = asset_from_state(state)
            view = project(understanding_from_state(state), state["targets"], asset.meta.duration_s, asset=asset)
            now = sha(view.text)
            rows[item] = {"base": row["case"], "now": now[:16], "in38": sorted(s[:16] for s in first38.get(item, set())), "lines": len(view.lines)}
            ok &= first38.get(item) == {now}
    finally:
        manager.close()
    return {"ok": ok, "items": rows, "note": "관찰 투영(첫 메시지 앞부분) 해시. 첫 메시지 전체는 스모크에서 다시 대조한다"}


def c5(replay: bool) -> dict[str, Any]:
    import miss_causes as mc

    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.corpus import open_index

    corpus38 = (R38 / "setup" / "corpus.md").read_text(encoding="utf-8")
    index = open_index(CoreSettings())
    out: dict[str, Any] = {"fingerprint": index.fingerprint, "fingerprintIn38": index.fingerprint in corpus38}
    if not replay:
        out["ok"] = out["fingerprintIn38"]
        return out
    then = json.loads((OUT / "retrieval-attribution.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json").read_text(encoding="utf-8"))
    same_then: dict[str, bool] = {}
    for key in ("issues", "groups"):
        for g in then.get(key) or []:
            if g.get("case") and "replaySame" in g:
                same_then[g["case"]] = bool(g["replaySame"])
    runs, started = [], time.time()
    for label in ARMS38:
        for r in lines_of(RUNS / f"{label}.jsonl"):
            calls, logged = mc.calls_of(r["case"]), mc.logged_ids(r["case"])
            ordered = [re.findall(r"^\[([^\]\s]+#[^\]]+)\]", e.get("text") or "", re.M) for e in mc.events(r["case"]) if e["kind"] == "tool.result" and e.get("tool") == "search_law"]
            set_same = order_same = True
            for (qs, kinds), got, order in zip(calls, logged, ordered):
                hits = [mc.as_evidence(h)["id"] for h in index.search_many(qs, kinds=kinds)]
                set_same &= set(hits) == got
                order_same &= hits == order
            name = r["item"].partition("/")[2] + (f"@{r['variant']}" if r.get("variant") else "")
            runs.append({"label": label, "item": name, "turn": r["turn"], "case": r["case"], "calls": len(calls), "setSame": set_same, "orderSame": order_same, "setSameIn38": same_then.get(r["case"])})
    newly = [x for x in runs if x["setSameIn38"] is True and not x["setSame"]]
    out.update({"runs": runs, "setSame": sum(x["setSame"] for x in runs), "orderSame": sum(x["orderSame"] for x in runs), "n": len(runs),
                "sameIn38": sum(1 for x in runs if x["setSameIn38"]), "unknownIn38": [x["case"] for x in runs if x["setSameIn38"] is None],
                "newlyDifferent": newly, "seconds": round(time.time() - started, 1)})
    out["ok"] = out["fingerprintIn38"] and not newly
    return out


RECORDS_COMMIT = "36538a6"  # docs(experiments): design 38's records; diag_judge.py was first committed here (untracked at f59834c)


def c6() -> dict[str, Any]:
    from privframe.harness.prompts import DIAG_JUDGE_PROMPT

    files = ["backend/src/privframe/service/responder.py", "backend/src/privframe/harness/prompts.py", "backend/src/privframe/harness/issuejudge.py",
             "backend/src/privframe/harness/factjudge.py", "experiments/privframe-rag-v1/analyst-m3/scripts/diag_judge.py"]
    changed = [f for f in sh("git", "diff", "--name-only", RECORDS_COMMIT, "--", *files).split() if f]
    # the diag-v1 instructions as design 38's judgments recorded them (diag-judge.json promptSha of its runs)
    recorded = sorted({json.loads((CASES / r["case"] / "diag-judge.json").read_text(encoding="utf-8")).get("promptSha") for label in ARMS38 for r in lines_of(RUNS / f"{label}.jsonl")})
    now = sha(DIAG_JUDGE_PROMPT, 16)
    return {"ok": not changed and recorded == [now], "against": RECORDS_COMMIT, "files": {f: sha((REPO / f).read_bytes(), 16) for f in files}, "changedSince38": changed,
            "diagPromptSha": now, "diagPromptShaIn38": recorded}


def c7() -> dict[str, Any]:
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.settings import CoreSettings

    directory = CoreSettings().pipeline_dir
    p = resolve(load_catalog(directory), load_profile(directory, PROFILE), {"analyst.rules": "m2a-p6a"})
    analyst = p.parts["llm.analyst"].candidate
    keys = ["rag.top_k", "analyst.max_tool_calls", "analyst.max_searches", "analyst.max_chunks", "analyst.max_question_rounds", "analyst.max_questions", "analyst.max_retries", "case.cost_cap_usd"]
    want = {"rag.top_k": 8, "analyst.max_tool_calls": 25, "analyst.max_searches": 12, "analyst.max_chunks": 60, "analyst.max_question_rounds": 3, "analyst.max_questions": 6, "analyst.max_retries": 2, "case.cost_cap_usd": 1.0}
    params = {k: p.params.get(k) for k in keys}
    routes38 = sorted({str(e.get("model")) for label in ARMS38 for r in lines_of(RUNS / f"{label}.jsonl") for e in lines_of(CASES / r["case"] / "events.jsonl") if e["kind"] == "llm"})
    info = {"id": analyst.id, "adapter": analyst.adapter, "ref": analyst.ref, "settings": getattr(analyst, "settings", None) or getattr(analyst, "options", None)}
    return {"ok": analyst.id == "claude-sonnet-5-5-api" and analyst.adapter == "anthropic" and params == want, "analyst": info, "params": params,
            "vlmInspect": p.parts["vlm.inspect"].candidate.id, "responder": "claude-haiku-5-5-api (service/responder.py, Anthropic API)", "modelsCalledIn38": routes38}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-replay", action="store_true")
    args = parser.parse_args()
    result = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "C1": c1(), "C2": c2(), "C3": c3(), "C4": c4(), "C6": c6(), "C7": c7()}
    result["C5"] = c5(not args.no_replay)
    result["ok"] = all(result[k]["ok"] for k in ("C1", "C2", "C3", "C4", "C5", "C6", "C7"))
    (R39 / "setup").mkdir(parents=True, exist_ok=True)
    (R39 / "setup" / "comparability.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    for k in ("C1", "C2", "C3", "C4", "C5", "C6", "C7"):
        print(k, "통과" if result[k]["ok"] else "불일치")
    print("전체", "통과" if result["ok"] else "불일치 — 본 측정을 시작하지 않는다")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
