"""Deterministic analyst stand-in; exercises the real agent loop without a model call."""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from privframe.core.analyst.linked_observations import INDEPENDENT_HEADING, LEGACY_HEADING

EVIDENCE_ID = re.compile(r"\[([^\[\]\s]+#[^\[\]]+)\]")
TARGET_ID = re.compile(r"^(?:- )?((?:person|text|plate)-\d+|meta-[a-z]+) (?:\(|· 얼굴: )", re.M)


class FixtureAnalyst(BaseChatModel):
    """Plays the Legal Analyst: search once, ask one question when there is a person, then finalize.
    `bad_first_submission` makes the first finalize cite an unknown evidence id so the validator loop runs."""

    ask: bool = True
    bad_first_submission: bool = False
    ask_with_other_tools: bool = False  # ask_user in the same turn as another tool call
    tool_names: list[str] = []  # the tools it was given: the delegated structure's lead has `research`, its research agent `report`
    two_layers: bool = False  # rules r3: finalize takes keeps and search_law an issue
    targetless: bool = False  # rules r6: an analysis names no target
    search_issue: bool = False  # the search tool takes an issue (rules r3 to r7, not r5n)
    casework_schema: bool = False  # V2 uses the same observation heading across analyst structures
    mission: bool = False  # rules m1 (design 35): finalize takes decisions and limits, ask_user answers per target
    limits: bool = True  # rules m2b (design 37): finalize takes no limits

    @property
    def _llm_type(self) -> str:
        return "privframe-fixture-analyst"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FixtureAnalyst":
        names = [str(getattr(t, "name", None) or (t.get("name") if isinstance(t, dict) else "")) for t in tools]
        finalize = next((t for name, t in zip(names, tools) if name == "finalize"), None)
        two_layers = finalize is not None and "keeps" in (getattr(finalize, "args", None) or {})
        targetless = two_layers and "affected_targets" not in json.dumps(finalize.tool_call_schema.model_json_schema(), ensure_ascii=False)
        search = next((t for name, t in zip(names, tools) if name == "search_law"), None)
        search_issue = search is not None and "issue" in (getattr(search, "args", None) or {})
        mission = finalize is not None and "decisions" in (getattr(finalize, "args", None) or {})
        limits = finalize is not None and "limits" in (getattr(finalize, "args", None) or {})
        casework_schema = finalize is not None and "depends_on_questions" in json.dumps(finalize.tool_call_schema.model_json_schema())
        return self.model_copy(update={"casework_schema": casework_schema, "tool_names": names, "two_layers": two_layers, "targetless": targetless, "search_issue": search_issue, "mission": mission, "limits": limits})

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        brief = next((str(m.content) for m in messages if isinstance(m, HumanMessage)), "")
        results = [m for m in messages if isinstance(m, ToolMessage)]
        names = [m.name for m in results]
        targets = list(dict.fromkeys(TARGET_ID.findall(brief)))
        persons = [t for t in targets if t.startswith("person-")]
        number = len(results) + 1
        casework = brief.startswith("[관찰]")  # the casework structure's first message (analyst.structure = single)
        if brief.startswith((LEGACY_HEADING, INDEPENDENT_HEADING)):
            casework = self.casework_schema
        if self.mission:
            return self._reply(self._mission_call(brief, results, names, targets, persons, number))
        if "report" in self.tool_names:  # the research agent: search once, then the note
            if "search_law" not in names:
                call = {"name": "search_law", "args": {"queries": ["동의 없는 제3자 얼굴 영상 공개 요건"]}, "id": f"fx-r{number}"}
            else:
                found = [e for e in dict.fromkeys(EVIDENCE_ID.findall("\n".join(str(m.content) for m in results))) if not e.startswith(("prec", "detc", "ppc", "expc"))][:2]
                findings = [{"evidence_id": e, "role": "rule", "relevance_ko": "고정 응답", "quote": "고정 응답 인용"} for e in found]
                call = {"name": "report", "args": {"summary_ko": "고정 응답 노트", "findings": findings, "gaps_ko": ""}, "id": f"fx-r{number}"}
            message = AIMessage(content="", tool_calls=[call], usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
            return ChatResult(generations=[ChatGeneration(message=message)])
        first = "research" if "research" in self.tool_names else "search_law"
        if first not in names:
            args = {"issue": "동의 없는 제3자 얼굴 영상 공개 요건", "find": "공개에 필요한 동의와 예외", "facts": "공개 범위 미정"} if first == "research" else {"queries": ["동의 없는 제3자 얼굴 영상 공개 요건"]}
            if first == "search_law" and self.search_issue:
                args = {"issue": "동의가 확인되지 않은 사람의 얼굴을 공개할 수 있는가", **args}
            call = {"name": first, "args": args, "id": f"fx-{number}"}
        elif self.ask and persons and "ask_user" not in names and "재평가" not in brief:
            question = self._question(persons[0])
            if casework:  # each answer says what it leads to, as requirement elements
                question["impact"] = [{"option": "public", "requirements": [{"target": persons[0], "scope": "face"}], "effect_ko": "동의가 확인되지 않은 사람의 얼굴을 처리합니다."}, {"option": "private", "requirements": [], "effect_ko": "처리하지 않습니다."}]
            call = {"name": "ask_user", "args": {"questions": [question]}, "id": f"fx-{number}"}
        else:
            submission = self._submission(brief, results, targets, names.count("finalize"))
            call = {"name": "finalize", "args": self._casework(submission, "ask_user" in names, self.two_layers, self.targetless) if casework else submission, "id": f"fx-{number}"}
        calls = [call]
        if call["name"] == "ask_user" and self.ask_with_other_tools:
            calls.insert(0, {"name": "inspect_visual" if casework else "checklist", "args": {"question": "사람이 보이는가"} if casework else {}, "id": f"fx-{number}-other"})
        return self._reply(*calls)

    @staticmethod
    def _reply(*calls: dict[str, Any]) -> ChatResult:
        message = AIMessage(content="", tool_calls=list(calls), usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
        return ChatResult(generations=[ChatGeneration(message=message)])

    # ---------- rules m1 (design 35): search once, ask two questions (one about the case, one per person), then submit ----------

    def _mission_call(self, brief: str, results: list[ToolMessage], names: list[str | None], targets: list[str], persons: list[str], number: int) -> dict[str, Any]:
        if "search_law" not in names:
            return {"name": "search_law", "args": {"queries": ["동의 없는 제3자 얼굴 영상 공개 요건"]}, "id": f"fx-{number}"}
        if self.ask and persons and "ask_user" not in names and "[재평가]" not in brief:
            return {"name": "ask_user", "args": {"questions": self._mission_questions(persons)}, "id": f"fx-{number}"}
        return {"name": "finalize", "args": self._mission(brief, results, targets, names.count("finalize")), "id": f"fx-{number}"}

    @staticmethod
    def _mission_questions(persons: list[str]) -> list[dict[str, Any]]:
        return [
            {
                "fact_key": "purpose.publication_scope",
                "fact_label_ko": "공개 범위",
                "prompt_ko": "이 영상을 어디까지 공개할 예정인가요?",
                "options": [{"value": "public", "label": "불특정 다수에게 공개"}, {"value": "private", "label": "공개하지 않고 보관", "detail": "다른 사람에게 보여 주지 않음"}],
                "purpose_ko": "공개 범위에 따라 다른 인물의 얼굴을 알아볼 수 없게 해야 하는지가 달라집니다.",
            },
            {
                "fact_key": "consent.this_use",
                "fact_label_ko": "이번 이용에 대한 동의",
                "prompt_ko": "이 인물이 이번 이용에 동의했나요?",
                "options": [{"value": "given", "label": "동의함"}, {"value": "not_given", "label": "동의하지 않음"}],
                "purpose_ko": "동의 여부에 따라 처리 범위가 달라집니다.",
                "targets": persons,
            },
        ]

    def _mission(self, brief: str, results: list[ToolMessage], targets: list[str], finalized: int) -> dict[str, Any]:
        """The scripted judgement in the form rules m1 submit: analyses, a decision for every target, limits."""
        told = "\n".join(str(m.content) for m in results if m.name == "ask_user")
        text = brief + "\n" + "\n".join(str(m.content) for m in results)
        norms = [e for e in dict.fromkeys(EVIDENCE_ID.findall(text)) if not e.startswith(("prec", "detc", "ppc", "expc"))][:2]  # a scripted run writes no comparison
        cited = ["unknown#없는근거"] if self.bad_first_submission and finalized == 0 else norms
        scope = re.search(r'· purpose\.publication_scope: ".*?" → (.+)', brief + "\n" + told)
        protect = scope is None or not scope.group(1).startswith("공개하지 않고 보관")
        asked = list(dict.fromkeys(re.findall(r"^- (Q\d+) · ", told, re.M)))
        analysis = {
            "id": "A-1",
            "issue_ko": "동의가 확인되지 않은 제3자의 얼굴·이름·번호판을 공개 영상에서 처리해야 하는가",
            "conclusion_ko": "불특정 다수에게 공개한다면 처리해야 함 (고정 응답)" if protect else "공개하지 않고 보관한다면 처리하지 않아도 됨 (고정 응답)",
            "grounds_ko": f"공개 범위에 관한 답변: {scope.group(1) if scope else '확인되지 않음'}. 고정 응답 분석입니다.",
            "authorities": [{"evidence_id": e, "use": "supports", "application_ko": "고정 응답"} for e in cited],
            "affected_targets": targets,
            "question_ids": asked,
        }
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        decisions = []
        for kind in ("person", "text", "plate"):  # one decision for the targets of a kind: the same treatment for the same reason
            group = [t for t in targets if t.split("-")[0] == kind]
            if not group:
                continue
            decision = {"targets": group, "treatment": "mask" if protect else "keep", "reason_ko": "공개 영상이므로 식별할 수 없게 처리 (고정 응답)" if protect else "공개하지 않고 보관하므로 유지 (고정 응답)", "analysis_ids": ["A-1"]}
            if protect:
                decision["masks"] = [{"scope": scope_of[kind], "necessity": "required"}]
            decisions.append(decision)
        limits = []
        if scope is None:
            limits.append({"kind": "uncertainty", "statement_ko": "공개 범위가 확인되지 않음", "why_ko": "사용자 답변이 없는 실행 (고정 응답)", "about_analyses": ["A-1"]})
        if not cited:
            limits.append({"kind": "uncertainty", "statement_ko": "뒷받침 근거를 확보하지 못함", "why_ko": "검색 결과에 인용할 수 있는 근거가 없었음 (고정 응답)", "about_analyses": ["A-1"]})
        if not self.limits:  # rules m2b: what stays unresolved is said in the grounds
            analysis["grounds_ko"] += "".join(f" {limit['statement_ko']}: {limit['why_ko']}" for limit in limits)
            return {"analyses": [analysis], "decisions": decisions}
        return {"analyses": [analysis], "decisions": decisions, "limits": limits}

    @staticmethod
    def _casework(submission: dict[str, Any], asked: bool, two_layers: bool = False, targetless: bool = False) -> dict[str, Any]:
        """The same scripted judgement in the casework structure's form: authorities with a use, the question it
        rests on, and no pattern or confidence. Under rules r3 the targets it leaves as they are come as keeps;
        under r6 the analyses name no target, and the keeps come from the targets the scripted judgement is about."""
        analyses = []
        for analysis in submission["analyses"]:
            norms = [e for e in analysis["evidence_ids"] if not e.startswith(("prec", "detc", "ppc", "expc"))]  # a scripted run writes no comparison of a judgment
            analyses.append({
                "id": analysis["id"], "question_of_law": analysis["question_of_law"], "applicability": analysis["applicability"] if norms else "uncertain", "reasoning_ko": analysis["reasoning_ko"],
                "authorities": [{"evidence_id": e, "use": "supports", "note_ko": "고정 응답"} for e in norms], "affected_targets": analysis["affected_targets"],
                "depends_on_questions": ["Q1"] if asked else [], "conservative_assumption": analysis["conservative_assumption"] or (None if norms else "근거를 찾지 못해 보수적으로 처리"),
            })  # fmt: skip
        requirements = [{**{k: v for k, v in r.items() if k != "evidence_ids"}, "cues": [], "evidence_ids": []} for r in submission["requirements"]]
        if not two_layers:
            return {"analyses": analyses, "requirements": requirements, "unresolved": submission["unresolved"]}
        covered = {t for r in requirements for t in r["targets"]}
        about = {a["id"]: a["affected_targets"] for a in submission["analyses"]}  # whom the scripted judgement is about
        keeps = [{"target": t, "analysis_ids": [a["id"]], "reason_ko": "공개하지 않고 보관하므로 그대로 둡니다 (고정 응답)"} for a in analyses if a["applicability"] == "not_applies" for t in about[a["id"]] if t not in covered]
        if targetless:
            analyses = [{k: v for k, v in a.items() if k != "affected_targets"} for a in analyses]
        return {"analyses": analyses, "requirements": requirements, "keeps": keeps, "unresolved": submission["unresolved"]}

    @staticmethod
    def _question(person: str) -> dict[str, Any]:
        return {
            "fact_key": "purpose.publication_scope",
            "fact_label_ko": "공개 범위",
            "prompt_ko": "이 영상을 어디까지 공개할 예정인가요?",
            "options": [{"value": "public", "label": "불특정 다수에게 공개"}, {"value": "private", "label": "공개하지 않고 보관"}],
            "why_ko": "공개 범위에 따라 다른 사람의 얼굴을 알아볼 수 없게 해야 하는지가 달라집니다.",
            "evidence_ids": [],
            "impact": [{"option": "public", "effect_ko": "동의가 확인되지 않은 사람의 얼굴을 처리합니다."}, {"option": "private", "effect_ko": "처리하지 않습니다."}],
            "targets": [person],
        }

    def _submission(self, brief: str, results: list[ToolMessage], targets: list[str], finalized: int) -> dict[str, Any]:
        text = brief + "\n" + "\n".join(str(m.content) for m in results)
        evidence = list(dict.fromkeys(EVIDENCE_ID.findall(text)))
        cited = ["unknown#없는근거"] if self.bad_first_submission and finalized == 0 else evidence[:2]
        answered = re.search(r"purpose\.publication_scope = (\w+)", text)
        scope = answered.group(1) if answered else "unknown"
        protect = scope not in ("private", "limited")
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        analysis = {
            "id": "A-1",
            "question_of_law": "동의가 확인되지 않은 제3자의 얼굴·이름·번호판을 공개 영상에서 처리해야 하는가 (제3자 초상, 명찰 글자, 차량 번호판, 동의 범위, 결합 식별 단서)",
            "applicability": ("applies" if cited else "uncertain") if protect else "not_applies" if cited else "uncertain",
            "reasoning_ko": f"공개 범위가 {scope}입니다. 고정 응답 분석입니다.",
            "evidence_ids": cited,
            "affected_targets": targets,
            "depends_on_facts": ["purpose.publication_scope"],
            "conservative_assumption": None if cited else "근거를 찾지 못해 보수적으로 처리",
            "pattern_ref": "P01",
            "confidence": 0.5,
        }
        requirements = []
        if protect or not cited:
            for index, target in enumerate(targets, start=1):
                requirements.append({"id": f"REQ-{index}", "statement_ko": f"공개 영상이므로 {target}을(를) 식별할 수 없게 처리", "targets": [target], "scope": scope_of[target.split("-")[0]], "time_ranges": None, "derived_from_analysis_ids": ["A-1"], "evidence_ids": cited})
        unresolved = [] if answered else [{"item": "공개 범위", "assumption": "불특정 다수 공개로 가정"}]
        return {"analyses": [analysis], "requirements": requirements, "unresolved": unresolved}
