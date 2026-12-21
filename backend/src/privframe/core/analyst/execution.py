"""Owned implementations of the existing case nodes; node names and state updates stay unchanged."""
from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
from typing import Any, Literal

from langchain_core.messages import HumanMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from privframe.core.analyst import knowledge, observations, prompts
from privframe.core.analyst.intake import skipped_note
from privframe.core.analyst.linked_observations import layout, project, uses_linked_observations
from privframe.core.analyst.agents import casework, casework_m1
from privframe.core.analyst.agents.analyst import AGENT, AnalystDeps, apply_answers, build_analyst
from privframe.core.contracts import (
    Analysis,
    Keep,
    Requirement,
    VideoUnderstanding,
    clip_ranges,
    merge_ranges,
)
from privframe.core.contracts.state import CaseState
from privframe.core.rag.api import OFF as retrieval_off
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.infra.steps import _read, _write
from privframe.core.video import api as coverage
from privframe.core.video import api as views
from privframe.core.video.api import Vision, load_times
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.api import understanding_from_state as _understanding

Ctx = Runtime[CaseContext]


def intake_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """Whom to ask who they are and whether they agreed to this use, and the questions. Its own node, apart from
    the one that waits for the answers: a node runs again from its start when the graph resumes, and the choice of
    whom to ask (a model call when many people are present) must not be made twice."""
    ctx = runtime.context
    if ctx.services.part("analyst.intake").candidate.id == "off":
        return {"intake": None}
    from privframe.core.analyst import intake

    found = intake.prepare(_understanding(state), _asset(state), ctx.services, start=len(state.get("questions") or []), case_context=ctx)
    detail = found["detail"]
    patch(intake=detail)
    others = " · ".join(f"{o['target']}({o['reason'][:24]})" for o in detail["others"]) or "없음"
    note("intake", "intake", f"물을 사람 {len(detail['asked'])}명({', '.join(detail['asked']) or '없음'}) · 묻지 않는 사람: {others} · 고른 방법 {detail['how']}")
    return {"intake": found}


def await_intake(state: CaseState, runtime: Ctx) -> Command[Literal["legal_analyst"]]:
    """Ask the two cards at once and file every answer as a fact (one row, one question, one fact)."""
    from privframe.core.contracts import Question

    found = state.get("intake") or {}
    asked = found.get("questions") or []
    if not asked:
        return Command(goto="legal_analyst")
    people = len(found["detail"]["asked"])
    answers = interrupt({"payload": "questions", "summary": f"사람 확인 {people}명 (누구인지 · 이번 이용에 대한 동의)", "questions": asked, "removed": []})
    answered, facts = apply_answers([Question.model_validate(q) for q in asked], dict(answers or {}))
    mine = {q.id for q in answered}
    questions = [*(q for q in state.get("questions") or [] if q["id"] not in mine), *(q.wire() for q in answered)]
    keys = {f.key for f in facts}
    facts_now = [*(f for f in state.get("facts") or [] if f["key"] not in keys), *(f.wire() for f in facts)]
    patch(questions=questions, facts=facts_now)
    note("facts", "await_intake", " · ".join(f"{f.key}={f.value}" for f in facts) or "새 사실 없음 (모두 나중에)")
    return Command(update={"questions": questions, "facts": facts_now}, goto="legal_analyst")


def _brief(state: CaseState, understanding: VideoUnderstanding, facts: list[dict[str, Any]], seed: knowledge.Seed, services: Any) -> str:
    asset = _asset(state)
    limits = {name: int(services.param(f"analyst.{name}", default)) for name, default in (("max_tool_calls", 25), ("max_searches", 12), ("max_question_rounds", 2), ("max_questions", 6))}
    parts = [
        observations.observation_text(understanding, state["targets"], asset.meta.duration_s, asset=asset),
        # what the video shows is in the observation above; this is only what the user was asked and answered
        prompts.BASELINE_BRIEF_FACTS.format(facts="\n".join(prompts.BASELINE_BRIEF_FACT.format(key=f["key"], value=f["value"], label=f["valueLabel"], question=f["questionId"]) for f in facts) or prompts.BASELINE_BRIEF_NO_FACTS),
        prompts.BASELINE_BRIEF_VOCABULARY.format(vocabulary=knowledge.fact_vocabulary()),
        prompts.BASELINE_BRIEF_BUDGET.format(
            tools=limits["max_tool_calls"], rounds=limits["max_question_rounds"], questions=limits["max_questions"],
            searches=(prompts.BASELINE_BRIEF_SEARCHES if services.part("rag.results").candidate.id == "excerpt-v0" else prompts.BASELINE_BRIEF_QUERIES).format(limit=limits["max_searches"]),
        ),
    ]
    parts.append(prompts.BASELINE_BRIEF_SEED.format(seed=seed.as_prompt()) if seed.evidence else prompts.BASELINE_BRIEF_NO_SEED)
    reeval = state.get("reeval")
    if reeval:
        previous = "\n".join(f"- {a['id']} [{a['applicability']}] {a['question']} (의존 사실: {', '.join(a['dependsOn']) or '없음'})" for a in state.get("analyses") or [])
        requirements = "\n".join(f"- {r['id']} {r['statement']} (대상 {', '.join(r['targets'])})" for r in state.get("requirements") or [])
        parts.append(prompts.BASELINE_BRIEF_REEVAL.format(reason=reeval["reason"], previous=previous or "- 없음", requirements=requirements or "- 없음"))
    return "\n\n".join(parts) + skipped_note(understanding, state)


def _casework_brief(state: CaseState, understanding: VideoUnderstanding, facts: list[dict[str, Any]], services: Any, searching: bool) -> str:
    """The first message of the casework structure (design 25 §25.4.2): the observation with what was measured
    apart from what was estimated, what the user has answered, and the budgets. Nothing about the law."""
    asset = _asset(state)
    limit = lambda name, default: int(services.param(f"analyst.{name}", default))  # noqa: E731
    parts = [
        observations.observation_text_v1(understanding, state["targets"], asset.meta.duration_s, asset=asset),
        prompts.SINGLE_BRIEF_FACTS.format(facts="\n".join(prompts.SINGLE_BRIEF_FACT.format(question=f["questionId"], key=f["key"], value=f["value"], label=f["valueLabel"]) for f in facts) or prompts.SINGLE_BRIEF_NO_FACTS) + _intake_note(state, services.part("analyst.rules").candidate.id),
        prompts.SINGLE_BRIEF_BUDGET.format(
            search=prompts.SINGLE_BRIEF_SEARCH_BUDGET.format(queries=limit("max_searches", 12), chunks=limit("max_chunks", 60)) if searching else "",
            rounds=limit("max_question_rounds", 3), free=casework.FREE_QUESTIONS, tools=limit("max_tool_calls", 25),
        ),
    ]
    reeval = state.get("reeval")
    if reeval:
        previous = "\n".join(f"- {a['id']} [{a['applicability']}] {a['question']} (기대는 질문: {', '.join(a.get('dependsOnQuestions') or a.get('dependsOn') or []) or '없음'})" for a in state.get("analyses") or [])
        requirements = "\n".join([*(f"- {r['id']} {r['statement']} (대상 {', '.join(r['targets'])} · {r['scope']})" for r in state.get("requirements") or []),
                                  *(f"- 유지 {k['target']}: {k['reason']} (기대는 분석 {', '.join(k['analyses']) or '없음'})" for k in state.get("keeps") or [])])  # fmt: skip
        parts.append(prompts.SINGLE_BRIEF_REEVAL.format(reason=reeval["reason"], previous=previous or "- 없음", requirements=requirements or "- 없음"))
    return "\n\n".join(parts) + skipped_note(understanding, state)


def _intake_note(state: CaseState, rules: str = "r2") -> str:
    """After the facts, when the people check asked some: that consent is a fact and its effect the analyst's to judge,
    and who was not asked. Nothing is added when there was no people check, so measured first messages stay as they were.
    Rules r5p quote the card's consent question, which the analyst does not otherwise see (design 32)."""
    from privframe.core.analyst.intake import is_intake

    if not any(is_intake(q) and q.get("status") == "answered" for q in state.get("questions") or []):
        return ""
    others = ((state.get("intake") or {}).get("detail") or {}).get("others") or []
    unasked = prompts.SINGLE_BRIEF_INTAKE_UNASKED.format(people=", ".join(o["target"] for o in others)) if others else ""
    note = prompts.SINGLE_BRIEF_INTAKE_NOTE_R5P if rules == "r5p" else prompts.SINGLE_BRIEF_INTAKE_NOTE
    return "\n" + note.format(unasked=unasked)


def _record_first_request(ctx: CaseContext, state: CaseState, understanding: VideoUnderstanding) -> Callable[[Any], None] | None:
    """Capture the actual post-middleware request, including any provider cache blocks, just before dispatch.
    Conversion of the tools uses LangChain's portable tool schema, not a reconstruction of the HTTP body."""
    if not uses_linked_observations(understanding):
        return None

    def record(request: Any) -> None:
        first = request.messages[0]
        text = str(first.text)
        asset = _asset(state)
        view = project(understanding, state["targets"], asset.meta.duration_s, asset=asset)
        if not text.startswith(view.text):
            raise ValueError("V2 분석관의 첫 메시지가 영상 관찰 투영과 일치하지 않습니다.")
        dest = ctx.workdir / "analyst" / "first-model-input.json"
        if state.get("reeval"):
            dest = dest.parent / "reevaluations" / (sha256(text.encode()).hexdigest() + ".json")
        if dest.is_file() and _read(dest).get("case_id") == ctx.case_id:
            return  # keep this invocation's first dispatch even when its graph is resumed
        part = ctx.services.part("llm.analyst").candidate
        _write(dest, {
            "case_id": ctx.case_id, "node": "legal_analyst/model", "capture_point": "model_dispatch",
            "model": part.id, "model_ref": part.ref, "adapter": part.adapter,
            "structure": ctx.services.part("analyst.structure").candidate.id, "rules": ctx.services.part("analyst.rules").candidate.id,
            "human_content": first.content, "human_text": text, "system_content": request.system_message.content if request.system_message else None,
            "tools": [convert_to_openai_tool(tool) for tool in request.tools],
            "observation_version": understanding.provenance["vlm.prompts"],
            "observation_layout": layout(understanding),
            "observation_lines": len(view.lines), "observation_text_sha256": sha256(view.text.encode()).hexdigest(),
            "coverage_format": "understanding.json RFC6901 path -> one-based human_text line + zero-based Unicode column of JSON literal + RFC6901 pointer within that literal",
            "coverage": view.coverage, "audit_only": view.audit_only,
        })

    return record


def legal_analyst(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    services, asset = ctx.services, _asset(state)
    understanding = _understanding(state)
    facts = state.get("facts") or []
    if casework_m1.is_mission(services.part("analyst.rules").candidate.id):  # rules m1 · m2a · m2b have their own path and run as nothing else (design 35 §5.1, 37)
        casework_m1.check_supported(services)
        return _legal_casework_m1(state, ctx, understanding, facts)
    if services.part("analyst.structure").candidate.id in casework.STRUCTURES:
        return _legal_casework(state, ctx, understanding, facts)
    searching = services.part("rag.retrieval").candidate.id != retrieval_off  # "none" = the run without RAG: no search, no seed
    seeded = searching and services.part("rag.seed").candidate.id != "disabled"
    seed = knowledge.load_seed(services.store) if seeded else knowledge.Seed([], {}, [])
    reeval = state.get("reeval")
    deps = AnalystDeps(
        services=services,
        understanding=understanding,
        asset=asset,
        vision=Vision(services, asset),
        targets=state["targets"],
        times=load_times(asset),
        allow_questions=not reeval,
        search=searching,
        record_first_request=_record_first_request(ctx, state, understanding),
    )
    evidence = {**(state.get("evidence") or {}), **{e["id"]: e for e in seed.evidence}}
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = build_analyst(deps).invoke(
        {"messages": [HumanMessage(_brief(state, understanding, facts, seed, services) + ("" if searching else prompts.BASELINE_NO_RETRIEVAL_NOTE))], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []},
        {"recursion_limit": limit},
    )
    evidence = result.get("evidence") or evidence
    analyses, requirements, unresolved = _to_contract(result.get("result") or {}, evidence, state["targets"], understanding, views.timeline(asset, understanding))
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements)
    applies = sum(1 for a in analyses if a["applicability"] == "applies")
    uncertain = sum(1 for a in analyses if a["applicability"] == "uncertain")
    note("analyses", AGENT, f"분석 {len(analyses)}건 · 적용 {applies} · 불확실 {uncertain}")
    note("requirements", AGENT, " · ".join(r["id"] for r in requirements) or "요건 없음")
    activity(f"보호 요건 {len(requirements)}건을 정리했습니다." if not reeval else f"바뀐 사실을 반영해 다시 평가했습니다. 보호 요건 {len(requirements)}건.", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": None, "unresolved": unresolved, "reeval": None}


def _legal_casework_m1(state: CaseState, ctx: CaseContext, understanding: VideoUnderstanding, facts: list[dict[str, Any]]) -> dict[str, Any]:
    """The legal analysis under rules m1 (design 35): the user's mission-style prompt, with code that sends the agent
    facts only and checks the form of what it asks and submits (core/analyst/agents/casework_m1.py). A run whose analysis
    does not finish fails here: nothing is masked in its place. Every accepted submission is kept as it was
    submitted beside the case (analyst/m1-submissions.json); a re-evaluation is shown the last one whole."""
    services, asset = ctx.services, _asset(state)
    reeval = state.get("reeval")
    rules = casework_m1.rules_of(services)
    deps = AnalystDeps(services=services, understanding=understanding, asset=asset, vision=Vision(services, asset), targets=state["targets"], times=load_times(asset), allow_questions=not reeval, search=rules.searching, record_first_request=_record_first_request(ctx, state, understanding))
    evidence = dict(state.get("evidence") or {})
    kept = ctx.workdir / "analyst" / "m1-submissions.json"
    earlier = _read(kept) if kept.exists() else []
    asking = deps.allow_questions and services.part("agent.questions").candidate.id != "disabled"
    first = casework_m1.brief(state, understanding, services, asset.meta.duration_s, asking=asking, previous=state.get("last_submission") or (earlier[-1] if earlier else None), asset=asset)
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = casework_m1.build_analyst(deps).invoke({"messages": [HumanMessage(first)], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []}, {"recursion_limit": limit})
    submission = result.get("result") or {}
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    if submission.get("failed") or not submission.get("analyses"):
        patch(facts=facts, questions=questions)  # what was asked and answered stays on the screen of the failed run
        activity("법적 분석이 완료되지 않았습니다. 다시 분석해야 합니다.", "warn")
        raise casework_m1.AnalysisFailed(submission.get("failed") or "접수된 제출이 없습니다.")
    evidence = result.get("evidence") or evidence
    kept.parent.mkdir(parents=True, exist_ok=True)
    _write(kept, [*earlier, submission])
    analyses, requirements, keeps, unresolved = casework_m1.to_contract(submission, evidence, understanding, views.timeline(asset, understanding), questions, limits_used=rules.limits, searched=rules.searching)
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements, keeps=keeps)
    if rules.limits:
        uncertain = sum(1 for a in analyses if a.get("applicability") == "uncertain")
        note("analyses", AGENT, f"분석 {len(analyses)}건 · 해소하지 못한 불확실성이 연결된 것 {uncertain}")
    else:  # rules m2b: no limits, nothing is classified as uncertain (design 37)
        note("analyses", AGENT, f"분석 {len(analyses)}건")
    note("requirements", AGENT, " · ".join(f"{r['id']}({r['necessity']})" for r in requirements) or "모자이크 없음")
    note("keeps", AGENT, " · ".join(k["target"] for k in keeps) or "유지 없음")
    activity(f"대상별 처리 판단을 정리했습니다(모자이크 {len(requirements)}건 · 유지 {len(keeps)}건)." if not reeval else f"바뀐 답변을 반영해 다시 평가했습니다(모자이크 {len(requirements)}건 · 유지 {len(keeps)}건).", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": keeps, "unresolved": unresolved, "reeval": None, "last_submission": submission}


def _legal_casework(state: CaseState, ctx: CaseContext, understanding: VideoUnderstanding, facts: list[dict[str, Any]]) -> dict[str, Any]:
    """The legal analysis in the casework structure: nothing is given in advance (no seed, no patterns, no fact
    keys), and the agent's submission is checked against the conditions in core/analyst/agents/casework.py."""
    services, asset = ctx.services, _asset(state)
    searching = services.part("rag.retrieval").candidate.id != retrieval_off
    reeval = state.get("reeval")
    deps = AnalystDeps(services=services, understanding=understanding, asset=asset, vision=Vision(services, asset), targets=state["targets"], times=load_times(asset), allow_questions=not reeval, search=searching, record_first_request=_record_first_request(ctx, state, understanding))
    evidence = dict(state.get("evidence") or {})
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = casework.build_analyst(deps).invoke(
        {"messages": [HumanMessage(_casework_brief(state, understanding, facts, services, searching))], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []},
        {"recursion_limit": limit},
    )
    evidence = result.get("evidence") or evidence
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    two_layers = casework.rules_of(deps) in casework.TWO_LAYERS
    analyses, requirements, unresolved, keeps = _to_contract_casework(result.get("result") or {}, evidence, state["targets"], understanding, views.timeline(asset, understanding), questions, two_layers=two_layers)
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements, **({"keeps": keeps} if two_layers else {}))
    applies = sum(1 for a in analyses if a["applicability"] == "applies")
    uncertain = sum(1 for a in analyses if a["applicability"] == "uncertain")
    note("analyses", AGENT, f"분석 {len(analyses)}건 · 적용 {applies} · 불확실 {uncertain}")
    note("requirements", AGENT, " · ".join(r["id"] for r in requirements) or "요건 없음")
    if two_layers:
        note("keeps", AGENT, " · ".join(k["target"] for k in keeps) or "유지 없음")
    activity(f"보호 요건 {len(requirements)}건을 정리했습니다." if not reeval else f"바뀐 답을 반영해 다시 평가했습니다. 보호 요건 {len(requirements)}건.", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": keeps if two_layers else None, "unresolved": unresolved, "reeval": None}


def _to_contract_casework(result: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], understanding: VideoUnderstanding, timeline: Any,
                          questions: list[dict[str, Any]], *, two_layers: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """The casework submission in the web contract's shape. Every citation says how it is used (a contrary or
    distinguished authority is not a basis) and carries the comparison of a judgment with this case; a
    requirement keeps the cues behind its range. Under rules r3 the targets left as they are come as keeps (with
    the analyses they rest on). A run without a usable submission is covered conservatively."""
    unresolved = list(result.get("unresolved") or [])
    analyses_in, requirements_in = result.get("analyses") or [], result.get("requirements") or []
    if result.get("forced") or not analyses_in:
        personal = [t for t in targets if t["personal"] and t["ranges"]]
        analyses_in = [{"id": "A-0", "question_of_law": "법적 분석을 끝내지 못했을 때의 보수적 처리", "applicability": "uncertain", "reasoning_ko": "분석이 예산 안에 완료되지 않아 근거를 확정하지 못했습니다.", "authorities": [], "affected_targets": [t["id"] for t in personal], "depends_on_questions": [], "conservative_assumption": "개인을 알아볼 수 있는 모든 대상을 식별할 수 없게 처리"}]
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        requirements_in = [{"id": f"REQ-{i}", "statement_ko": f"분석이 완료되지 않아 {t['label']}을(를) 보수적으로 식별할 수 없게 처리 (불확실)", "targets": [t["id"]], "scope": scope_of[t["kind"]] if t["kind"] != "person" or coverage.visible_ranges(understanding, t["id"], "face") else "body", "time_ranges": None, "derived_from_analysis_ids": ["A-0"], "cues": [], "evidence_ids": []} for i, t in enumerate(personal, start=1)]
        unresolved.append({"item": "법적 분석 미완료", "assumption": "개인을 알아볼 수 있는 모든 대상을 처리"})
    key_of = {q["id"]: q["factKey"] for q in questions}

    def cite(authority: dict[str, Any]) -> dict[str, Any] | None:
        item = evidence.get(authority["evidence_id"])
        if item is None:
            return None
        citation = knowledge.citation_of(item)
        comparison = authority.get("comparison")
        if comparison:
            comparison = {"issue": comparison.get("issue_ko", ""), "holding": comparison.get("holding_ko", ""), "facts": comparison.get("material_facts_ko", ""), "same": comparison.get("same_ko", ""), "different": comparison.get("different_ko", ""), "quote": comparison.get("quote", "")}
        return citation.model_copy(update={"use": authority.get("use") or "supports", "note": authority.get("note_ko") or None, "comparison": comparison or None}).wire()

    analyses = []
    for item in analyses_in:
        reasoning = item["reasoning_ko"] + (f" (보수적 가정: {item['conservative_assumption']})" if item.get("conservative_assumption") else "")
        citations = [c for c in (cite(a) for a in item.get("authorities") or []) if c]
        asked = [q for q in item.get("depends_on_questions") or [] if q in key_of]
        wire = Analysis(id=item["id"], question=item["question_of_law"], applicability=item["applicability"], reasoning=reasoning, depends_on=[key_of[q] for q in asked], targets=item.get("affected_targets", []), depends_on_questions=asked).wire()
        analyses.append({**wire, "citations": citations})
    by_id = {a["id"]: a for a in analyses_in}
    requirements = []
    for item in requirements_in:
        visible = merge_ranges([r for target in item["targets"] for r in coverage.visible_ranges(understanding, target, item["scope"])])
        stated = [(float(a), float(b)) for a, b in item.get("time_ranges") or []]
        ranges = clip_ranges(timeline.snap(stated, visible), visible) if stated else visible
        cited = item.get("evidence_ids") or [a["evidence_id"] for source in item["derived_from_analysis_ids"] for a in (by_id.get(source) or {}).get("authorities", []) if a.get("use") == "supports"]
        citations = [c.model_copy(update={"use": "supports"}).wire() for c in knowledge.citations_for(cited, evidence)]
        wire = Requirement(id=item["id"], statement=item["statement_ko"], targets=item["targets"], ranges=ranges, derived_from=item["derived_from_analysis_ids"], scope=item["scope"], cues=[str(c) for c in item.get("cues") or []]).wire()
        requirements.append({**wire, "citations": citations})
    known = {a["id"] for a in analyses}
    keeps = [Keep(target=k["target"], analyses=[a for a in k.get("analysis_ids") or [] if a in known], reason=k.get("reason_ko") or "").wire() for k in (result.get("keeps") or [] if two_layers else [])]
    return analyses, requirements, unresolved, keeps


def _to_contract(result: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], understanding: VideoUnderstanding, timeline: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The agent's submission in the web contract's shape. A run that ended without a usable submission gets
    conservative requirements for everything personal, marked uncertain."""
    unresolved = list(result.get("unresolved") or [])
    analyses_in, requirements_in = result.get("analyses") or [], result.get("requirements") or []
    if result.get("forced") or not analyses_in:
        personal = [t for t in targets if t["personal"] and t["ranges"]]
        analyses_in = [{"id": "A-0", "question_of_law": "법적 분석을 끝내지 못했을 때의 보수적 처리", "applicability": "uncertain", "reasoning_ko": "분석이 예산 안에 완료되지 않아 근거를 확정하지 못했습니다.", "evidence_ids": [], "affected_targets": [t["id"] for t in personal], "depends_on_facts": [], "conservative_assumption": "개인을 알아볼 수 있는 모든 대상을 식별할 수 없게 처리"}]
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        requirements_in = [{"id": f"REQ-{i}", "statement_ko": f"분석이 완료되지 않아 {t['label']}을(를) 보수적으로 식별할 수 없게 처리 (불확실)", "targets": [t["id"]], "scope": scope_of[t["kind"]], "time_ranges": None, "derived_from_analysis_ids": ["A-0"], "evidence_ids": []} for i, t in enumerate(personal, start=1)]
        unresolved.append({"item": "법적 분석 미완료", "assumption": "개인을 알아볼 수 있는 모든 대상을 처리"})
    analyses = []
    for item in analyses_in:
        reasoning = item["reasoning_ko"] + (f" (보수적 가정: {item['conservative_assumption']})" if item.get("conservative_assumption") else "")
        analyses.append(Analysis(id=item["id"], question=item["question_of_law"], applicability=item["applicability"], reasoning=reasoning, citations=knowledge.citations_for(item.get("evidence_ids", []), evidence), depends_on=item.get("depends_on_facts", []), targets=item.get("affected_targets", [])).wire())
    requirements = []
    for item in requirements_in:
        visible = merge_ranges([r for target in item["targets"] for r in coverage.visible_ranges(understanding, target, item["scope"])])
        stated = [(float(a), float(b)) for a, b in item.get("time_ranges") or []]
        # a stated range is the model's reading of the timeline ("0.0–9.9"): fit it to the frames it means
        ranges = clip_ranges(timeline.snap(stated, visible), visible) if stated else visible
        cited = item.get("evidence_ids") or [e for a in analyses_in if a["id"] in item["derived_from_analysis_ids"] for e in a.get("evidence_ids", [])]
        requirements.append(Requirement(id=item["id"], statement=item["statement_ko"], targets=item["targets"], ranges=ranges, derived_from=item["derived_from_analysis_ids"], citations=knowledge.citations_for(cited, evidence), scope=item["scope"]).wire())
    return analyses, requirements, unresolved
