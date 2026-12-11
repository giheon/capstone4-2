"""Stage 0 ②: what the Anthropic route actually sends back, without a paid call.

Builds the analyst's chat model the way casework_m1 does (effort, cache marker via model settings) and renders a
request payload for a history that contains an assistant turn with a signed thinking block, a progress-update
thinking block, a tool call, then the tool result and a mid-conversation system message."""
import json
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

llm = ChatAnthropic(model="claude-sonnet-5-5", api_key="sk-test", max_tokens=32000, output_config={"effort": "medium"})
ai = AIMessage(content=[
    {"type": "thinking", "thinking": "", "signature": "SIG-1"},
    {"type": "text", "text": "검색합니다."},
    {"type": "tool_use", "id": "toolu_1", "name": "search_law", "input": {"queries": ["초상권"]}},
], tool_calls=[{"id": "toolu_1", "name": "search_law", "args": {"queries": ["초상권"]}}])
history = [
    SystemMessage("SYSTEM PROMPT"),
    HumanMessage("BRIEF"),
    ai,
    ToolMessage("RESULT", tool_call_id="toolu_1", name="search_law"),
]
for label, messages in (("plain", history), ("mid-system", [*history, SystemMessage("STATUS NOTE")])):
    try:
        payload = llm._get_request_payload(messages, cache_control={"type": "ephemeral"})
    except Exception as error:  # noqa: BLE001
        print(label, "ERROR", type(error).__name__, error)
        continue
    print("=====", label)
    print("system:", json.dumps(payload.get("system"), ensure_ascii=False))
    print("output_config:", payload.get("output_config"), "thinking:", payload.get("thinking"), "cache_control:", payload.get("cache_control"))
    for i, m in enumerate(payload["messages"]):
        print(i, m["role"], json.dumps(m["content"], ensure_ascii=False)[:300])
