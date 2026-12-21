import { expect, test } from "@playwright/test";
import { finishedDemoRun } from "./helpers";

const requestBody = { messages: [{ role: "tool", tool_call_id: "law", content: "SDK 도구 반환" }] };
const sent = { omissions: [], request: requestBody };
const output = { content: "", tool_calls: [{ name: "저장된_요청", id: "call", args: {} }] };
const native = {...output, content: [{type: "tool_use", id: "call", name: "저장된_요청", input: {}}]};
const missing = { omissions: [], incomplete: true };
const history = {
  status: "ok", inputAmbiguous: false, replyAmbiguous: false, related: [], priorCount: null,
  messages: [{ role: "tool", content: "체크포인트의 도구 결과", toolCallId: "law", calls: [] }],
  reply: { role: "assistant", content: "", calls: [{ name: "대조된_응답", args: {}, id: "reply-call" }] },
};

for (const c of [
  { name: "missing wire input", attempts: [missing], output: [output], fallbackInput: true, fallbackReply: false },
  { name: "lost wire output", attempts: [sent], output: null, fallbackInput: false, fallbackReply: true },
  { name: "output without HTTP attempts", attempts: [], output: [output], fallbackInput: true, fallbackReply: false },
  { name: "partial and redacted", attempts: [{ ...sent, omissions: ["/messages/0/headers"] }],
    output: [{content: "수신 조각"}], partial: true, fallbackInput: true, fallbackReply: true },
  { name: "provider and normalized tool call", attempts: [sent], output: [native], fallbackInput: false, fallbackReply: false },
  { name: "complete wire evidence", attempts: [sent], output: [output], fallbackInput: false, fallbackReply: false },
  { name: "failed to read record", attempts: [], output: null, unavailable: true, fallbackInput: true, fallbackReply: true },
]) {
  test("independent model evidence — " + c.name, async ({ page, request }) => {
    const run = await finishedDemoRun(request);
    const model = { kind: "llm", seq: 1, t: 1, node: "legal_analyst/model", agent: "legal_analyst", messageId: "m",
      messagesIn: 1, model: "loopback", ms: 15, costUsd: 0, tokensIn: 1, tokensOut: 1, cachedIn: 0 };
    await page.route("**/api/runs/" + run + "/events", route => route.fulfill({
      contentType: "text/event-stream", body: [model, {seq: 2, t: 2, kind: "run.end", status: "COMPLETED"}]
        .map(e => "data: " + JSON.stringify(e) + "\n\n").join(""),
    }));
    await page.route("**/api/config", async route => {
      const res = await route.fetch();
      await route.fulfill({json: {...await res.json(), backend: "real"}});
    });
    await page.route("**/api/observability", route => route.fulfill({json: {targets: {}, inspector: true}}));
    const path = "**/api/lab/runs/" + run;
    await page.route(path + "/records", route => route.fulfill({json: [
      {id: "wire", kind: "dispatch", group: "모델 호출", title: "호출", message: "m", call:""},
      {id: "tool", kind: "message", group: "법률 분석", title: "대화 · tool", role: "tool", message: "m", call: "law"},
    ]}));
    await page.route(path + "/records/wire", route => c.unavailable ? route.fulfill({status: 422, json: {detail: "unavailable"}}) :
      route.fulfill({ json: { attempts: c.attempts, output: c.output, baseline: "first", status: c.partial ? "partial" : "complete",
        ...(c.partial ? {error:"ValueError", outputOmissions:["/0/content/0/data"]} : {}) } }));
    await page.route(path + "/model-history/1", route => route.fulfill({json: history}));
    await page.goto("/lab/runs/" + run + "?item=e:1");
    const panel = page.locator(".ri-sheet");
    await expect(panel).toContainText(c.unavailable ? "호출 기록 조회 실패" : c.attempts.length ? "최초 입력" : "보관된 HTTP 요청 없음");
    if (c.fallbackInput) await expect(panel.locator('[data-history="input"]')).toBeVisible();
    else await expect(panel.locator('[data-history="input"]')).toHaveCount(0);
    if (c.fallbackReply) await expect(panel.getByText("대조된_응답", {exact:true})).toBeVisible();
    else await expect(panel.locator('[data-history="reply"]')).toHaveCount(0);
    await expect(panel.getByText("응답 메시지 열기", {exact:true})).toHaveCount(0);
    if (c.output?.[0] === output || c.output?.[0] === native) await expect(panel.getByText("저장된_요청", {exact:true})).toHaveCount(1);
    if (c.partial) {
      await expect(panel).toContainText("부분 응답");
      await expect(panel).toContainText("/messages/0/headers");
      await expect(panel).toContainText("/0/content/0/data");
      await expect(panel.getByText("수신 조각", {exact:true})).toHaveCount(1);
      await panel.screenshot({path: test.info().outputPath("partial-wire-independent-sources.png")});
    }
    if (c.name === "lost wire output") await expect(panel).toContainText("응답 구성 요소 미보관");
    if (c.name === "complete wire evidence") await expect(panel.getByText("SDK 도구 반환", {exact:true})).toHaveCount(1);
  });
}

test("an unmatched model step exposes saved tool arguments without treating the return as its reply", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  const actor = "legal_analyst", node = actor + "/model";
  const model = { kind: "llm", node, agent: actor, model: "local", ms: 2, tokensIn: 1, tokensOut: 1, cachedIn: 0, costUsd: 0 };
  const events = [
    { kind: "node.start", node, task: "first" }, model,
    { kind: "tool.call", tool: "ask_user", agent: actor, call: "c1", args: '{"fact":"당시 질문"}' },
    { kind: "node.end", node, task: "first", result: "ok", costUsd: 0, writes: [] },
    { kind: "tool.result", tool: "ask_user", agent: actor, call: "c1", text: "나중에 받은 답", ok: true, summary: "" },
    { kind: "run.end", status: "COMPLETED" },
  ].map((e, i) => ({...e, seq: i+1, t: i+1}));
  await page.route("**/api/runs/" + run + "/events", route => route.fulfill({ contentType: "text/event-stream",
    body: events.map(e => "data: " + JSON.stringify(e) + "\n\n").join("") }));
  await page.route("**/api/config", async route => {
    const res = await route.fetch();
    await route.fulfill({json: {...await res.json(), backend: "real"}});
  });
  await page.route("**/api/observability", route => route.fulfill({ json: {targets: {}, inspector: true} }));
  await page.route("**/api/lab/runs/" + run + "/records", route => route.fulfill({json: []}));
  let reply = false;
  await page.route("**/api/lab/runs/" + run + "/model-history/2", route => route.fulfill({json: {
    ...history, messages: [], reply: reply ? history.reply : null,
  }}));
  await page.goto("/lab/runs/" + run + "?item=e:2");
  const sheet = page.locator(".ri-sheet");
  await expect(sheet.getByText("같은 모델 단계의 도구 호출", {exact:true})).toBeVisible();
  await sheet.getByRole("button", { name: "기록된 호출 인자", exact:true }).click({timeout:4000});
  await expect(sheet).toContainText("당시 질문");
  await expect(sheet).not.toContainText("나중에 받은 답");
  await expect(sheet).not.toContainText("모델이 요청한 도구");
  await sheet.screenshot({path: test.info().outputPath("same-step-recorded-arguments.png")});
  reply = true;
  await page.reload();
  await expect(sheet.locator('[data-history="reply"]')).toBeVisible();
  await expect(sheet.getByRole("button", { name: "기록된 호출 인자", exact:true })).toHaveCount(0);
});
