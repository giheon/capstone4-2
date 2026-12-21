import { expect, test, type Page } from "@playwright/test";
import { finishedDemoRun } from "./helpers";

const result = {
  seq: 2, t: 20, kind: "tool.result", agent: "legal_analyst", tool: "search_law", call: "search-1", ok: true,
  summary: "", text: "[규범]\n[law#17] 제17조\n  본문 [law#99]\n[law#2@0] 제2조 첫 단락\n[law#amb] 전체\n[law#amb@0] 첫 단락",
};
const events = [
  { ...result, seq: 1, t: 10, kind: "tool.call", args: "{}" }, result,
  { ...result, seq: 3, t: 30, call: "another", text: "[law#17@0] 다른 호출의 부분 근거\n[law#99] 제99조" },
  { seq: 4, t: 40, kind: "node.start", node: "perceive/detect_track", task: "det" },
  { seq: 5, t: 50, kind: "node.end", node: "perceive/detect_track", task: "det", result: "ok", costUsd: 0, writes: [] },
  { seq: 6, t: 60, kind: "run.end", status: "COMPLETED" },
];
const rank = { id: "rank", kind: "retrieval", title: "검색 순위", call: result.call, message: "", group: "검색" };
const dispatch = (id: string, title: string) => ({ id, kind: "dispatch", title, call: "", message: "", group: "모델 호출", inputToolIds: [result.call] });
const docs = [rank, dispatch("wire", "후속 요청 A"), dispatch("output-only", "후속 요청 B")];
async function setup(page: Page, run: string) {
  await page.route("**/api/config", async (route) => {
    const res = await route.fetch();
    await route.fulfill({ json: { ...(await res.json()), backend: "real" } });
  });
  await page.route("**/api/observability", route => route.fulfill({ json: { targets: {}, inspector: true } }));
  await page.route("**/api/runs/" + run + "/events", route => route.fulfill({
    contentType: "text/event-stream", body: events.map(e => "data: " + JSON.stringify(e) + "\n\n").join(""),
  }));
  const prefix = "**/api/lab/runs/" + run + "/records";
  await page.route(prefix, route => route.fulfill({ json: docs }));
  await page.route(prefix + "/rank", route => route.fulfill({ json: { call: result.call, steps: [], result: ["law::17::0", "law::2::0", "law::amb::0"] } }));
  for (const [id, content] of [["wire", result.text], ["output-only", "다른 자료"]]) {
    await page.route(prefix + "/" + id, route => route.fulfill({ json: {
      attempts: [{ request: { messages: [{ role: "tool", tool_call_id: result.call, content }] }, omissions: [] }],
      output: [{ content: "[law#17] 출력에 등장" }],
    } }));
  }
}

test("rank links resolve only against this call's returned headers, including a real @0", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  await page.goto("/lab/runs/" + run + "?item=r:rank");
  const table = page.getByLabel("검색 순위 표");
  await expect(table.getByRole("button", { name: "law#17", exact: true })).toBeVisible();
  await expect(table.getByRole("button", { name: "law#2@0", exact: true })).toBeVisible();
  await expect(table.getByRole("button", { name: "law#17@0", exact: true })).toHaveCount(0);
  await expect(table.getByRole("row").filter({ hasText: "law::amb::0" }).getByRole("button")).toHaveCount(0);
  await table.getByRole("button", { name: "law#17", exact: true }).click();
  await expect(page.locator(".ri-sheet h2")).toHaveText("law#17");
});

test("evidence distinguishes a body mention from a directly returned document", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  await page.goto("/lab/runs/" + run + "?view=evidence&item=c:law%2399");
  const panel = page.locator(".ri-sheet");
  await expect(panel.getByText("본문에서 참조한 경로", { exact: true })).toBeVisible();
  await expect(panel.getByRole("button", { name: /#2 .*본문 참조/ })).toBeVisible();
  await expect(panel.getByRole("button", { name: /#3 .*직접 반환/ })).toBeVisible();
  await expect(panel.getByRole("button", { name: /#2 .*직접 반환/ })).toHaveCount(0);
});

test("evidence checks subsequent wire inputs without treating model output as input", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  await page.goto("/lab/runs/" + run + "?view=evidence&item=c:law%2317");
  const panel = page.locator(".ri-sheet");
  await expect(panel.getByRole("button", { name: "후속 요청 A", exact: true })).toBeVisible();
  await expect(panel.getByRole("button", { name: "후속 요청 B", exact: true })).toHaveCount(0);
  await page.goto("/lab/runs/" + run + "?view=evidence&item=c:law%23absent");
  await expect(panel.getByText(/SDK 요청 2건/)).toBeVisible();
});

test("typing 145 across delayed frame requests preserves focus and reads the committed frame", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  const queried: number[] = [];
  await page.route("**/api/lab/runs/" + run + "/frame-data?**", async route => {
    const frame = Number(new URL(route.request().url()).searchParams.get("frame"));
    queried.push(frame);
    await new Promise(resolve => setTimeout(resolve, 70));
    await route.fulfill({ json: { frame, pts: frame + 0.25, total: 866, previous: null, next: null,
      source: "perception/tracks.json", video: { width: 10, height: 10 }, boxes: [], tracks: [] } });
  });
  await page.goto("/lab/runs/" + run + "?item=e:4");
  const input = page.getByRole("spinbutton", { name: "원본 프레임" });
  await input.fill("");
  await input.pressSequentially("145", { delay: 120 });
  await expect(input).toHaveValue("145");
  await expect(input).toBeFocused();
  await input.press("Enter");
  await expect(page.locator(".ri-sheet").getByText(/PTS 145.25/)).toBeVisible();
  expect(queried).not.toContain(1);
  expect(queried).not.toContain(14);
});

test("tool detail distinguishes equal returned content from a reused return ID", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  await page.goto("/lab/runs/" + run + "?item=e:2");
  const panel = page.locator(".ri-sheet");
  await expect(panel.getByRole("button", { name: "반환 본문 일치 · 후속 요청 A" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "반환 ID 일치 · 후속 요청 B" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "반환 본문 일치 · 후속 요청 B" })).toHaveCount(0);
});

test("inspect_visual links request groups as stage evidence without assigning a particular call", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  const prefix = "**/api/lab/runs/" + run + "/records";
  const item = { id: "recheck", title: "재확인 요청", kind: "vlm", group: "영상 재확인 001", requestGroup: "analyst/inspect/001", call: "", message: "" };
  await page.route(prefix, route => route.fulfill({ json: [item] }));
  await page.route(prefix + "/recheck", route => route.fulfill({ json: { prompt: "확인용", frames: [] } }));
  await page.route("**/api/runs/" + run + "/events", route => route.fulfill({
    contentType: "text/event-stream",
    body: events.map(e => "data: " + JSON.stringify(e.seq === 4 || e.seq === 5 ? { ...e, node: "legal_analyst/inspect_visual" } : e) + "\n\n").join(""),
  }));
  await page.goto("/lab/runs/" + run + "?item=e:4");
  const panel = page.locator(".ri-sheet");
  await panel.getByRole("button", { name: "같은 단계의 저장 자료" }).click({ timeout: 4000 });
  await panel.getByRole("button", { name: "영상 재확인 001 · 재확인 요청" }).click();
  await expect(panel.getByText(/개별 모델 호출 ID는 미기록/)).toBeVisible();
  await expect(panel.getByText("분석가 첫 입력에서 보기")).toHaveCount(0);
});

test("an earlier Responses API attempt links the same retained request from tool and citation detail", async ({ page, request }) => {
  const run = await finishedDemoRun(request);
  await setup(page, run);
  const wire = dispatch("retry", "Responses API 재전송");
  const unused = { ...dispatch("request-only", "도구 요청만 있는 입력"), inputToolIds: [] };
  const prefix = "**/api/lab/runs/" + run + "/records";
  await page.route(prefix, route => route.fulfill({ json: [rank, wire, unused] }));
  const last = { request: { input: "재시도 입력" }, omissions: [] };
  await page.route(prefix + "/retry", route => route.fulfill({ json: { attempts: [
    { request: { input: [{ type: "function_call_output", call_id: result.call, output: result.text }] }, omissions: [] },
    last,
  ] } }));
  await page.route(prefix + "/request-only", route => route.fulfill({ json: { attempts: [
    { request: { input: [{ type: "function_call", call_id: result.call, name: "search_law", arguments: "{}" }] }, omissions: [] },
  ], output: [{ content: result.text }] } }));
  const sheet = page.locator(".ri-sheet");
  await page.goto("/lab/runs/" + run + "?item=e:2");
  await sheet.getByRole("button", { name: "반환 본문 일치 · " + wire.title }).click();
  await expect(page).toHaveURL(/item=r%3Aretry/);
  await page.goto("/lab/runs/" + run + "?view=evidence&item=c:law%2317");
  await expect(sheet.getByRole("button", { name: unused.title })).toHaveCount(0);
  await sheet.getByRole("button", { name: wire.title, exact: true }).click();
  await expect(page).toHaveURL(/item=r%3Aretry/);
});
