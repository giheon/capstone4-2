// Read-only browser review of retained cases, from frontend/. Write new captures to a separate directory.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const out = process.env.PRIVFRAME_INSPECTOR_OUTPUT ?? path.resolve("../docs/history/design/48-records/semantic");
const base = process.env.PRIVFRAME_INSPECTOR_ORIGIN ?? "http://localhost:8047";
const r1 = "eval_1211175750_a417",
  r2 = "eval_1211170029_ba15";
const fromDisk = (id, file) => fs.readFileSync(path.join("../data/cases", id, file), "utf8");
const events = fromDisk(r1, "events.jsonl").trim().split("\n").map(JSON.parse);
const event = (n) => events.find((e) => e.seq === n);
const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 940 },
  httpCredentials: {
    username: "team",
    password:
      process.env.PRIVFRAME_INSPECTOR_PASSWORD ??
      fs.readFileSync("../data/observability/deployment/team.password", "utf8").trim(),
  },
});
const page = await context.newPage();
const report = { errors: [], cases: [] };
page.on("pageerror", (e) => report.errors.push(String(e)));
fs.mkdirSync(out, { recursive: true });
async function recordIndex(id) {
  const resp = await page.request.get(base + "/api/lab/runs/" + id + "/records");
  assert(resp.ok());
  return resp.json();
}
try {
  const records = await recordIndex(r2);
  const vision = records.find((r) => r.kind === "vlm" && r.group.startsWith("인물") && r.title === "입력 프롬프트");
  const rank = records.find((r) => r.kind === "retrieval");
  const linkedRecords = await recordIndex("eval_1209151111_6178");
  const linkedEvent = fromDisk("eval_1209151111_6178", "events.jsonl")
    .trim()
    .split("\n")
    .map(JSON.parse)
    .find((e) => e.seq === 23);
  const message = linkedRecords.find((r) => r.kind === "message" && r.message === linkedEvent.messageId);
  const states = events.filter((e) => e.kind === "state" && e.channel === "render_progress");
  const cases = [
    ["search", r1, "e:24"],
    ["model", r1, "e:23"],
    ["vision", r2, "r:" + vision.id],
    ["rank", r2, "r:" + rank.id],
    ["validation", r1, "e:140"],
    ["state", r1, "e:" + states.at(-1).seq],
    ["questions", r1, "s:questions"],
    ["overview", r2, ""],
    ["message", r1, "e:21"],
    ["return", r1, "e:30"],
    ["tool", r1, "e:36"],
    ["linked-model", "eval_1209151111_6178", "e:23"],
    ["response-blocks", "eval_1209151111_6178", "r:" + message.id],
    ["uncaptured", r1, "e:35"],
    ["after-answer", r1, "e:62"],
    ["m1-related-events", "eval_1201205227_bc21", "e:108"],
    ["tool-message", r1, "e:31"],
  ];
  for (const [name, id, item] of cases) {
    await page.goto(base + "/lab/runs/" + id + "?view=flow&item=" + encodeURIComponent(item));
    const sheet = page.locator(".ri-sheet");
    await sheet.locator("h2").first().waitFor();
    if (name === "rank") await sheet.locator(".ri-table-scroll td").first().waitFor();
    if (name === "model") {
      const input = sheet.locator(".ri-dispatch-ready pre");
      await input.waitFor();
      assert.equal(await input.textContent(), JSON.parse(fromDisk(r1, "analyst/first-model-input.json")).human_text);
      assert.equal(await sheet.locator(".ri-model-tools button").first().innerText(), "search_law");
    }
    if (name === "search") {
      assert.deepEqual(await sheet.locator(".ri-query-list li").allTextContents(), JSON.parse(event(24).args).queries);
      assert.equal(await sheet.locator(".ri-doc").count(), 14);
      assert.match(await sheet.locator(".ri-execution").first().innerText(), /legal_analyst\/search_law/);
      await sheet.getByRole("button", { name: "도구 응답 전문", exact: true }).click();
      assert.equal(await sheet.locator(".ri-documents pre").textContent(), event(30).text);
      await sheet.getByRole("button", { name: "도구 응답 전문", exact: true }).click();
    }
    if (name === "linked-model") {
      await sheet.getByText("모델이 요청한 도구", { exact: true }).waitFor();
      assert.equal(await sheet.locator(".ri-model-tools button").first().textContent(), "ask_user");
      assert.equal(await sheet.getByRole("button", { name: "응답 메시지 열기" }).count(), 1);
    }
    if (name === "response-blocks") {
      await sheet.locator(".ri-chat-tool").first().waitFor();
      assert.equal(await sheet.locator(".ri-chat-tool").count(), message.toolIds.length);
    }
    if (name === "uncaptured") {
      const input = sheet.locator('[data-history="input"]'), reply = sheet.locator('[data-history="reply"]');
      await input.waitFor();
      assert.equal(await input.locator("[data-return-groups]").innerText(), "규범 3건 · 해석 8건 · 참고 3건");
      assert.deepEqual(await input.locator("li").allTextContents(), JSON.parse(event(24).args).queries);
      assert.deepEqual(await reply.locator("li").allTextContents(), JSON.parse(event(36).args).questions.map(q => q.prompt_ko));
      await input.getByRole("button", {name: "도구 반환 원문", exact: true}).click();
      assert.equal(await input.locator("pre").textContent(), event(31).text);
      assert(!(await input.textContent()).includes(event(55).text));
      await input.getByRole("button", {name: "도구 반환 원문", exact: true}).click();
      assert.equal(await sheet.locator(".ri-dispatch-ready").count(), 0);
    }
    if (name === "after-answer") {
      const history = await (await page.request.get(base + "/api/lab/runs/" + id + "/model-history/62")).json();
      const input = sheet.locator('[data-history="input"]');
      await input.waitFor();
      const answer = history.messages.find(m => m.role === "tool" && m.content === event(56).text);
      assert(answer && history.messages.length === event(62).messagesIn);
      await input.getByRole("button", {name: "도구 반환 원문", exact: true}).last().click();
      assert((await input.textContent()).includes(answer.content));
    }
    if (name === "m1-related-events") {
      const raw = fromDisk(id, "events.jsonl").trim().split("\n").map(JSON.parse);
      const related = sheet.locator('[data-history="events"]');
      await related.getByRole("button", {name: "#84 · " + raw.find(e => e.seq === 84).tool, exact: true}).click();
      assert.equal(await related.locator("pre").innerText(), raw.find(e => e.seq === 84).args);
      assert.equal(await sheet.locator('[data-history="input"], [data-history="reply"]').count(), 0);
      assert(!(await related.innerText()).includes("#109"));
      const output = sheet.locator(".ri-io-col").last();
      await output.getByRole("button", {name: "기록된 호출 인자", exact: true}).click();
      assert.equal(await output.locator("pre").innerText(), raw.find(e => e.seq === 109).args);
    }
    if (name === "vision")
      await page.waitForFunction(() => {
        const a = [...document.querySelectorAll(".ri-film img")];
        return a.length > 0 && a.every((img) => img.naturalWidth > 0);
      });
    if (name === "return") {
      assert.match(await sheet.locator(".ri-path").first().innerText(), /#30/);
      assert.equal(await sheet.locator(".ri-type").first().textContent(), "Tool Result");
      assert.equal(await sheet.locator(".ri-doc").count(), 14);
    }
    if (name === "tool-message") {
      assert.equal(event(30).text, event(31).text);
      await sheet.getByText("도구 반환값과 같은 메시지").waitFor();
    }
    if (name === "validation") assert.deepEqual(await sheet.locator(".ri-verdict li").allTextContents(), event(140).issues);
    if (name === "state")
      assert.deepEqual(
        await sheet.locator(".ri-change > div p").allTextContents(),
        states.slice(-2).map((e) => e.summary),
      );
    await page.evaluate(() => document.fonts.ready);
    await page.locator(".ri-detail").evaluate((el) => (el.scrollTop = 0));
    await page.screenshot({ path: path.join(out, "after-" + name + ".png") });
    if (name === "tool-message") {
      await sheet.getByRole("button", { name: "search_law 반환 결과" }).click();
      await page.waitForURL((url) => url.searchParams.get("item") === "e:30");
      await sheet.locator(".ri-path").filter({ hasText: /#30\b/ }).waitFor();
      assert.equal(await sheet.locator(".ri-type").first().innerText(), "Tool Result");
    }
    const axe = await new AxeBuilder({ page }).analyze();
    report.cases.push({
      name,
      id,
      item,
      width: await page.evaluate(() => document.documentElement.scrollWidth),
      violations: axe.violations.map((v) => v.id),
    });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + "/lab/runs/" + r1 + "?view=flow&item=e%3A24");
  await page.locator(".ri-doc").first().waitFor();
  await page.screenshot({ path: path.join(out, "after-mobile.png") });
  report.mobileWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  fs.writeFileSync(path.join(out, "after-checks.json"), JSON.stringify(report, null, 2) + "\n");
  for (const c of report.cases) {
    assert.equal(c.width, 1440, c.name);
    assert.deepEqual(c.violations, [], c.name);
  }
  assert.equal(report.mobileWidth, 390);
  assert.deepEqual(report.errors, []);
  console.log("Verified", report.cases.length, "views + mobile");
} finally {
  await browser.close();
}
