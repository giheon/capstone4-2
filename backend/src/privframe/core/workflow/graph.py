"""Whole-case execution order. Domain implementations live in video, analyst and rag.

Node IDs, edges and checkpoint channels are intentionally unchanged.
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from privframe.core.analyst.audit import auditor, review_guide
from privframe.core.analyst.execution import await_intake, intake_step, legal_analyst
from privframe.core.contracts.state import STATE_VERSION as STATE_VERSION
from privframe.core.contracts.state import STEP_VERSION as STEP_VERSION
from privframe.core.contracts.state import CaseState
from privframe.core.infra.runtime import CaseContext
from privframe.core.video.nodes import (
    assemble,
    await_identity,
    check_candidates,
    describe_more_persons,
    describe_persons,
    describe_segments,
    detect_track,
    group_identities,
    ingest,
    ingest_probe,
    ocr,
    proxy_step,
    render_original,
    route_identity,
    verify_output,
)
from privframe.core.workflow.nodes import await_audit_confirm, await_review, plan_step, report_step


def build_perceive() -> Any:
    graph = StateGraph(CaseState, context_schema=CaseContext)
    graph.add_node("ingest_probe", ingest_probe)
    graph.add_node("make_proxy", proxy_step)
    graph.add_node("detect_track", detect_track)
    graph.add_node("group_identities", group_identities)
    graph.add_node("describe_persons", describe_persons)
    graph.add_node("describe_more_persons", describe_more_persons)
    graph.add_node("ocr", ocr)
    graph.add_node("describe_segments", describe_segments)
    graph.add_node("check_candidates", check_candidates)
    graph.add_node("assemble", assemble)
    graph.add_edge(START, "ingest_probe")
    graph.add_edge("ingest_probe", "make_proxy")
    graph.add_edge("make_proxy", "detect_track")
    graph.add_edge("detect_track", "group_identities")
    graph.add_edge("detect_track", "ocr")
    graph.add_edge("detect_track", "describe_segments")
    # Both siblings finish in the same LangGraph superstep. Exactly one schedules
    # the person node: the grouping branch for legacy cases, the completed scene
    # branch for V2, whose person inputs require both artifacts.
    graph.add_conditional_edges("group_identities", _after_groups, ["describe_persons", END])
    graph.add_conditional_edges("describe_segments", _after_scenes, ["describe_persons", END])
    graph.add_edge("ocr", "check_candidates")
    graph.add_edge("describe_persons", "describe_more_persons")
    graph.add_edge(["describe_more_persons", "check_candidates", "describe_segments"], "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def _after_groups(state: CaseState) -> str:
    return END if state["perception"]["persons"].get("await_scene") else "describe_persons"


def _after_scenes(state: CaseState) -> str:
    return "describe_persons" if state["perception"]["segments"].get("key") else END


def build_case_graph(checkpointer: Any = None) -> Any:
    graph = StateGraph(CaseState, context_schema=CaseContext)
    graph.add_node("ingest", ingest)
    graph.add_node("perceive", build_perceive())
    graph.add_node("await_identity", await_identity)
    graph.add_node("intake", intake_step)
    graph.add_node("await_intake", await_intake)
    graph.add_node("legal_analyst", legal_analyst)
    graph.add_node("plan", plan_step)
    graph.add_node("review_guide", review_guide)
    graph.add_node("await_review", await_review)
    graph.add_node("auditor", auditor)
    graph.add_node("await_audit_confirm", await_audit_confirm)
    graph.add_node("render_original", render_original)
    graph.add_node("verify_output", verify_output)
    graph.add_node("report", report_step)
    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "perceive")
    graph.add_conditional_edges("perceive", route_identity, ["await_identity", "intake"])
    graph.add_edge("intake", "await_intake")
    graph.add_edge("legal_analyst", "plan")
    graph.add_edge("plan", "review_guide")
    graph.add_edge("review_guide", "await_review")
    graph.add_edge("render_original", "verify_output")
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)
