"""The run event bridge reports and charges each model reply once (stage 4 of the person-input experiment).

langchain's agent repairs a cut-off tool call by sending RemoveMessage(REMOVE_ALL_MESSAGES) and then the
whole message history again. The bridge used to report every earlier reply a second time and add its cost
to the case total again, so a run whose real spend was $0.66 stopped at the $1.00 budget
(eval_1208005349_62a7)."""
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

from privframe.core.infra.events import RunEventNormalizer


class CutOffOnce(BaseChatModel):
    """First reply: one complete tool call and one cut off at the output limit. Second reply: plain text.
    The provider gives no message id, as on OpenRouter; langchain assigns one."""

    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "cut-off-once"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "CutOffOnce":
        return self

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.calls += 1
        if self.calls == 1:
            message = AIMessage(
                content="",
                tool_calls=[{"name": "note", "args": {"text": "first"}, "id": "call-1", "type": "tool_call"}],
                invalid_tool_calls=[{"name": "note", "args": '{"text": "cut', "id": "call-2", "error": "cut off", "type": "invalid_tool_call"}],
                usage_metadata={"input_tokens": 1000, "output_tokens": 6000, "total_tokens": 7000},
            )
        else:
            message = AIMessage(content="done", usage_metadata={"input_tokens": 2000, "output_tokens": 10, "total_tokens": 2010})
        return ChatResult(generations=[ChatGeneration(message=message)])


@tool
def note(text: str) -> str:
    """Write a note."""
    return f"noted {text}"


def test_a_repaired_history_is_not_reported_or_charged_again():
    charged: list[float] = []
    normalizer = RunEventNormalizer(agents={"": ("fake", lambda i, o, c, w: (i + o) / 1_000_000)}, on_agent_cost=charged.append)
    agent = create_agent(CutOffOnce(), tools=[note])
    for namespace, mode, payload in agent.stream({"messages": [HumanMessage("go")]}, stream_mode=["tasks", "updates"], subgraphs=True):
        normalizer.feed(namespace, mode, payload)

    # the repair happened: the cut-off call got a tool message of its own
    results = [e for e in normalizer.events if e["kind"] == "tool.result"]
    assert [e["call"] for e in results] == ["call-1", "call-2"]
    assert "malformed or truncated" in results[1]["summary"]

    # each reply once: two model calls, two charges, two llm events, one report of each tool call and text
    assert charged == [0.007, 0.00201]
    assert [(e["tokensIn"], e["tokensOut"]) for e in normalizer.events if e["kind"] == "llm"] == [(1000, 6000), (2000, 10)]
    assert [e["call"] for e in normalizer.events if e["kind"] == "tool.call"] == ["call-1"]
    texts = [e["text"] for e in normalizer.events if e["kind"] == "message" and e["role"] in ("user", "assistant")]
    assert texts == ["go", "done"]
