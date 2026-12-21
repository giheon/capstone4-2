import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { finishedDemoRun } from "./helpers";

// Inspector API payloads from the local OpenAI SDK interrupt/resume, overlapping calls
// and empty-stream cases in backend/tests/infra/test_capture_lineage.py.
const captured = JSON.parse(readFileSync(new URL("./fixtures/capture-lineage.json", import.meta.url), "utf8"));
const cases = [
  { id: "resumed", title: "질문 재개 후 호출", data: captured.resumed },
  { id: "parallel", title: "병렬 실행 이후 호출", data: captured.parallel },
  { id: captured.parallel.referencedRecord, title: "참조된 원래 호출", data: captured.source },
  { id: "empty", title: "빈 스트림 호출", data: captured.empty },
];

test("inspect resumed, referenced and empty SDK calls against their saved requests", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await page.route("**/api/config", async route => {
    const res = await route.fetch();
    await route.fulfill({ json: { ...(await res.json()), backend: "real" } });
  });
  await page.route("**/api/observability", route => route.fulfill({ json: { targets: {}, inspector: true } }));
  const prefix = "**/api/lab/runs/" + run + "/records";
  await page.route(prefix, route => route.fulfill({ json: cases.map(c => ({
    id: c.id, title: c.title, kind: "dispatch", group: "모델 호출", message: c.data.message || "", call: "", toolIds: [],
  })) }));
  for (const c of cases) await page.route(prefix + "/" + c.id, route => route.fulfill({ json: c.data }));
  const goto = (id: string) => page.goto("/lab/runs/" + run + "?view=flow&item=r%3A" + id);
  await page.setViewportSize({ width: 1440, height: 1000 });
  const panel = page.locator(".ri-sheet .ri-artifact");
  const shot = async (name: string) => {
    const path = test.info().outputPath(name + ".png");
    await panel.screenshot({ path });
    await test.info().attach(name, { path, contentType: "image/png" });
  };

  await goto("resumed");
  await expect(panel.getByRole("heading", { name: "이번 입력의 변경" })).toBeVisible();
  await expect(panel.getByText("사용자 답변", { exact: true })).toBeVisible();
  await shot("resumed-sdk-delta");
  await goto("parallel");
  await expect.soft(panel.getByRole("heading", { name: "직전 요청 비교 불가" })).toBeVisible();
  await expect(panel.getByText("병렬 호출 후 질문", { exact: true })).toBeVisible();
  await expect(panel.getByRole("heading", { name: "이번 입력의 변경" })).toHaveCount(0);
  await shot("parallel-reference");
  const source = panel.getByRole("link", { name: "입력에서 참조한 호출 보기" });
  await expect(source).toBeVisible();
  await source.click();
  await expect(page.locator(".ri-sheet h2")).toHaveText("참조된 원래 호출");
  await expect(panel.getByRole("heading", { name: "최초 입력" })).toBeVisible();
  await expect(panel.getByText("병렬 호출 후 질문", { exact: true })).toHaveCount(0);
  const raw = panel.locator(".ri-reader").filter({ has: page.getByRole("button", { name: "전체 요청 · 전송 JSON", exact: true }) });
  await raw.getByRole("button", { name: "전체 요청 · 전송 JSON", exact: true }).click();
  await raw.getByRole("button", { name: "원문", exact: true }).click();
  expect(JSON.parse(await raw.locator("pre").innerText())).toEqual(captured.source.attempts[0].request);
  await goto("empty");
  await expect(panel).toContainText("호출 실패 · ValueError");
  await expect(panel).not.toContainText("미완료");
  await shot("empty-stream-error");
});

test("the operator can inspect each changed tool return and the unarchived structured cost", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  const cost = { ...captured.cost, seq: captured.toolEvents.length + 1, t: 10 };
  const events = [...captured.toolEvents, cost, { seq: cost.seq + 1, t: 11, kind: "run.end", status: "COMPLETED" }];
  await page.route("**/api/runs/" + run + "/events", route => route.fulfill({
    contentType: "text/event-stream",
    body: events.map(e => "data: " + JSON.stringify(e) + "\n\n").join(""),
  }));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/lab/runs/" + run + "?view=flow&item=e:1");
  const sheet = page.locator(".ri-sheet");
  const returns = sheet.locator("section").filter({ has: page.getByRole("heading", { name: "반환 결과", exact: true }) });
  await expect(returns.getByText("첫 검색 실패", { exact: true }).first()).toBeVisible();
  await expect(returns.getByText("다시 검색한 결과", { exact: true }).first()).toBeVisible();
  await expect(returns.getByText("검증에서 차단", { exact: true }).first()).toBeVisible();
  await expect(sheet.getByRole("heading", { name: "반환 결과" })).toHaveCount(3);
  await sheet.screenshot({ path: test.info().outputPath("same-id-tool-results.png") });
  await page.goto("/lab/runs/" + run + "?view=flow&item=e:" + cost.seq);
  const numbers = sheet.locator(".ri-numbers");
  await expect(numbers.locator("div").filter({ hasText: "입력 토큰" }).locator("dd")).toHaveText(String(cost.tokensIn));
  await expect(numbers.locator("div").filter({ hasText: "출력 토큰" }).locator("dd")).toHaveText(String(cost.tokensOut));
  await expect(numbers.locator("div").filter({ hasText: "비용" }).locator("dd")).toBeVisible();
  await expect(sheet.getByRole("button", { name: "전체 요청 · 전송 JSON" })).toHaveCount(0);
  await sheet.screenshot({ path: test.info().outputPath("structured-cost-off.png") });
});
