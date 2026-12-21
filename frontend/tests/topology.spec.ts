// The Lab's view of one run (`/lab/runs/:runId`) on the mock backend: the run bar, the graph beside the run's
// summary, the task flow, every node's input and output as a document that scrolls, and the raw records.
import { type APIRequestContext, type Locator, type Page, expect, test } from "@playwright/test";
import { clickNode, jumpLine, jumpNode } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

interface Run {
  id: string;
  status: string;
  live: boolean;
  autopilot: boolean;
  forkedFrom?: string;
  forkedAt?: string;
  waitingFor?: string;
}

const listRuns = async (request: APIRequestContext) => (await (await request.get("/api/lab/runs")).json()) as Run[];

/**
 * The demo run the mock records when it starts (the oldest in the list, with the default profile): it is over, so
 * its record does not move, and it is the same whatever the other tests start meanwhile.
 */
async function finishedDemo(request: APIRequestContext): Promise<string> {
  const demos = (await listRuns(request)).filter((r) => r.id.startsWith("demo_") && r.status === "COMPLETED" && !r.live);
  expect(demos.length).toBeGreaterThan(0);
  return demos[demos.length - 1].id;
}

async function openFinishedDemo(page: Page, request: APIRequestContext, query = ""): Promise<string> {
  const id = await finishedDemo(request);
  await page.goto(`/lab/runs/${id}${query || "?view=records"}`);
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toBeAttached();
  return id;
}

const block = (page: Page, node: string) => page.locator(`.stages [data-node="${node}"]`).first();

/** a block the page went to stands right under the two bars that stay at the top */
async function atTop(page: Page, node: string): Promise<void> {
  await expect.poll(async () => Math.round((await block(page, node).boundingBox())?.y ?? -1)).toBeGreaterThan(90);
  await expect.poll(async () => Math.round((await block(page, node).boundingBox())?.y ?? 9999)).toBeLessThan(200);
}

test("the summary is the run in six blocks, read without scrolling", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 }); // the size the panel is laid out for; on a shorter window the row grows (next test)
  await openFinishedDemo(page, request);
  const summary = page.locator(".summary");
  await expect(summary.locator(".sum-name")).toHaveText(["지금 상태", "구간 진행", "주의할 것", "결과", "합계", "출처"]);
  const blockOf = (name: string) =>
    summary.locator(".sum-block", {
      has: page.getByRole("heading", { name, exact: true }),
    });

  await expect(summary.getByTestId("run-now")).toHaveText(/^완료 · \d+분 \d+초$/); // how long the run took is an amount of time (lib/format `duration`), not a point on its clock
  // the five sections, each with what became of it
  const sections = summary.locator(".sec-row");
  await expect(sections.locator(".sec-name")).toHaveText(["영상 정보 추출", "법률 분석", "계획", "검토 · 감사", "렌더 · 검증"]);
  for (const row of await sections.all()) {
    await expect(row).toHaveAttribute("data-status", "done");
    await expect(row.locator(".sec-time")).toHaveText(/완료 .*\d/);
  }
  await expect(blockOf("주의할 것").locator(".att-row, .sum-none").first()).toBeVisible();
  // one line per result the run has produced
  await expect(blockOf("결과").locator("[data-result]")).toHaveCount(5);
  await expect(blockOf("결과").locator('[data-result="plan"] dd')).toContainText(/^v\d+ · /); // the row is labelled 계획: the line does not repeat the word
  // one way of writing money on the whole screen
  await expect(summary.getByTestId("run-cost")).toHaveText(/^\$\d+(\.\d{2,4})? \/ 상한 \$\d+(\.\d{2,4})?$/);
  await expect(blockOf("합계")).toContainText(/LLM \d+ · 도구 \d+/);
  await expect(blockOf("합계")).toContainText(/입력 [\d,]+ · 출력 [\d,]+/);
  await expect(blockOf("출처").locator(".sum-profile")).toHaveAttribute("href", /^\/lab\/profiles\//);

  // all of it without scrolling the panel, and no line cut short
  expect(await summary.locator(".sum-body").evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
  expect(await summary.locator(".sum-kv dd").evaluateAll((cells) => cells.filter((el) => el.scrollWidth > el.clientWidth + 1).length)).toBe(0);

  // the run bar is one row: the figures and the profile have moved here
  const bar = page.locator(".runbar");
  expect((await bar.boundingBox())!.height).toBeLessThanOrEqual(48);
  await expect(bar).not.toContainText("$");
  await expect(bar.locator(".segmented label").first()).toHaveText("최종 상태");

  // the panel folds away and stays folded
  await summary.getByRole("button", { name: "실행 요약 접기" }).click();
  await expect(page.locator(".sum-block")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "실행 요약 펼치기" })).toBeVisible();
  await page.getByRole("button", { name: "실행 요약 펼치기" }).click();
  await expect(page.locator(".sum-block")).toHaveCount(6);
});

test("picking a node goes to its block: what went in and what came out, whole", async ({ page, request }) => {
  const id = await openFinishedDemo(page, request);
  const detail = await (await request.get(`/api/cases/${id}`)).json();

  await clickNode(page, "plan");
  await expect(page).toHaveURL(/[?&]node=plan$/);
  const plan = block(page, "plan");
  await expect(plan).toHaveClass(/is-selected/);
  await atTop(page, "plan");
  await expect(plan.getByRole("heading", { name: "입력", exact: true })).toBeVisible();
  await expect(plan.getByRole("heading", { name: "출력", exact: true })).toBeVisible();
  // input: every requirement, its whole statement. Output: every decision with its whole rationale.
  expect(detail.requirements.length).toBeGreaterThan(0);
  for (const requirement of detail.requirements) await expect(plan.locator(".nb-col").first()).toContainText(requirement.statement);
  for (const decision of detail.plan.decisions) {
    const row = plan.locator(`.nb-col >> nth=1 >> tr[data-item="${decision.id}"]`);
    await expect(row).toContainText(decision.targetLabel);
    await expect(row).toContainText(decision.rationale);
  }
  // how it was processed: the rule plan (planner.method = rule, the default) calls no model, so the block lists no calls;
  // a node that calls one lists each call with its tokens and cost
  await expect(plan.locator(".doc-calls")).toHaveCount(0);
  await expect(block(page, "review_guide").locator(".doc-calls tbody tr").first()).toContainText("$");

  // the graph and the task flow mark the same node, and the summary is still the run's
  await expect(page.locator('.react-flow__node[data-id="plan"] .tn')).toHaveClass(/is-selected/);
  await expect(page.locator(".tl-bar.is-selected")).not.toHaveCount(0);
  await expect(page.locator(".summary").getByTestId("run-now")).toContainText("완료");
  await expect(page.locator(".summary .sum-name")).toHaveCount(6);

  // the part a node used reads the same in the graph and in the block: the card's caption names the block's part
  const part = await plan.locator(".nb-part-name").textContent();
  expect(part).toBeTruthy();
  await expect(page.locator('.react-flow__node[data-id="plan"] .tn-sub')).toContainText(part!);

  // Escape lets go of the node; the page stays where it is
  await page.keyboard.press("Escape");
  await expect(page).not.toHaveURL(/node=/);
  await expect(page.locator(".stages .is-selected")).toHaveCount(0);
  await expect(page.locator(".react-flow__node .is-selected")).toHaveCount(0);

  // every section leads back up to the graph
  await page.locator('.stages [data-section="plan"] .stage-top').click();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);

  // a bar of the task flow and a row of the summary pick a node the same way
  await page.locator('.tl-bar[title^="render_original"]').click();
  await expect(page).toHaveURL(/[?&]node=render_original$/);
  await atTop(page, "render_original");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator('.summary .sec-row[data-section="analysis"]').click();
  await expect(page).toHaveURL(/[?&]node=legal_analyst$/);
  await atTop(page, "legal_analyst");
});

test("an agent's block holds its conversation: arguments by name, results whole, its inner nodes marked in it", async ({ page, request }) => {
  const id = await openFinishedDemo(page, request);
  const detail = (await (await request.get(`/api/cases/${id}`)).json()) as { questions: { id: string; status: string }[] };
  await clickNode(page, "legal_analyst/search_law");
  const agent = block(page, "legal_analyst");
  const calls = agent.locator('.conv-item.role-call[data-node="legal_analyst/search_law"]');
  await expect(calls.first()).toHaveClass(/is-selected/);
  await expect(calls.first()).toBeInViewport();
  // the arguments are laid out by name, whole
  const fields = calls.first().locator(".st-kv > div");
  await expect(fields.filter({ has: page.locator("dt", { hasText: /^query$/ }) }).locator("dd")).not.toHaveText("");
  await expect(fields.filter({ has: page.locator("dt", { hasText: /^kinds$/ }) }).locator("dd")).not.toHaveText("");
  // each call is followed by what the tool returned
  const results = agent.locator('.conv-item.role-tool[data-node="legal_analyst/search_law"]');
  expect(await results.count()).toBe(await calls.count());
  await expect(results.first().locator(".doc-text")).not.toHaveText("");
  await expect(agent.locator(".nb-cut")).toHaveCount(0);
  // the other nodes inside the agent are parts of the same block
  await expect(agent.locator('.doc-anchor[data-node="legal_analyst/model"] .turn').first()).toBeVisible();
  await expect(agent.locator('.doc-anchor[data-node="legal_analyst/validate"] li').first()).toBeVisible();
  await expect(agent.locator(".doc-budgets")).toContainText(/도구 호출\s*\d+\/\d+/);
  // structured results beside it: what the video was read into goes in, questions, analyses and requirements come out
  await expect(agent.locator(".nb-col").first().getByRole("heading", { name: /영상에서 찾은 대상/ })).toBeVisible();
  await expect(agent.locator(".nb-col").first()).not.toContainText(/알려진 사실|추론/);
  for (const title of [/^질문/, /^분석/, /^보호 요건/]) await expect(agent.locator(".nb-col").nth(1).getByRole("heading", { name: title })).toBeVisible();
  // the facts are written where the answers arrive: one row for each answered question, naming it
  const answers = block(page, "await_answers");
  const answeredQuestions = detail.questions.filter((q) => q.status === "answered");
  expect(answeredQuestions.length).toBeGreaterThan(0);
  const rows = answers.locator(".nb-col").nth(1).locator("table.doc-table tbody tr");
  await expect(answers.locator(".nb-col").nth(1).getByRole("heading", { name: /^사실/ })).toBeVisible();
  await expect(rows).toHaveCount(answeredQuestions.length);
  await expect(rows.locator(".tag")).toHaveText(answeredQuestions.map((q) => `${q.id} 답변`));
});

test("an agent's reasoning is read turn by turn: what each call of the model was newly given, and what it decided", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  await clickNode(page, "legal_analyst/model");
  const agent = block(page, "legal_analyst");
  const turns = agent.locator(".turn");
  await expect(turns.first()).toBeVisible();
  const count = await turns.count();
  // one turn per call of the model, each with what that call cost
  const calls = await agent.locator(".turn-head").allTextContents();
  expect(calls.length).toBe(count);
  for (const head of calls) expect(head).toMatch(/추론 \d+회차.*입력 [\d,]+ · 출력 [\d,]+ 토큰 · \$/);
  await expect(agent.locator(".doc-turns")).toHaveClass(/is-selected/);
  // every turn has both sides, and a line that says the turn in short
  for (let i = 0; i < count; i += 1) {
    await expect(turns.nth(i).getByRole("heading", { name: /^입력 — / })).toBeVisible();
    await expect(turns.nth(i).getByRole("heading", { name: /^출력 — / })).toBeVisible();
    await expect(turns.nth(i).locator(".turn-gist")).toContainText(" → ");
  }
  // the first turn starts from the system prompt; what the model said is on the output side only
  await expect(turns.first().locator(".turn-col").first().locator(".conv-item").first()).toHaveClass(/role-system/);
  await expect(agent.locator(".turn-col:first-child .conv-item.role-call")).toHaveCount(0);
  await expect(agent.locator(".turn-col:last-child .conv-item.role-tool")).toHaveCount(0);
  // a tool's result is what a later turn was given: never in the turn that called it
  const called = agent.locator('.turn .conv-item.role-call[data-node="legal_analyst/search_law"]').first();
  const returned = agent.locator('.conv-item.role-tool[data-node="legal_analyst/search_law"]').first();
  const turnOf = (item: Locator) => item.evaluate((el) => Number(el.closest(".turn")?.getAttribute("data-turn") ?? Number.POSITIVE_INFINITY));
  expect(await turnOf(returned)).toBeGreaterThan(await turnOf(called));
  // a question to the person and their answer are named as such, and the answer is the input of the turn after
  const question = agent.locator(".conv-item.role-call").filter({ has: page.locator(".conv-role", { hasText: "사용자에게 질문" }) });
  const answer = agent.locator(".conv-item.role-tool").filter({ has: page.locator(".conv-role", { hasText: "사용자 답변" }) });
  await expect(question.first()).toBeVisible();
  await expect(answer.first()).toBeVisible();
  const asked = await turnOf(question.first()); // counted from 1
  expect(await turnOf(answer.first())).toBe(asked + 1);
  // and that turn's output is what the model decided with the answer in hand
  await expect(turns.nth(asked).locator(".turn-col").last().locator(".conv-item.role-call").first()).toBeVisible();
});

test("nothing in the document is cut: no clipped box, no ellipsis, no clamp", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  await expect(block(page, "report")).toBeAttached();
  await expect(block(page, "plan").locator("tr[data-item]").first()).toBeAttached();
  const cut = await page.locator(".stages").evaluate((root) => {
    const found: string[] = [];
    for (const el of root.querySelectorAll<HTMLElement>("*")) {
      if (!(el instanceof HTMLElement)) continue;
      const style = getComputedStyle(el);
      const name = `${el.tagName.toLowerCase()}.${el.className}`;
      if (style.textOverflow === "ellipsis") found.push(`ellipsis ${name}`);
      if (style.maxHeight !== "none") found.push(`max-height ${name}`);
      if (style.getPropertyValue("-webkit-line-clamp") !== "none") found.push(`clamp ${name}`);
      const clips = style.overflowX !== "visible" || style.overflowY !== "visible";
      if (clips && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1)) found.push(`clipped ${name}`);
    }
    return found;
  });
  expect(cut).toEqual([]);
  // the page scrolls down, never sideways
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  // and it is a page: no block under the graph has a scroller of its own
  for (const selector of [".timeline", ".stages", ".run-records"]) {
    expect(await page.locator(selector).evaluate((el) => getComputedStyle(el).overflowY), selector).toBe("visible");
  }
});

test("no text around the graph is smaller than 12px, and a task bar's name stands on solid ground", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const small = await page.locator(".lab").evaluate((root) => {
    const found = new Set<string>();
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const el = node.parentElement;
      if (!el || !node.textContent?.trim()) continue;
      if (el.closest(".react-flow")) continue; // the graph's cards keep their own design (the user's choice): they are read zoomed in
      const size = Number.parseFloat(getComputedStyle(el).fontSize);
      if (size < 12) found.add(`${size}px ${el.tagName.toLowerCase()}.${el.className}`);
    }
    return [...found];
  });
  expect(small).toEqual([]);

  // contrast of the names on the task bars (WCAG 2 relative luminance), whatever the bar is filled with
  const contrast = await page.locator(".tl-bar-text").evaluateAll((els) =>
    els.map((el) => {
      const channel = (v: number) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
      const luminance = (color: string) => {
        const [r, g, b, a = "1"] = color.match(/[\d.]+/g) ?? [];
        if (Number(a) < 1) return Number.NaN; // not a solid ground
        return 0.2126 * channel(Number(r)) + 0.7152 * channel(Number(g)) + 0.0722 * channel(Number(b));
      };
      const style = getComputedStyle(el);
      const [light, dark] = [luminance(style.color), luminance(style.backgroundColor)].sort((a, b) => b - a);
      return (light + 0.05) / (dark + 0.05);
    }),
  );
  expect(contrast.length).toBeGreaterThan(0);
  for (const ratio of contrast) expect(ratio).toBeGreaterThanOrEqual(4.5);

  // the task flow says how often a person answered, not "대기"
  const flow = page.locator(".timeline");
  await expect(flow.locator(".run-block-note")).toHaveText(/^태스크 \d+ · 사람 응답 \d+회$/);
  await flow.getByRole("button", { name: "접기" }).click();
  await expect(flow.locator(".tl-bar")).toHaveCount(0);
  await flow.getByRole("button", { name: "펼치기" }).click();
  await expect(flow.locator(".tl-bar").first()).toBeVisible();
});

test("a link to a node opens on that node, and the keyboard reaches every node", async ({ page, request }) => {
  const id = await openFinishedDemo(page, request, "?node=render_original");
  await expect(block(page, "render_original")).toHaveClass(/is-selected/);
  await atTop(page, "render_original");
  await expect(page.locator('.react-flow__node[data-id="render_original"] .tn')).toHaveClass(/is-selected/);
  await expect(block(page, "render_original").getByRole("heading", { name: /출력 파일/ })).toBeVisible();

  // a step inside the subgraph: the graph opens the subgraph, the page goes to the step
  await page.goto(`/lab/runs/${id}?node=perceive/ocr`);
  await expect(page.locator(".canvas-crumb")).toContainText("지각 서브그래프");
  await expect(page.locator('.react-flow__node[data-id="perceive/ocr"] .tn')).toHaveClass(/is-selected/);
  await expect(block(page, "perceive/ocr")).toHaveClass(/is-selected/);
  await atTop(page, "perceive/ocr");
  await page.locator(".canvas-crumb").getByRole("button", { name: "전체 토폴로지" }).click();
  await expect(page).toHaveURL(/[?&]node=perceive$/);

  // keyboard: a focused node shows its focus, and Enter opens it
  await page.goto(`/lab/runs/${id}?view=records`);
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toBeAttached();
  await page.keyboard.press("Tab");
  const node = page.locator('.react-flow__node[data-id="verify_output"]');
  await node.focus();
  expect(await node.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe("none");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/[?&]node=verify_output$/);
  await atTop(page, "verify_output");
  await expect(block(page, "verify_output").locator("table tbody tr").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).not.toHaveURL(/node=/);
});

test("the records are three lists under one heading, and the list is in the address", async ({ page, request }) => {
  const id = await openFinishedDemo(page, request);
  const records = page.locator(".run-records");
  const tabs = records.getByRole("tab");
  await expect(tabs).toHaveText([/^이벤트\d+$/, /^상태\d+$/, /^체크포인트\d+$/]);
  await expect(records.getByRole("tab", { name: /이벤트/ })).toHaveAttribute("aria-selected", "true");
  await expect(records.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "rec-tab-events");
  await expect(records.locator(".event-row").first()).toBeAttached();

  // arrow keys move between the lists
  await records.getByRole("tab", { name: /이벤트/ }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(records.getByRole("tab", { name: /상태/ })).toHaveAttribute("aria-selected", "true");
  await expect(records.getByRole("tab", { name: /상태/ })).toBeFocused();
  await expect(page).toHaveURL(/[?&]tab=state$/);
  await expect(records.locator(".state-table tbody tr[data-channel]").first()).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/[?&]tab=checkpoints$/);
  await expect(records.locator(".ckpt").first()).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page).not.toHaveURL(/tab=/);

  // a link that names a list opens on the records
  await page.goto(`/lab/runs/${id}?tab=checkpoints`);
  await expect(records.getByRole("tab", { name: /체크포인트/ })).toHaveAttribute("aria-selected", "true");
  await expect(records).toBeInViewport();
  // lists and tables at a size that can be read
  for (const cell of await records.locator(".rec-table td, .rec-table th").all()) {
    expect(Number.parseFloat(await cell.evaluate((el) => getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(12);
  }
});

test("a replay shows the summary and the document as of its cursor", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const summary = page.locator(".summary");
  await page.getByText("재생", { exact: true }).click();
  await page.getByLabel("이벤트 위치").fill("60");
  await expect(summary.getByTestId("run-now")).not.toContainText("완료");
  const statuses = await summary.locator(".sec-row").evaluateAll((rows) => rows.map((row) => (row as HTMLElement).dataset.status));
  expect(statuses[statuses.length - 1]).toBe("idle");
  await expect(summary.locator('.sec-row[data-status="idle"]').first()).toContainText("미실행");
  expect(await summary.locator("[data-result]").count()).toBeLessThan(5);
  // the document shows no result of a node that has not run yet, and says what the results it does show are
  await expect(block(page, "report")).toHaveCount(0);
  await expect(page.locator('.stages [data-section="render"] .stage-skip')).toHaveText("미실행");
  await expect(page.locator(".stages .stage-note").first()).toContainText("재생 위치가 실행의 끝보다 앞입니다");
  // back at the end nothing is held back
  await page.getByText("최종 상태", { exact: true }).click();
  await expect(summary.getByTestId("run-now")).toContainText("완료");
  await expect(page.locator(".stages .stage-note")).toHaveCount(0);
  await expect(block(page, "report")).toBeAttached();
});

test("a run that continues from a checkpoint says so: 이어 감 for what it did not run", async ({ page, request }) => {
  const run = (await listRuns(request)).find((r) => r.forkedFrom && r.forkedAt === "plan" && r.status === "COMPLETED");
  expect(run, "the mock seeds runs that continue in front of the plan").toBeTruthy();
  await page.goto(`/lab/runs/${run!.id}?view=records`);
  await expect(page.locator('.react-flow__node[data-id="plan"] .st-done')).toBeAttached();
  const summary = page.locator(".summary");
  const sections = summary.locator(".sec-row");
  // the sections in front of the entry were not run here: they are neither "미실행" nor waiting
  for (const index of [0, 1]) {
    await expect(sections.nth(index)).toHaveAttribute("data-status", "resumed");
    await expect(sections.nth(index).locator(".sec-word")).toHaveText("이어 감");
  }
  await expect(sections.nth(2)).not.toHaveAttribute("data-status", "resumed");
  await expect(summary.locator(".att-row", { hasText: "체크포인트 재개" })).toContainText("‘계획’ 앞까지");
  await expect(summary.locator(".sum-block", { hasText: "출처" }).getByRole("link", { name: run!.forkedFrom! })).toHaveAttribute("href", `/lab/runs/${run!.forkedFrom}`);
  // the graph and the document say the same of those nodes
  for (const node of ["ingest", "perceive", "legal_analyst"]) await expect(page.locator(`.react-flow__node[data-id="${node}"]`)).toContainText("이어 감");
  const carried = page.locator('.stages [data-section="perception"]');
  await expect(carried.locator(".stage-skip")).toContainText("이어 감 — 앞 실행의 결과를 씀");
  await expect(carried.getByRole("link", { name: run!.forkedFrom! })).toHaveAttribute("href", `/lab/runs/${run!.forkedFrom}`);
  await expect(carried.locator(".nb")).toHaveCount(0);
  // what did run here has its block, with the carried-over requirements as its input
  await expect(
    block(page, "plan")
      .locator(".nb-col")
      .first()
      .getByRole("heading", { name: /보호 요건/ }),
  ).toBeVisible();
});

test("a run that waits for a person says what is asked, in the summary and at the node", async ({ page, request }) => {
  // a service case answers nothing by itself: it stops at the first thing it needs a person for
  const created = await request.post("/api/cases", {
    data: { filename: "cafe.mp4", sizeBytes: 1000, sample: true },
  });
  const id = ((await created.json()) as { id: string }).id;
  await expect.poll(async () => (await listRuns(request)).find((r) => r.id === id)?.waitingFor, { timeout: 30_000 }).toBe("identity");

  await page.goto(`/lab/runs/${id}?view=records`);
  const summary = page.locator(".summary");
  await expect(summary.getByTestId("run-now")).toContainText("응답 대기");
  await expect(summary.locator(".sum-asked")).toContainText("대상 확인");
  await expect(summary.locator(".sum-asked")).toContainText("묶음 불확실");
  await expect(summary.locator(".sum-answer")).toHaveText("서비스 화면에서 대상 확인");
  await expect(summary.locator(".sum-answer")).toHaveAttribute("href", `/cases/${id}`);
  await expect(summary.locator('.sec-row[data-section="analysis"]')).toHaveAttribute("data-status", "waiting");
  await expect(summary.locator('.sec-row[data-section="analysis"] .sec-word')).toContainText("응답 대기");
  await expect(summary.locator('.sec-row[data-section="plan"] .sec-word')).toHaveText("미실행");
  await expect(page.locator(".runbar-actions .btn-primary")).toHaveText("서비스 화면에서 대상 확인");
  await expect(page.locator(".runbar .segmented label").first()).toHaveText("실시간");
  await expect(page.locator('.react-flow__node[data-id="await_identity"] .st-waiting')).toBeAttached();

  // the summary's line leads to the node that waits: its block shows the question whole and no answer yet
  await summary.locator(".sum-asked button").click();
  const waiting = block(page, "await_identity");
  await expect(waiting).toHaveClass(/is-selected/);
  await atTop(page, "await_identity");
  const detail = await (await request.get(`/api/cases/${id}`)).json();
  await expect(waiting.locator(".nb-col").first()).toContainText(detail.identity.prompt);
  await expect(waiting.locator(".nb-status")).toHaveText("응답 대기");
  await expect(waiting.locator(".nb-col").nth(1)).toContainText("아직 끝나지 않았습니다");
});

test("on a short window the summary is not a scroller of its own: the row of the graph and the summary grows to it", async ({ page, request }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await openFinishedDemo(page, request);
  const summary = page.locator(".summary");
  const body = summary.locator(".sum-body");
  await expect(summary.locator(".sum-name")).toHaveCount(6);
  expect(await body.evaluate((el) => getComputedStyle(el).overflowY)).toBe("visible");
  expect(await body.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
  // the last block ends inside the panel, and the graph's frame is as tall as the panel beside it
  const panel = (await summary.boundingBox())!;
  const last = (await summary.locator(".sum-block").last().boundingBox())!;
  expect(last.y + last.height).toBeLessThanOrEqual(panel.y + panel.height + 1);
  const frame = (await page.locator(".canvas-frame").boundingBox())!;
  expect(Math.abs(frame.y + frame.height - (panel.y + panel.height))).toBeLessThanOrEqual(1);
});

test("the wheel over the graph scrolls the page; with ⌘ or Ctrl held it zooms the graph instead", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const zoom = () => page.locator(".zoom").innerText().then((t) => t.match(/\d+%/)?.[0] ?? "");
  const frame = (await page.locator(".canvas-frame").boundingBox())!;
  await page.mouse.move(frame.x + frame.width / 2, frame.y + frame.height / 2);
  const start = await zoom();
  // the page is one document: a plain wheel moves it, and the graph stays as it was
  await page.mouse.wheel(0, 200);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  expect(await zoom()).toBe(start);
  for (const key of ["Meta", "Control"]) {
    await page.evaluate(() => window.scrollTo(0, 0));
    const box = (await page.locator(".canvas-frame").boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const before = await zoom();
    await page.keyboard.down(key);
    await page.mouse.wheel(0, -200);
    await page.keyboard.up(key);
    await expect.poll(zoom, { message: `${key} + wheel zooms` }).not.toBe(before);
    expect(await page.evaluate(() => window.scrollY), `${key} + wheel leaves the page where it was`).toBe(0);
  }
  // and the way is said where the zoom is
  await expect(page.locator(".zoom")).toHaveAttribute("title", /⌘.*Ctrl.*휠/);
});

test("off the graph, a line under the run bar goes to any section, any node, the task flow and the records", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const line = jumpLine(page);
  const bar = page.locator(".runbar");
  const graph = page.locator(".topo-body");
  const top = async (locator: Locator) => Math.round((await locator.boundingBox())!.y);
  const bottom = async (locator: Locator) => {
    const b = (await locator.boundingBox())!;
    return Math.round(b.y + b.height);
  };
  // with the graph on screen the line waits under it, in the page; it covers nothing of the graph
  await expect(line).toBeVisible();
  expect(await top(line)).toBeGreaterThanOrEqual((await bottom(graph)) - 1);
  // every section of the document is one press away, with its status said by its mark
  const sections = await page.locator(".stages .stage").evaluateAll((els) => els.map((el) => (el as HTMLElement).dataset.section ?? ""));
  expect(sections.length).toBe(5);
  await expect(line.locator("[data-jump-section]")).toHaveCount(5);
  for (const button of await line.locator("[data-jump-section]").all()) await expect(button.locator(".ti-st")).toHaveCount(1);

  // far down the page the line stays under the run bar
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(async () => Math.abs((await top(line)) - (await bottom(bar)))).toBeLessThanOrEqual(1);
  await expect(line).toBeInViewport();

  // a section: its head comes to rest under the line, and the line says that is where the page is
  await line.locator('[data-jump-section="plan"]').click();
  const plan = page.locator('.stages [data-section="plan"]');
  await expect(plan).toBeFocused();
  await expect.poll(async () => (await top(plan)) - (await bottom(line))).toBeGreaterThanOrEqual(0);
  await expect.poll(async () => (await top(plan)) - (await bottom(line))).toBeLessThanOrEqual(16);
  await expect(line.locator('[data-jump-section="plan"]')).toHaveAttribute("aria-current", "location");

  // a node: picked as in the graph (the address names it), its block under the line
  await jumpNode(page).selectOption("review_guide");
  await expect(page).toHaveURL(/[?&]node=review_guide/);
  const guide = page.locator('.stages [data-node="review_guide"]').first();
  await expect.poll(async () => (await top(guide)) - (await bottom(line))).toBeGreaterThanOrEqual(0);
  await expect.poll(async () => (await top(guide)) - (await bottom(line))).toBeLessThanOrEqual(16);
  await expect(jumpNode(page)).toHaveValue("review_guide");
  // every node of every section is in the picker, under its section
  const groups = await jumpNode(page).locator("optgroup").evaluateAll((els) => els.map((el) => (el as HTMLOptGroupElement).label));
  expect(groups).toHaveLength(5);
  expect(await jumpNode(page).locator("option[value]:not([value=''])").count()).toBeGreaterThanOrEqual(12);

  // the records and the task flow
  await line.getByRole("button", { name: "기록" }).click();
  await expect.poll(async () => (await top(page.locator("#run-records"))) - (await bottom(line))).toBeLessThanOrEqual(16);
  await expect(page.locator("#run-records")).toBeFocused();
  await expect(line.getByRole("button", { name: "기록" })).toHaveAttribute("aria-current", "location");
  // at the end of a long log its filters rest under the line, not behind it
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const filters = page.locator(".event-head");
  await expect.poll(async () => (await top(filters)) - (await bottom(line))).toBeGreaterThanOrEqual(-1);
  await expect.poll(async () => (await top(filters)) - (await bottom(line))).toBeLessThanOrEqual(1);
  await line.getByRole("button", { name: "태스크 흐름" }).click();
  await expect.poll(async () => (await top(page.locator(".timeline").first())) - (await bottom(line))).toBeLessThanOrEqual(16);
  // and back to the graph
  await line.getByRole("button", { name: "그래프" }).click();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(graph).toBeInViewport();

  // nothing of the line is cut, at any width
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    // read once the page has laid itself out at the new width (the graph refits a frame after a resize)
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), { message: `${width}: page overflow` }).toBe(0);
    const cut = await line.evaluate((nav) =>
      // the words only a screen reader reads are hidden on purpose, not cut
      [nav, ...nav.querySelectorAll("*:not(.sr-only)")].filter((el) => {
        const cs = getComputedStyle(el);
        return cs.textOverflow === "ellipsis" || ((cs.overflowX === "hidden" || cs.overflowX === "auto" || cs.overflowX === "scroll") && el.scrollWidth > el.clientWidth + 1);
      }).length,
    );
    expect(cut, `${width}: cut parts of the line`).toBe(0);
    // the header takes more than one line on a narrow window: the run bar and the line stay in sight, not under it
    const seen = (locator: Locator) =>
      locator.evaluate((el) => {
        const r = el.getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + 2, r.top + 2);
        return Boolean(hit && el.contains(hit));
      });
    await expect.poll(() => seen(bar), { message: `${width}: run bar in sight` }).toBe(true);
    await expect.poll(() => seen(line), { message: `${width}: line in sight` }).toBe(true);
    expect(Math.abs((await top(line)) - (await bottom(bar)))).toBeLessThanOrEqual(1);
  }
});

test("open the perception subgraph by pointer or keyboard without selecting its parent", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const drill = page.locator('.react-flow__node[data-id="perceive"]').getByRole("button", { name: "열기" });
  const crumb = page.getByRole("navigation", { name: "그래프 위치" });
  for (const input of ["pointer", "keyboard"]) {
    if (input === "pointer") await drill.click();
    else await drill.press("Enter");
    await expect(crumb).toContainText("서브그래프");
    await expect(page.locator('.react-flow__node[data-id="perceive/ocr"]')).toBeVisible();
    await expect(page).not.toHaveURL(/node=perceive(?:&|$)/);
    await crumb.getByRole("button", { name: "전체 토폴로지" }).click();
  }
  const picker = jumpNode(page);
  await picker.selectOption("perceive/ocr");
  await expect(crumb).toContainText("서브그래프");
  await expect(block(page, "perceive/ocr")).toHaveClass(/is-selected/);
});
