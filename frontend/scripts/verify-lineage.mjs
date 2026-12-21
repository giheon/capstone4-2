// Run from frontend/. All checks read saved local cases through the team entrance.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const base = process.env.PRIVFRAME_INSPECTOR_ORIGIN ?? "http://localhost:8047";
const output = process.env.PRIVFRAME_INSPECTOR_OUTPUT ?? "../docs/history/design/49-records";
const cases = {
  video: "exp_1208121946_4d59",
  normal: "eval_1211175750_a417",
  audit: "eval_1210190615_819a",
  failed: "eval_1210204510_2d81",
  empty: "eval_1211170029_ba15",
  old: "eval_1209151111_6178",
};
const disk = (id, name) => JSON.parse(fs.readFileSync(path.join("../data/cases", id, name), "utf8"));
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
const errors = [],
  report = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.setDefaultTimeout(10000);
fs.mkdirSync(output, { recursive: true });
async function api(id, suffix) {
  const r = await page.request.get(base + "/api/lab/runs/" + id + "/" + suffix);
  assert(r.ok(), String(r.status()) + " " + suffix);
  return r.json();
}
async function open(id, item) {
  await page.goto(base + "/lab/runs/" + id + "?view=flow&item=" + encodeURIComponent(item));
  await page.locator(".ri-sheet h2").first().waitFor();
  return page.locator(".ri-sheet");
}
async function capture(name, id, item, shot = false) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  assert.equal(over, false, name);
  if (shot) {
    await page.screenshot({ path: path.join(output, name + ".png") });
    const axe = await new AxeBuilder({ page }).analyze();
    assert.deepEqual(
      axe.violations.map((v) => v.id),
      [],
      name,
    );
  }
  report.push({ name, id, item });
  console.log(name);
}
async function checkAnalystOperationRows() {
  const id = cases.normal;
  for (const [name, width, height, resized] of [
    ["agent-desktop", 1512, 857, false],
    ["agent-split", 1024, 768, true],
    ["agent-narrow-split", 820, 857, true],
    ["agent-phone", 390, 844, false],
    ["agent-small-phone", 320, 720, false],
  ]) {
    await page.setViewportSize({ width, height });
    const sheet = await open(id, "e:13");
    if (resized) {
      const divider = page.getByRole("separator", { name: "탐색 패널 너비" });
      const start = Number(await divider.getAttribute("aria-valuenow"));
      for (let pos = start; pos < 62; pos += 2) await divider.press("ArrowRight");
      assert.equal(await divider.getAttribute("aria-valuenow"), "62");
    }
    const rows = sheet.locator(".ri-operations").first().getByRole("button");
    const turn = rows.filter({ has: page.getByText("추론 6", { exact: true }) });
    await turn.waitFor();
    await page.evaluate(() => document.fonts.ready);
    await turn.scrollIntoViewIfNeeded();
    assert.match(await turn.innerText(), /search_law · 요청 질의 2개 · 반환 근거 8건/);
    const layout = await rows.evaluateAll((buttons) => buttons.map((button) => {
      const row = button.getBoundingClientRect();
      const title = button.querySelector("strong");
      const summary = button.querySelector("small");
      const arrow = button.lastElementChild.getBoundingClientRect();
      return {
        title: title.textContent,
        height: Math.round(row.height),
        summaryWidth: summary?.getBoundingClientRect().width,
        fits: button.scrollWidth <= button.clientWidth && row.right - arrow.right < 12
          && Math.max(title.getBoundingClientRect().right, summary?.getBoundingClientRect().right ?? 0) < arrow.left,
      };
    }));
    assert(layout.length > 1 && layout.every((r) => r.fits), name + " row overflow or arrow placement");
    const target = layout.find((r) => r.title === "추론 6");
    assert(target.summaryWidth >= 120 && target.height <= (resized || width <= 390 ? 110 : 60), name);
    assert(await sheet.evaluate((el) => el.parentElement.scrollWidth <= el.parentElement.clientWidth), name);
    await capture(name, id, "e:13", name === "agent-desktop" || name === "agent-phone");
    Object.assign(report.at(-1), { viewportWidth: width, rows: layout.length,
      turn6Height: target.height, turn6SummaryWidth: Math.round(target.summaryWidth) });
    await turn.click();
    await sheet.getByRole("heading", { name: "추론 6", exact: true }).waitFor();
  }
}
try {
  let id = cases.video;
  for (const [seq, mode] of [
    [14, "scene"],
    [22, "detection"],
    [27, "group"],
    [29, "ocr"],
    [35, "candidates"],
    [53, "group"],
  ]) {
    const sheet = await open(id, "e:" + seq);
    await sheet.locator(".ri-frame-overlay img").waitFor();
    if (seq === 22) {
      await sheet.getByRole("combobox").first().selectOption("T1");
      for (const [frame, label] of [
        [135, "직접 관측"],
        [145, "보간"],
      ]) {
        await sheet.getByRole("spinbutton").fill(String(frame));
        await sheet.getByRole("spinbutton").press("Enter");
        await sheet.getByRole("cell", { name: label, exact: true }).first().waitFor();
        const data = await api(id, "frame-data?mode=detection&track=T1&frame=" + frame);
        assert.equal(data.pts, disk(id, "pts.json")[frame]);
        const saved = disk(id, "perception/tracks.json")
          .find((t) => t.id === "T1")
          .points.find((p) => p.f === frame);
        assert.deepEqual(data.boxes[0].box, saved.box);
        await page.waitForFunction(() => document.querySelector(".ri-frame-overlay img")?.naturalWidth > 0);
      }
    }
    await capture("video-" + seq + "-" + mode, id, "e:" + seq, seq === 22);
  }
  id = cases.normal;
  for (const [seq, label] of [
    [304, "plan"],
    [312, "guide"],
    [324, "review"],
    [332, "auditor"],
    [339, "render"],
    [349, "verify"],
    [355, "report"],
  ]) {
    const sheet = await open(id, "e:" + seq);
    await sheet.getByRole("heading", { name: "실행 최종 저장본" }).waitFor();
    if (seq === 355) await sheet.getByText("초 단위 스크립트", { exact: false }).first().waitFor();
    await capture(label, id, "e:" + seq);
  }
  id = cases.audit;
  let sheet = await open(id, "e:23");
  const finding = disk(id, "case.json").detail.findings[0];
  assert.equal(finding.status, "rejected");
  await sheet.getByText(finding.rejectReason, { exact: false }).first().waitFor();
  await sheet.getByRole("button", { name: /최초 권고/ }).click();
  await sheet.getByRole("columnheader", { name: "최종 결정" }).waitFor();
  await capture("audit-refused", id, "e:23", true);
  id = cases.failed;
  for (const seq of [105, 115]) {
    sheet = await open(id, "e:" + seq);
    await sheet.getByText(/이후 같은 단계가 다시 실행/).waitFor();
    assert.equal(await sheet.getByText("실행 최종 저장본").count(), 0);
    await capture("earlier-" + seq, id, "e:" + seq);
  }
  sheet = await open(id, "e:131");
  const fail = disk(id, "case.json").detail.report.verification.find((v) => v.verdict === "fail");
  await sheet.getByText(fail.output, { exact: true }).first().waitFor();
  await capture("verification-failure", id, "e:131", true);
  const records = await api(cases.normal, "records"),
    score = records.find((r) => r.kind === "evaluation");
  sheet = await open(cases.normal, "r:" + score.id);
  await sheet.getByRole("heading", { name: "저장된 자체 채점" }).waitFor();
  assert.equal(await sheet.locator(".ri-artifact tbody tr").count(), disk(cases.normal, "score.json").sources.rows.length);
  await capture("evaluation", cases.normal, "r:" + score.id, true);
  id = cases.empty;
  sheet = await open(id, "e:389");
  await sheet.getByText(/저장 영역 0개/).waitFor();
  await capture("zero-render", id, "e:389");
  const branchScore = (await api(cases.audit, "records")).find((r) => r.kind === "evaluation");
  const parent = disk(cases.audit, "case.json").detail.forkedFrom;
  assert.equal(branchScore.sourceCase, parent);
  assert.deepEqual(disk(cases.audit, "score.json"), disk(parent, "score.json"));
  sheet = await open(cases.audit, "r:" + branchScore.id);
  await sheet.getByRole("heading", { name: "부모 실행 평가", level: 3 }).waitFor();
  await sheet.getByRole("link", { name: "출처 실행 " + parent }).waitFor();
  assert.equal(await sheet.getByText("이 실행의 검색·인용 기록").count(), 0);
  await capture("inherited-score", cases.audit, "r:" + branchScore.id);
  const waiting = "eval_1210182702_a9fa";
  sheet = await open(waiting, "e:22");
  await sheet.getByText("검토 응답을 기다리고 있습니다.").waitFor();
  assert.equal(await sheet.getByText(/그대로 넘겼습니다/).count(), 0);
  await capture("waiting-review", waiting, "e:22");
  await open(cases.audit, "e:5");
  await page.getByRole("radio", { name: "재생" }).check();
  const slider = page.getByRole("slider", { name: "이벤트 위치" });
  await slider.fill("6");
  await page.getByRole("link", { name: "전체 기록", exact: true }).click();
  const reviewStage = page.locator('.stages [data-node="await_review"]');
  await reviewStage.getByText("응답 대기 중", { exact: true }).first().waitFor();
  assert.equal(await slider.inputValue(), "6");
  assert.doesNotMatch(await reviewStage.innerText(), /v3|D-1/);
  await page.getByRole("link", { name: "실행 분석", exact: true }).click();
  assert.equal(await slider.inputValue(), "6");
  await capture("replay-six", cases.audit, "e:5");
  const emptyRecords = await api(id, "records");
  const observation = emptyRecords.find((r) => r.kind === "vlm" && r.title === "채택 결과" && r.group.startsWith("인물"));
  sheet = await open(id, "r:" + observation.id);
  await sheet.getByRole("button", { name: "분석가 첫 입력에서 보기" }).click();
  await sheet.locator(".ri-lineage-list summary").first().waitFor();
  const coverage = await api(id, "observation-coverage?group=" + encodeURIComponent(observation.requestGroup));
  assert(coverage.length > 0 && coverage.every((r) => r.matched));
  await capture("vlm-first-input", id, "r:" + observation.id);
  id = cases.old;
  sheet = await open(id, "e:93");
  await sheet.getByText("최초 권고 사본 미보관").waitFor();
  await capture("missing-recommendation", id, "e:93");
  await page.setViewportSize({ width: 390, height: 844 });
  await open(cases.video, "e:22");
  await page.locator(".ri-frame-overlay").waitFor();
  await capture("mobile", cases.video, "e:22");
  await checkAnalystOperationRows();
  assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(output, "checks.json"), JSON.stringify({ screens: report, browserErrors: errors }, null, 2) + "\n");
} finally {
  await browser.close();
}
