import { expect, test } from "@playwright/test";
import { finishedDemoRun } from "./helpers";
import { entries } from "../src/lab/inspector/data";
import type { GraphSpec, RunEvent } from "../src/api/contract";

test("duplicate results remain readable; ambiguous request IDs never manufacture a pair", () => {
  const graph: GraphSpec = { graph: "test", version: "1", nodes: [], edges: [] };
  const call: RunEvent = { seq: 1, t: 10, kind: "tool.call", agent: "analyst", tool: "search", call: "a", args: "{}" };
  const result: RunEvent = {
    seq: 2,
    t: 20,
    kind: "tool.result",
    agent: "analyst",
    tool: "search",
    call: "a",
    summary: "요약",
    ok: true,
  };
  expect(entries([call, result, { ...result, seq: 3 }], graph)[0].events.map((e) => e.seq)).toEqual([1, 2, 3]);
  expect(entries([call, { ...call, seq: 2 }, { ...result, seq: 3 }], graph).map((r) => r.events.length)).toEqual([1, 1, 1]);
});

test("an event link survives refresh; search, source reading and replay use the same run", async ({ page, request }) => {
  const id = await finishedDemoRun(request);
  await page.goto("/lab/runs/" + id);
  await expect(page.getByRole("heading", { name: "실행 개요" })).toBeVisible();
  await page.getByRole("searchbox", { name: "실행 전체 검색" }).fill("search_law");
  const results = page.locator(".ri-list .ri-item").filter({ has: page.getByText("search_law", { exact: true }) });
  await results.first().click();
  await expect(page).toHaveURL(/item=e%3A/);
  expect(page.url()).not.toContain("search_law");
  const url = page.url();
  await page.reload();
  await expect(page.locator(".ri-sheet h2")).toBeVisible();
  expect(page.url()).toBe(url);
  const expand = page.getByRole("button", { name: "이벤트 원문 확대" });
  await expand.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByLabel("원문에서 찾기").fill("kind");
  await expect(page.locator("dialog mark").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(expand).toBeFocused();
  await page.getByRole("radio", { name: "재생" }).check();
  await page.getByRole("slider", { name: "이벤트 위치" }).fill("1");
  await expect(page.getByText("현재 위치에서 열람할 수 없는 기록입니다.")).toBeVisible();
  await page.getByRole("link", { name: "전체 기록", exact: true }).click();
  await expect(page.locator("#stages-title")).toBeVisible();
  await expect(page.getByRole("slider", { name: "이벤트 위치" })).toHaveValue("1");
  await page.getByRole("link", { name: "실행 분석", exact: true }).click();
  await expect(page.getByRole("slider", { name: "이벤트 위치" })).toHaveValue("1");
});

test("the workspace supports keyboard resizing and phone navigation", async ({ page, request }) => {
  await page.goto("/lab/runs/" + (await finishedDemoRun(request)));
  const splitter = page.getByRole("separator", { name: "탐색 패널 너비" });
  await splitter.focus();
  const before = Number(await splitter.getAttribute("aria-valuenow"));
  await page.keyboard.press("ArrowRight");
  await expect(splitter).toHaveAttribute("aria-valuenow", String(before + 2));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("searchbox").fill("search_law");
  await page.locator(".ri-list .ri-item").first().click();
  await expect(page.locator(".ri-nav")).toBeHidden();
  await expect(page.locator(".ri-sheet h2")).toBeVisible();
  await page.locator(".ri-back").click();
  await expect(page.getByRole("searchbox")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

for (const width of [390, 1440]) {
  test(`keyboard focus follows call navigation and returns to its row at ${width}px`, async ({ page, request }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/lab/runs/" + (await finishedDemoRun(request)));
    const nav = page.getByRole("complementary", { name: "실행 탐색" });
    const detail = page.getByRole("region", { name: "선택 상세" });
    const back = detail.getByRole("button", { name: "실행 개요" });
    await nav.getByRole("button", { name: "다음 호출" }).press("Enter");
    await expect(back).toBeVisible();
    const firstItem = new URL(page.url()).searchParams.get("item");
    expect(firstItem).toMatch(/^e:\d+$/);
    await back.press("Enter");
    // The desktop tree stays visible during navigation. Reopen the row only after the overview has rendered.
    await expect(back).toBeHidden();
    const row = nav.locator(`[data-seq="${firstItem!.slice(2)}"]`);
    await row.press("Enter");
    await expect(page).toHaveURL((url) => url.searchParams.get("item") === firstItem);
    const firstCall = page.url();
    const next = detail.getByRole("button", { name: "다음 호출" });
    await next.press("Enter");
    await expect(page).not.toHaveURL(firstCall);
    await expect(next).toBeFocused();
    const secondCall = page.url();
    await back.press("Enter");
    await expect(row).toBeFocused();
    await page.goBack();
    await expect(page).toHaveURL(secondCall);
    await page.goBack();
    await expect(page).toHaveURL(firstCall);
  });
}

test("agent operation summaries stay readable beside the navigation arrow", async ({ page, request }) => {
  await page.goto("/lab/runs/" + (await finishedDemoRun(request)));
  await page.getByRole("searchbox", { name: "실행 전체 검색" }).fill("Legal Analyst");
  await page.locator(".ri-list .ri-item").filter({ has: page.getByText("Legal Analyst", { exact: true }) }).first().click();
  const row = page.locator(".ri-sheet .ri-operations button").filter({ has: page.locator("small") }).first();
  await expect(row).toBeVisible();
  for (const width of [1512, 390]) {
    await page.setViewportSize({ width, height: 857 });
    const geometry = await row.evaluate((button) => {
      const summary = button.querySelector("small")!.getBoundingClientRect();
      const arrow = button.lastElementChild!.getBoundingClientRect();
      return { textWidth: summary.width, gap: arrow.left - summary.right, endGap: button.getBoundingClientRect().right - arrow.right };
    });
    expect(geometry.textWidth).toBeGreaterThan(30);
    expect(geometry.gap).toBeGreaterThan(0);
    expect(geometry.endGap).toBeLessThan(12);
  }
});

test("local SDK record shows only changed messages until the complete wire request is opened", async ({ page, request }) => {
  const { readFileSync } = await import("node:fs");
  const recorded = JSON.parse(readFileSync("../docs/history/design/49-records/loopback-request.json", "utf8"));
  const run = await finishedDemoRun(request);
  const item = {
    id: "test-loopback",
    kind: "dispatch",
    title: "SDK 루프백 기록",
    group: "모델 호출",
    message: recorded.message,
    call: "",
    toolIds: [],
  };
  await page.route("**/api/config", async (route) => {
    const res = await route.fetch();
    await route.fulfill({ json: { ...(await res.json()), backend: "real" } });
  });
  await page.route("**/api/observability", (route) => route.fulfill({ json: { targets: {}, inspector: true } }));
  await page.route("**/api/lab/runs/" + run + "/records", (route) => route.fulfill({ json: [item] }));
  await page.route("**/api/lab/runs/" + run + "/records/test-loopback", (route) => route.fulfill({ json: recorded }));
  await page.goto("/lab/runs/" + run + "?view=flow&item=r%3Atest-loopback");
  await page.setViewportSize({ width: 1440, height: 1100 });
  const panel = page.locator(".ri-sheet .ri-artifact");
  await expect(panel.getByRole("heading", { name: "이번 입력의 변경" })).toBeVisible();
  await expect(panel.getByText("lookup", { exact: true })).toBeVisible();
  await expect(panel.getByText("검색 결과", { exact: true })).toBeVisible();
  await expect(panel.getByText("확인", { exact: true })).toBeVisible();
  await expect(panel.getByRole("heading", { name: "모델 출력" })).toBeVisible();
  await expect(panel.getByText("운영 지침", { exact: true })).toHaveCount(0);
  const screenshot = test.info().outputPath("loopback-input-delta.png");
  await panel.screenshot({ path: screenshot });
  await test.info().attach("loopback-input-delta", { path: screenshot, contentType: "image/png" });
  await panel.getByRole("button", { name: "전체 요청 · 전송 JSON", exact: true }).click();
  const reader = panel
    .locator(".ri-reader")
    .filter({ has: page.getByRole("button", { name: "전체 요청 · 전송 JSON", exact: true }) });
  await reader.getByRole("button", { name: "원문", exact: true }).click();
  expect(JSON.parse(await reader.locator("pre").innerText())).toEqual(recorded.attempts[0].request);
});

test("a pending review and replayed review show only the outcome known at that time", async ({ page, request }) => {
  const id = await finishedDemoRun(request);
  const detail = await (await request.get("/api/cases/" + id)).json();
  detail.status = "AWAITING_REVIEW";
  detail.plan.version = 37;
  detail.plan.decisions = detail.plan.decisions.map((d: object) => ({ ...d, source: "planner", edited: false }));
  await page.route("**/api/cases/" + id, (route) => route.fulfill({ json: detail }));
  const events = [
    { seq: 1, t: 1, kind: "node.start", node: "await_review", task: "review" },
    { seq: 2, t: 2, kind: "interrupt", node: "await_review", id: "w", payload: "review", summary: "결정 검토" },
    { seq: 3, t: 3, kind: "run.status", status: "AWAITING_REVIEW" },
  ];
  await page.route("**/api/runs/" + id + "/events", (route) => route.fulfill({
    contentType: "text/event-stream", body: events.map((e) => "data: " + JSON.stringify(e) + "\n\n").join(""),
  }));
  await page.goto("/lab/runs/" + id + "?item=e:1");
  const panel = page.locator(".ri-sheet");
  await expect.soft(panel).toContainText("검토 응답을 기다리고 있습니다");
  await expect.soft(panel).not.toContainText("그대로 넘겼습니다");
  await page.getByRole("link", { name: "전체 기록", exact: true }).click();
  await page.getByRole("radio", { name: "재생" }).check();
  await page.getByRole("slider", { name: "이벤트 위치" }).fill("2");
  await expect(page.locator(".stages")).not.toContainText("v37");
});
