// Read-only browser acceptance against retained runs. Run with node scripts/verify-inspector.mjs from frontend/.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const repo = path.resolve(".."),
  out = process.env.PRIVFRAME_INSPECTOR_OUTPUT ?? path.resolve(repo, "docs/history/design/48-records/hierarchy");
fs.mkdirSync(out, { recursive: true });
const origin = process.env.PRIVFRAME_INSPECTOR_ORIGIN ?? "http://localhost:8047";
const credentialFile = path.join(repo, "data/observability/deployment/team.password");
const password = process.env.PRIVFRAME_INSPECTOR_PASSWORD ?? fs.readFileSync(credentialFile, "utf8").trim();
const id = "eval_1211170029_ba15",
  base = origin + "/lab/runs/" + id;
const events = fs
  .readFileSync(path.join(repo, "data/cases", id, "events.jsonl"), "utf8")
  .trim()
  .split("\n")
  .map((l) => JSON.parse(l));
const ranks = fs
  .readFileSync(path.join(repo, "data/cases", id, "analyst/retrieval-trace.jsonl"), "utf8")
  .trim()
  .split("\n")
  .map((l) => JSON.parse(l));
const result = { caseId: id, measure: "로컬 저장 기록 재생", viewports: [], tasks: {}, durations: [] };
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, httpCredentials: { username: "team", password } });
const p = await ctx.newPage();
p.setDefaultTimeout(15000);
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
async function shot(name) {
  await p.screenshot({ path: path.join(out, name + ".png") });
}
async function open(url) {
  await p.goto(url, { waitUntil: "domcontentloaded" });
}
async function heading(text) {
  await p.locator(".ri-sheet").getByRole("heading", { name: text, exact: true }).first().waitFor();
}
try {
  await open(base + "?view=records");
  await p.locator(".event-row").first().waitFor();
  result.beforeHeight = await p.evaluate(() => document.documentElement.scrollHeight);
  const disk = JSON.parse(fs.readFileSync(path.join(repo, "data/cases", id, "analyst/first-model-input.json"), "utf8"));
  result.before = await p.evaluate(
    (human) => ({
      fullFirstMessageAvailable: document.querySelector("main")?.textContent.includes(human),
      recordsHeadingOffset: Math.round(document.querySelector("#run-records-title").getBoundingClientRect().top + scrollY),
    }),
    disk.human_text,
  );
  result.eventCount = events.length;
  await shot("before");
  await p.getByRole("link", { name: "실행 분석", exact: true }).click();
  await heading("실행 개요");
  await p.getByRole("button", { name: "저장 원문 탐색", exact: true }).waitFor();
  result.metrics = await p.locator(".ri-stats>div").allTextContents();
  assert(
    result.metrics.some((s) =>
      s.includes(events.filter((e) => e.kind === "llm").length + " / " + events.filter((e) => e.kind === "tool.call").length),
    ),
  );
  await shot("overview");
  for (const width of [1440, 1280, 1024, 768, 390]) {
    await p.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const sizes = await p.evaluate(() => ({
      width: innerWidth,
      content: document.documentElement.scrollWidth,
      height: document.documentElement.scrollHeight,
    }));
    const axe = await new AxeBuilder({ page: p }).analyze();
    result.viewports.push({ ...sizes, axe: axe.violations.map((v) => ({ id: v.id, elements: v.nodes.map((n) => n.target) })) });
    if (width === 390) await shot("mobile");
  }
  await p.setViewportSize({ width: 1440, height: 900 });
  const raw = await (await p.request.get(origin + "/api/lab/runs/" + id + "/records")).json();
  const first = raw.find((s) => s.title === "분석가 첫 요청");
  assert(first);
  const payload = await (await p.request.get(origin + "/api/lab/runs/" + id + "/records/" + first.id)).json();
  assert.equal(payload.human_text, disk.human_text);
  await p.getByRole("button", { name: "저장 원문 탐색", exact: true }).click();
  await p
    .locator(".ri-nav")
    .getByRole("button", { name: /^분석가 ·/ })
    .click();
  await p.locator(".ri-nav").getByRole("button", { name: "분석가 첫 요청", exact: true }).click();
  await heading("분석가 첫 메시지");
  await p.getByRole("button", { name: "분석가 첫 메시지 확대", exact: true }).click();
  assert.equal(await p.locator("dialog pre").textContent(), disk.human_text);
  await p.keyboard.press("Escape");
  result.tasks.firstInput = { characters: disk.human_text.length, exact: true, actionsToReader: 4 };
  await p.getByRole("button", { name: "근거 추적", exact: true }).first().click();
  await p.locator(".ri-evidence button").filter({ hasText: "pipa#제2조@0" }).first().click();
  await p.getByRole("button", { name: "#39 search_law · 직접 반환", exact: true }).waitFor();
  await p
    .locator(".ri-sheet .ri-links")
    .filter({ has: p.getByRole("button", { name: "#39 search_law · 직접 반환", exact: true }) })
    .getByRole("button", { name: "검색 순위" })
    .click();
  await p.getByRole("table").waitFor();
  const retrieval = ranks.find((r) => r.call === events.find((e) => e.seq === 25).call);
  const ref = raw.find((r) => r.call === retrieval.call && r.kind === "retrieval");
  const stored = await (await p.request.get(origin + "/api/lab/runs/" + id + "/records/" + ref.id)).json();
  assert.deepEqual(stored.steps, retrieval.steps);
  const cell = p
    .getByRole("row")
    .filter({ has: p.getByRole("button", { name: "pipa#제2조@0", exact: true }) })
    .first();
  await cell.waitFor();
  const storedStep = retrieval.steps[0];
  const expectedRank = storedStep.dense.indexOf("pipa::제2조::0") + 1;
  assert.equal(await cell.locator("td").nth(1).textContent(), String(expectedRank));
  assert.equal(await cell.locator("td").nth(6).textContent(), "반환");
  const rankingAxe = await new AxeBuilder({ page: p }).analyze();
  result.rankingAxe = rankingAxe.violations.map((v) => ({ id: v.id, elements: v.nodes.map((n) => n.target) }));
  await shot("ranking");
  result.tasks.citation = { callSeq: 25, resultSeq: 39, searches: ranks.length, rankingExact: true, actionsToRanking: 3 };
  await p.getByRole("button", { name: "실행 흐름", exact: true }).click();
  await heading("실행 개요");
  await p.locator(".ri-sheet button").filter({ hasText: "인용 검증기" }).first().click();
  await heading("검증 실패");
  result.tasks.validation = {
    event: 115,
    following: await p.locator(".ri-sheet").getByRole("heading", { name: "이후 제출·검증 기록" }).isVisible(),
  };
  await p.getByRole("button", { name: "시간 분석", exact: true }).first().click();
  await p.getByLabel("시간 정렬").selectOption("소요 시간 순");
  await p.locator(".ri-time-row").first().waitFor();
  const axis = await p.locator(".ri-axis > div").boundingBox();
  const plot = await p.locator(".ri-time-row i").first().boundingBox();
  assert(Math.abs(axis.x - plot.x) < 1 && Math.abs(axis.width - plot.width) < 1);
  await shot("timeline");
  await p.locator(".ri-time-row").first().click();
  result.tasks.duration = { selected: await p.locator(".ri-sheet .ri-path").first().textContent() };
  await p.getByRole("button", { name: "실행 흐름", exact: true }).click();
  const input = p.getByRole("searchbox", { name: "실행 전체 검색" });
  await input.fill("search_law");
  const picks = p.locator(".ri-list .ri-item");
  await picks.first().waitFor();
  await picks.first().click();
  await input.fill("");
  await p.locator(".ri-group>button").filter({ hasText: "법률 분석" }).waitFor();
  const analysis = p.locator(".ri-group>button").filter({ hasText: "법률 분석" });
  if ((await analysis.getAttribute("aria-expanded")) !== "true") await analysis.click();
  const items = p.locator(".ri-group .ri-item");
  const sequences = (await items.evaluateAll((els) => els.map((el) => el.dataset.seq))).slice(2, 22);
  assert.equal(sequences.length, 20);
  for (const seq of sequences) {
    const item = p.locator(".ri-group [data-seq='" + seq + "']");
    await item.scrollIntoViewIfNeeded();
    const elapsed = await item.evaluate(async (el) => {
      const started = performance.now();
      el.click();
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      return performance.now() - started;
    });
    result.durations.push(Math.round(elapsed));
  }
  result.selectionP95ms = [...result.durations].sort((a, b) => a - b)[Math.ceil(result.durations.length * 0.95) - 1];
  const person = raw.find((r) => r.kind === "vlm" && r.title === "입력 프롬프트" && r.group.startsWith("인물"));
  assert(person);
  const images = raw.filter((r) => r.kind === "image" && r.requestGroup === person.requestGroup);
  assert(images.length > 0);
  await open(base + "?view=flow&item=" + encodeURIComponent("r:" + person.id));
  await p.locator(".ri-film img").first().waitFor();
  await p.waitForFunction((n) => {
    const imgs = Array.from(document.querySelectorAll(".ri-film img"));
    return imgs.length === n && imgs.every((i) => i.naturalWidth > 0);
  }, images.length);
  const fixture = JSON.parse(fs.readFileSync(path.join(repo, "data/cases", id, person.requestGroup, "input.json"), "utf8"));
  await p.getByRole("button", { name: "입력 프롬프트 확대", exact: true }).click();
  assert.equal(await p.locator("dialog pre").textContent(), fixture.prompt);
  const readerAxe = await new AxeBuilder({ page: p }).analyze();
  result.tasks.visualPrompt = {
    group: person.group,
    images: images.length,
    exactPrompt: true,
    sourceCase: person.sourceCase,
    readerAxe: readerAxe.violations.map((v) => v.id),
  };
  await p.keyboard.press("Escape");
  const scoped = await (
    await p.request.post(origin + "/api/lab/runs/" + id + "/record-search", {
      data: { query: "system_content", records: [first.id] },
    })
  ).json();
  assert(scoped.hits.length && scoped.hits.every((hit) => hit.id === first.id));
  result.tasks.scopedSearch = true;
  for (const [rid, state] of [
    ["case_1111070143_26bc", "완료"],
    ["exp_1210145837_097a", "완료"],
    ["eval_1208193411_d0fb", "실패"],
    ["eval_1202043256_786d", "멈춤"],
    ["eval_1210182702_a9fa", "검토 필요"],
  ]) {
    await open(origin + "/lab/runs/" + rid);
    await heading("실행 개요");
    await p.locator(".ri-list .ri-group>button").first().waitFor();
    await p.waitForFunction((text) => document.querySelector(".run-status")?.textContent === text, state);
    result[rid] = { status: state };
  }
  const r01 = origin + "/lab/runs/eval_1211175750_a417?view=flow&item=";
  await open(r01 + encodeURIComponent("e:18"));
  await heading("실행 한도");
  const budgetRows = p.locator(".ri-sheet .ri-limits tbody tr");
  assert.deepEqual(await budgetRows.allTextContents(), [
    "도구 호출024회#17",
    "검색012회#18",
    "질문 라운드03라운드#19",
    "검증 재시도02회#20",
  ]);
  assert.match(await p.locator(".ri-sheet tr[data-selected]").textContent(), /#18/);
  assert.equal(await p.locator(".ri-flow-tree [data-seq='17']").count(), 1);
  assert.equal(await p.locator(".ri-flow-tree [data-seq='18']").count(), 0);
  assert.match(await p.locator(".ri-sheet .ri-path").first().textContent(), /초기 설정/);
  await shot("r01-limits");
  await p.setViewportSize({ width: 390, height: 844 });
  assert.equal(await budgetRows.count(), 4);
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 390);
  const limitAxe = await new AxeBuilder({ page: p }).analyze();
  assert.deepEqual(
    limitAxe.violations.map((v) => v.id),
    [],
  );
  await p.setViewportSize({ width: 1440, height: 900 });
  await open(r01 + encodeURIComponent("e:24"));
  await heading("search_law");
  await p.locator(".ri-flow-tree [aria-current=true][data-seq='24']").waitFor();
  assert.match(await p.locator(".ri-sheet .ri-path").first().textContent(), /추론 1/);
  assert.deepEqual(await budgetRows.allTextContents(), ["검색312회#28", "도구 호출124회#29"]);
  const owner = p.locator(".ri-flow-tree li").filter({ has: p.locator("button[data-seq='22']") });
  assert((await owner.filter({ has: p.locator("button[data-seq='24']") }).count()) > 0);
  await shot("r01-search");
  await open(r01 + encodeURIComponent("e:45"));
  assert.match(await p.locator(".ri-sheet .ri-path").first().textContent(), /ask_user/);
  result.tasks.hierarchy = {
    case: "eval_1211175750_a417",
    initial: [17, 18, 19, 20],
    firstTurn: 22,
    model: 23,
    search: 24,
    usage: [28, 29],
    wait: 45,
  };
  result.errors = errors;
  assert.equal(errors.length, 0);
  fs.writeFileSync(path.join(out, "verification.json"), JSON.stringify(result, null, 2) + "\n");
  assert(
    result.viewports.every((v) => v.width === v.content && v.axe.length === 0),
    "viewport or accessibility",
  );
  assert.deepEqual(result.rankingAxe, []);
  assert.deepEqual(result.tasks.visualPrompt.readerAxe, []);
  console.log(
    JSON.stringify({
      metrics: result.metrics,
      p95: result.selectionP95ms,
      viewports: result.viewports.map((v) => [v.width, v.content, v.axe.map((x) => x.id)]),
    }),
  );
} finally {
  await browser.close();
}
