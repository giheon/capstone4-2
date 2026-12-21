import { type APIRequestContext, type Locator, type Page, expect, test } from "@playwright/test";
import { clickNode, finishedDemoRun, serviceDefault } from "./helpers";

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

/** a demo run that is over: its record no longer moves, whatever the other tests start meanwhile */
async function finishedDemo(request: APIRequestContext): Promise<string> {
  const runs = (await (await request.get("/api/lab/runs")).json()) as { id: string; status: string; live: boolean }[];
  const demo = runs.find((r) => r.id.startsWith("demo_") && r.status === "COMPLETED" && !r.live);
  expect(demo).toBeTruthy();
  return demo!.id;
}

async function openFinishedDemo(page: Page, request: APIRequestContext): Promise<void> {
  await page.goto(`/lab/runs/${await finishedDemo(request)}?view=records`);
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toBeVisible();
}

const seqs = (rows: Locator) => rows.evaluateAll((els) => els.map((el) => Number((el as HTMLElement).dataset.seq)));

test("the recorded demo shows the topology, agent memory and replay", async ({ page, request }) => {
  // the demo the mock recorded when it started: a demo another test started may still be running
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  const model = page.locator('.react-flow__node[data-id="legal_analyst/model"]');
  await expect(model).toBeVisible();
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toBeVisible();

  // picking a node inside the agent goes to the agent's block, where its conversation is
  await model.click();
  await expect(page).toHaveURL(/[?&]node=legal_analyst%2Fmodel/);
  const agent = page.locator('.stages [data-node="legal_analyst"]');
  await expect(agent.locator(".conv-item").first()).toBeVisible();
  await expect(agent.locator('[data-node="legal_analyst/model"]').first()).toBeInViewport();

  await page.getByText("재생", { exact: true }).click();
  const slider = page.getByLabel("이벤트 위치");
  await expect(slider).toBeVisible();
  await slider.fill("40");
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toHaveCount(0);
});

test("a live demo run lights nodes up as it progresses", async ({ page }) => {
  await page.goto("/lab/runs");
  await page.getByRole("button", { name: "데모 실행 시작" }).click();
  await expect(page).toHaveURL(/\/lab\/runs\/demo_/);
  await page.getByRole("link", {name:"전체 기록",exact:true}).click();
  await expect(page.locator('.react-flow__node[data-id="ingest"] .st-done')).toBeVisible({ timeout: 30_000 });
  await expect(
    page.locator('.react-flow__node[data-id="legal_analyst/model"] .st-running, .react-flow__node[data-id="legal_analyst/model"] .st-done'),
  ).toBeVisible({ timeout: 60_000 });
  await expect(page.locator(".tl-bar").first()).toBeVisible();
});

const labNav = (page: Page) => page.getByRole("navigation", { name: "실험실 메뉴" });

test("the Lab opens on the run list, under one menu entry", async ({ page }) => {
  await page.goto("/lab");
  await expect(page).toHaveURL(/\/lab\/runs$/);
  await expect(page.getByRole("heading", { name: "실행", level: 1 })).toBeVisible();
  // runs and their topology are one entry: there is no separate topology or run-history menu
  await expect(labNav(page).getByRole("link")).toHaveText(["실행", "실험", "데이터셋 · 평가기", "프로필", "모델 후보"]);
  await expect(labNav(page).getByRole("link", { name: "실행", exact: true })).toHaveAttribute("aria-current", "page");
  // Experiment setup remains available from the Lab menu.
  await expect(labNav(page).getByRole("link", { name: "실험", exact: true })).toHaveAttribute("href", "/lab/experiments");
  // the one place a demo run starts
  await expect(page.getByRole("button", { name: /데모 실행/ })).toHaveCount(1);
  // policy F1 exists only on the mock's example summaries: the table of runs has no column for it
  const tables = page.locator(".runs-table");
  await expect(tables.first().locator("tbody tr").first()).toBeVisible();
  await expect(tables.first().locator("thead")).not.toContainText("정책 F1");
  await expect(tables.last().locator("thead")).toContainText("정책 F1");
  await expect(tables.last().locator("tr.run-row")).toHaveCount(0);

  // the brand and the service's way into the Lab land on the same list
  await page.goto("/lab/profiles");
  await page.getByRole("link", { name: "PrivFrame 실험실" }).click();
  await expect(page).toHaveURL(/\/lab\/runs$/);
  await page.goto("/");
  await page.getByRole("navigation", { name: "영역" }).getByRole("link", { name: "실험실" }).click();
  await expect(page).toHaveURL(/\/lab\/runs$/);
});

test("a run opens from the list into its topology, and the bar leads back to the list", async ({ page, request }) => {
  const id = await finishedDemo(request);
  await page.goto("/lab/runs");
  // the run's own row: rows of runs that continued from it name it too (section experiments)
  const own = () => page.locator("tr.run-row", { has: page.locator(`a.run-link[href="/lab/runs/${id}"]`) });
  const row = own();
  // the title is the row's one link to the run, and a click anywhere else in the row follows it
  await expect(row.locator(`a[href="/lab/runs/${id}"]`)).toHaveCount(1);
  await row.locator("td.num").first().click();
  await expect(page).toHaveURL(new RegExp(`/lab/runs/${id}$`));
  await expect(page.getByRole("heading", { name: "실행 개요" })).toBeVisible();
  await expect(labNav(page).getByRole("link", { name: "실행", exact: true })).toHaveAttribute("aria-current", "page");

  // the bar names the run it shows; choosing another run and starting one happen in the list
  const bar = page.locator(".runbar");
  await expect(bar.getByRole("heading", { level: 1 })).toContainText("카페 인터뷰");
  await expect(bar.locator(".runbar-id")).toHaveText(id);
  await expect(bar.locator("select")).toHaveCount(0);
  await expect(bar.getByRole("button", { name: /데모 실행/ })).toHaveCount(0);
  await expect(bar.locator(".run-status")).toContainText("완료");
  // a run that answered itself has no service screen
  await expect(bar.getByRole("link", { name: /서비스 화면/ })).toHaveCount(0);

  await bar.getByRole("link", { name: "실행 목록" }).click();
  await expect(page).toHaveURL(/\/lab\/runs$/);
  await expect(own()).toBeVisible();
  // the row's own links go where they say, not to the topology
  await own().locator("td.runs-profile a").click();
  await expect(page).toHaveURL(/\/lab\/profiles\//);
});

test("a run id the server does not have says so and leads back to the list", async ({ page }) => {
  await page.goto("/lab/runs/demo_missing0");
  await expect(page.getByText("이 실행을 찾을 수 없습니다")).toBeVisible();
  await expect(page.locator(".empty-state")).toContainText("demo_missing0");
  await expect(page.locator(".runbar")).toHaveCount(0);
  await page.getByRole("link", { name: "실행 목록으로" }).click();
  await expect(page).toHaveURL(/\/lab\/runs$/);
  await expect(page.getByRole("heading", { name: "실행", level: 1 })).toBeVisible();
});

test("a run that waits for a person is marked in the list and answered through the service screen", async ({ page, request }) => {
  // a service case answers nothing by itself: it stops at the first thing it needs a person for
  const created = await request.post("/api/cases", {
    data: { filename: "cafe.mp4", sizeBytes: 1000, sample: true },
  });
  const id = ((await created.json()) as { id: string }).id;
  await expect
    .poll(async () => ((await (await request.get("/api/lab/runs")).json()) as { id: string; waitingFor?: string }[]).find((r) => r.id === id)?.waitingFor, { timeout: 30_000 })
    .toBe("identity");

  await page.goto("/lab/runs");
  const row = page.locator("tr.run-row", { hasText: id });
  await expect(row).toHaveClass(/is-waiting/);
  await expect(row.locator(".status-text.is-waiting")).toHaveText("대상 확인 필요");
  // runs that answer themselves are never counted as waiting, whatever status they pass through
  await page.getByLabel("응답 대기만").check();
  await expect(row).toBeVisible();
  await expect(page.locator("tr.run-row:not(.is-waiting)")).toHaveCount(0);

  await row.getByRole("link").first().click();
  await expect(page).toHaveURL(new RegExp(`/lab/runs/${id}$`));
  const answer = page.locator(".runbar-actions").getByRole("link");
  await expect(answer).toHaveText("서비스 화면에서 대상 확인");
  await expect(answer).toHaveClass(/btn-primary/);
  await answer.click();
  await expect(page).toHaveURL(new RegExp(`/cases/${id}$`));
  await expect(page.getByRole("heading", { name: /같은 사람인가요/ })).toBeVisible();
});

test("checkpoints are read-only: continuing with other parts belongs to section experiments", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const records = page.locator(".run-records");
  await records.getByRole("tab", { name: /체크포인트/ }).click();
  const panel = records.locator(".checkpoints");
  await expect(panel.locator(".ckpt").first()).toBeVisible();
  await expect(panel.getByRole("button")).toHaveCount(0);
  await expect(panel.locator("form, select")).toHaveCount(0);
  // where running on from a checkpoint is done is said once, in the help of the records
  await records.getByRole("button", { name: "기록 읽는 법" }).click();
  await expect(records.getByRole("link", { name: "구간 실험" })).toHaveAttribute("href", "/lab/experiments");
});

test("LLMOps pages render their data", async ({ page }) => {
  // section experiments are the experiments page (tests/stage-experiments.spec.ts); the whole-pipeline
  // evaluation experiments of the later milestone are one link away on the mock
  await page.goto("/lab/experiments");
  await expect(page.getByRole("heading", { name: "실험", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "평가 실험 열기" }).click();
  await page.getByRole("link", { name: "베이스라인 비교" }).click();
  await expect(page).toHaveURL(/\/lab\/experiments\/pipeline\/exp-/);
  await expect(page.getByRole("heading", { name: "베이스라인 비교" })).toBeVisible();
  await expect(page.locator(".heat-cell")).toHaveCount(65);
  await page.goto("/lab/datasets");
  await expect(page.getByRole("heading", { name: /^평가기 \d+$/ })).toBeVisible();
  // only what scores runs is listed: nothing planned, nothing hard-coded
  await expect(page.getByRole("heading", { name: /계획된 평가기|평가 데이터셋/ })).toHaveCount(0);
  await page.goto("/lab/profiles");
  await expect(page.getByText(/차이 \d+ · 같음 \d+/).last()).toBeVisible();
  await expect(page.getByRole("link", { name: /baseline-v2/ }).first()).toBeVisible();
});

test("a profile assembled from catalog parts runs with those parts", async ({ page }) => {
  await page.goto("/lab/profiles/new?base=baseline-v2");
  const id = page.getByRole("textbox", { name: "ID", exact: true });
  await id.fill("mini-analyst");
  await page.locator("#slot-llm-analyst").selectOption("gpt-5.4-mini");
  await expect(page.locator(".slot-field.is-changed")).toHaveCount(1);
  await expect(page.locator(".summary-cost")).toContainText("$");
  await page.getByRole("button", { name: "저장하고 실행" }).click();
  await expect(page).toHaveURL(/\/lab\/runs\/demo_/);
  await page.getByRole("link", {name:"전체 기록",exact:true}).click();
  await expect(page.locator(".summary .sum-profile")).toHaveText("mini-analyst");
  await expect(page.locator('.react-flow__node[data-id="legal_analyst/model"]')).toContainText("GPT-5.4 mini", { timeout: 30_000 });

  await page.goto("/lab/profiles/mini-analyst");
  await expect(page.getByRole("heading", { name: "mini-analyst" })).toBeVisible();
  await expect(page.locator(".parts-table tr.is-diff")).toHaveCount(1);
});

test("a candidate added in the Lab is offered in the profile editor", async ({ page }) => {
  await page.goto("/lab/catalog");
  await expect(page.getByText(/backend\/src\/privframe\/core\/video\/vlm\/linked\.py/).first()).toBeVisible(); // two candidates live in this file: linked-v2 and independent-v2
  const card = page.locator(".slot-card", { has: page.getByRole("heading", { name: "임베딩", exact: true }) });
  await card.getByRole("button", { name: "후보 추가" }).click();
  await card.getByLabel("Hugging Face 저장소").fill("kakaocorp/kanana-2-3b-embedding");
  await card.getByLabel("화면 이름").fill("Kanana-2 3B 임베딩");
  await card.getByLabel("라이선스").fill("Kanana Open License");
  await card.getByRole("button", { name: "카탈로그에 추가" }).click();
  await expect(card.getByRole("status")).toContainText("추가했습니다");
  await expect(card.locator("tbody")).toContainText("실험실 추가");

  await page.goto("/lab/profiles/new");
  await expect(page.locator("#slot-rag-embedding option", { hasText: "Kanana-2 3B 임베딩" })).toHaveCount(1);
});

test("an experiment scores profiles against the gold plan", async ({ page, request }) => {
  const denied = await request.post("/api/lab/profiles/budget-saver/promote", { data: { target: "default" } });
  expect(denied.status()).toBe(409);

  // the link of a profile page opens the form with the profile chosen
  await page.goto("/lab/experiments/pipeline?profiles=budget-saver");
  await page.getByRole("button", { name: /실험 시작 · 실행/ }).click();
  await expect(page).toHaveURL(/\/lab\/experiments\/pipeline\/exp-/);
  const gate = page.locator(".gate-matrix");
  await expect(gate.getByRole("columnheader", { name: `${serviceDefault} 기준` })).toBeVisible();
  await expect(gate.locator(".gate-total")).toContainText("미달");
  await expect(page.getByRole("table").filter({ hasText: "원인" })).toContainText("명찰");
  await page.locator("main").getByRole("link", { name: "실행 상세" }).first().click();
  await expect(page).toHaveURL(/\/lab\/runs\/exp_/);
  await page.getByRole("link", {name:"전체 기록",exact:true}).click();
  await expect(page.locator('.react-flow__node[data-id="report"] .st-done')).toBeVisible();
});

test("the records read oldest first, top to bottom", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const records = page.locator(".run-records");
  const ascending = (list: number[]) => expect(list).toEqual([...list].sort((a, b) => a - b));

  // event log (the list the records open on): a finished run is listed from its first event to its end
  const rows = records.locator(".event-row");
  await expect(rows.first()).toContainText("run.start");
  await expect(rows.last()).toContainText("run.end");
  const eventSeqs = await seqs(rows);
  expect(eventSeqs[0]).toBe(1);
  expect(eventSeqs.length).toBeGreaterThan(300);
  ascending(eventSeqs);

  // state channels: in the order of their latest write
  await records.getByRole("tab", { name: /상태/ }).click();
  const channels = records.locator(".state-table tbody tr[data-channel]");
  await expect(channels.first()).toHaveAttribute("data-channel", "video");
  await expect(channels.last()).toHaveAttribute("data-channel", "report");
  const channelSeqs = await seqs(channels);
  expect(channelSeqs.length).toBeGreaterThan(5);
  ascending(channelSeqs);
  // a channel opens to its versions
  await channels.first().getByRole("button").click();
  await expect(records.locator(".state-history")).toHaveCount(1);

  await records.getByRole("tab", { name: /체크포인트/ }).click();
  const checkpoints = records.locator(".ckpt");
  await expect(checkpoints.first().locator(".ckpt-step")).toHaveText("1");
  ascending(await seqs(checkpoints));

  // an agent's conversation: the system prompt first, in the order things were said
  const messages = page.locator('.stages [data-node="legal_analyst"] .conv-item');
  await expect(messages.first()).toHaveClass(/role-system/);
  ascending(await seqs(messages));
});

test("a selected node's records are marked in every list, by a tint and heavier text", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const records = page.locator(".run-records");
  const rows = records.locator(".event-row");
  await expect(rows.first()).toContainText("run.start");
  await expect(records.locator("[data-hit]")).toHaveCount(0);

  await clickNode(page, "plan");
  await expect(records.locator(".rec-note")).toHaveText(/계획 수립 노드 이벤트 \d+건/);

  // marked: every record of plan, and nothing else
  const marks = await rows.evaluateAll((els) =>
    els.map((el) => ({
      kind: el.querySelector(".ev-kind")?.textContent ?? "",
      text: el.querySelector(".ev-text")?.textContent ?? "",
      hit: el.classList.contains("is-hit"),
    })),
  );
  const starts = marks.filter((m) => m.kind === "node.start");
  expect(starts.length).toBeGreaterThan(20);
  for (const m of starts) expect(m.hit, `node.start ${m.text}`).toBe(m.text === "plan");
  for (const m of marks.filter((m) => m.kind === "state")) expect(m.hit, `state ${m.text}`).toBe(/← plan:/.test(m.text));
  for (const m of marks.filter((m) => ["run.start", "run.status", "activity", "run.end"].includes(m.kind))) expect(m.hit, m.kind).toBe(false);
  for (const m of marks.filter((m) => m.hit)) expect(m.text).toContain("plan");
  // not by colour alone, and not by a bar at the row's side: a tint over the row and heavier text
  const hit = records.locator(".event-row.is-hit").first();
  expect(await hit.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe("rgba(0, 0, 0, 0)");
  expect(await hit.evaluate((el) => getComputedStyle(el).borderLeftWidth)).toBe("0px");
  expect(await hit.evaluate((el) => getComputedStyle(el, "::before").content)).toBe("none");
  expect(Number(await hit.locator(".ev-kind").evaluate((el) => getComputedStyle(el).fontWeight))).toBeGreaterThanOrEqual(700);

  // only the node's events: the node's "이벤트" opens the log on them, and the box takes that back
  await page.locator('.stages [data-node="plan"] .nb-events').click();
  await expect(records).toBeInViewport();
  await expect(records.getByLabel("선택한 노드만")).toBeChecked();
  const scoped = await rows.count();
  expect(scoped).toBeGreaterThan(3);
  expect(scoped).toBeLessThan(20);
  for (const text of await rows.locator(".ev-text").allTextContents()) expect(text).toContain("plan");
  await records.getByLabel("선택한 노드만").uncheck();
  await expect(rows.first()).toContainText("run.start");

  // a failure's reason is an activity: the log can be narrowed to what the run said
  await records.getByRole("radiogroup", { name: "이벤트 종류" }).getByText("활동", { exact: true }).click();
  for (const kind of await rows.locator(".ev-kind").allTextContents()) expect(["activity", "run.start", "run.status", "run.end"]).toContain(kind);
  await records.getByRole("radiogroup", { name: "이벤트 종류" }).getByText("전체", { exact: true }).click();

  // the other lists follow the same selection
  await records.getByRole("tab", { name: /상태/ }).click();
  await expect(records.locator('tr[data-channel="plan"]')).toHaveClass(/is-hit/);
  await expect(records.locator('tr[data-channel="video"]')).not.toHaveClass(/is-hit/);
  await expect(records.locator(".state-table tr.is-hit")).toHaveCount(1);
  // what the node reads is marked too, more lightly, and both say so in a word
  await expect(records.locator('tr[data-channel="requirements"]')).toHaveClass(/is-read/);
  await expect(records.locator('tr[data-channel="requirements"] .channel-tag')).toHaveText("읽음");
  expect(await records.locator('tr[data-channel="plan"] th').evaluate((el) => getComputedStyle(el).borderLeftWidth)).toBe("0px");
  await records.getByRole("tab", { name: /체크포인트/ }).click();
  await expect(records.locator(".ckpt.is-hit")).toHaveCount(1);
  await expect(records.locator(".ckpt.is-hit .ckpt-next")).toHaveText("plan");

  // a node holds what is inside it: the agent's records include its model turns and tool calls
  await records.getByRole("tab", { name: /이벤트/ }).click();
  await clickNode(page, "legal_analyst", { x: 40, y: 8 });
  await expect(records.locator(".rec-note")).toHaveText(/Legal Analyst 노드 이벤트 \d+건/);
  const agentStarts = await records
    .locator(".event-row.ev-node-start")
    .evaluateAll((els) => els.map((el) => ({ text: el.querySelector(".ev-text")?.textContent ?? "", hit: el.classList.contains("is-hit") })));
  expect(agentStarts.filter((m) => m.hit).length).toBeGreaterThan(10);
  for (const m of agentStarts) expect(m.hit, `node.start ${m.text}`).toBe(m.text === "legal_analyst" || m.text.startsWith("legal_analyst/"));

  // a list with nothing from the node says so
  await clickNode(page, "legal_analyst/checklist");
  await records.getByRole("tab", { name: /체크포인트/ }).click();
  await expect(records.locator(".rec-note")).toHaveText("checklist 노드 직전에 저장된 체크포인트는 없습니다.");
  await expect(records.locator("[data-hit]")).toHaveCount(0);

  // clearing the selection clears the marks
  await records.getByRole("tab", { name: /이벤트/ }).click();
  await expect(records.locator(".event-row.is-hit").first()).toBeAttached();
  await page.keyboard.press("Escape");
  await expect(records.locator("[data-hit]")).toHaveCount(0);
  await expect(records.locator(".rec-note")).toHaveCount(0);
});

test("in a replay the records end at the cursor", async ({ page, request }) => {
  await openFinishedDemo(page, request);
  const records = page.locator(".run-records");
  const rows = records.locator(".event-row");
  await expect(rows.last()).toContainText("run.end");
  await page.getByText("재생", { exact: true }).click();
  const slider = page.getByLabel("이벤트 위치");
  for (const cursor of ["120", "200"]) {
    await slider.fill(cursor);
    await expect(rows.last()).toHaveAttribute("data-seq", cursor);
    await expect(rows.first()).toHaveAttribute("data-seq", "1");
  }
  await expect(records.getByRole("tab", { name: /이벤트/ })).toContainText("200");
});
