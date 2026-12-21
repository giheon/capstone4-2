// Read retained runs through the local team entrance. Inject a subsequent request only in this browser.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const origin = process.env.PRIVFRAME_INSPECTOR_ORIGIN ?? "http://127.0.0.1:18650";
const out = process.env.PRIVFRAME_INSPECTOR_OUTPUT ?? "../output/inspector-review-fixes/rag-video";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
page.setDefaultTimeout(12_000);
const errors = [];
page.on("pageerror", error => errors.push(error.message));
const report = {};
const r01 = "eval_1210185818_1626", r02 = "eval_1211170029_ba15", r04 = "exp_1208121946_4d59";
function disk(id, name) {
  return JSON.parse(fs.readFileSync(path.join("../data/cases", id, name), "utf8"));
}
function lines(id, name) {
  return fs.readFileSync(path.join("../data/cases", id, name), "utf8").trim().split("\n").map(l => JSON.parse(l));
}
async function api(id, route) {
  const res = await page.request.get(origin + "/api/lab/runs/" + id + "/" + route);
  assert(res.ok(), route + " HTTP " + res.status());
  return res.json();
}
async function open(run, item) {
  await page.goto(origin + "/lab/runs/" + run + "?item=" + encodeURIComponent(item));
  return page.locator(".ri-sheet");
}
async function shot(name) {
  await page.screenshot({ path: path.join(out, name + ".png") });
}
try {
  const docs = await api(r02, "records");
  const event = lines(r02, "events.jsonl").find(e => e.seq === 39);
  const rank = docs.find(d => d.kind === "retrieval" && d.call === event.call);
  const fullId = "pipa#제17조", partialId = "pipa#제2조@0";
  const raw = lines(r02, "analyst/retrieval-trace.jsonl").find(r => r.call === event.call);
  assert(raw.result.includes("pipa::제17조::0") && raw.result.includes("pipa::제2조::0"));
  for (const id of [fullId, partialId]) assert(event.text.includes("\n[" + id + "] "));
  assert(!event.text.includes("\n[" + fullId + "@0] "));
  let sheet = await open(r02, "r:" + rank.id);
  const row = sheet.locator("tr").filter({ has: page.getByRole("button", { name: fullId, exact: true }) });
  await row.waitFor();
  assert((await row.innerText()).includes("A-6"));
  assert.equal(await sheet.getByRole("button", { name: fullId + "@0", exact: true }).count(), 0);
  await sheet.getByRole("button", { name: partialId, exact: true }).waitFor();
  await row.scrollIntoViewIfNeeded();
  await shot("R02-rank-after");
  await row.getByRole("button").click();
  await sheet.getByRole("button", { name: "#39 search_law · 직접 반환" }).waitFor();
  report.rank = { returnSeq: 39, confirmedIds: [fullId, partialId], analysis: "A-6" };

  const wire = { id: "synthetic-wire", kind: "dispatch", title: "검증용 후속 요청", group: "모델 호출", call: "", message: "", inputToolIds: [event.call] };
  const payload = { attempts: [{ request: { messages: [{ role: "tool", tool_call_id: event.call, content: event.text }] }, omissions: [] }] };
  const index = "**/api/lab/runs/" + r02 + "/records";
  await page.route(index, route => route.fulfill({ json: [...docs, wire] }));
  await page.route(index + "/" + wire.id, route => route.fulfill({ json: payload }));
  sheet = await open(r02, "c:" + fullId);
  await sheet.getByRole("button", { name: wire.title, exact: true }).waitFor();
  await sheet.getByRole("heading", { name: "실제 모델 입력에서 확인된 근거" }).scrollIntoViewIfNeeded();
  await shot("R02-synthetic-dispatch-after");
  await page.unroute(index);
  await page.unroute(index + "/" + wire.id);
  report.syntheticWire = { returnedCall: event.call, injectedRequests: 1, storedRequestsChanged: 0 };

  sheet = await open(r01, "e:28");
  const tracks = disk(r01, "perception/tracks.json");
  const selected = [];
  for (const tid of ["T3", "T4"]) {
    const source = tracks.find(t => t.id === tid);
    assert.equal(source.kind, "person");
    await sheet.getByRole("combobox").first().selectOption(tid);
    const frame = await api(r01, "frame-data?mode=group&track=" + tid);
    const box = source.points.find(p => p.f === frame.frame).box;
    assert.deepEqual(frame.boxes[0].box, box);
    await sheet.getByRole("cell", { name: box.map(n => Number(n.toFixed(1))).join(", "), exact: true }).waitFor();
    selected.push({ track: tid, frame: frame.frame, owners: frame.boxes[0].owners, box });
  }
  await shot("R01-body-after");
  report.body = { run: r01, groupSeq: 28, selected };

  sheet = await open(r04, "e:53");
  const plate = disk(r04, "understanding.json").plates[0];
  const outline = plate.outline[0];
  const data = await api(r04, "frame-data?mode=assembled&frame=0");
  assert.deepEqual(data.boxes.map(b => [b.id, b.box, b.owners]), [[outline.id, outline.points[0].box, [plate.id]]]);
  await sheet.getByRole("cell", { name: "통합 번호판 외곽", exact: true }).waitFor();
  assert.equal(await sheet.getByRole("rowheader", { name: /TX1/ }).count(), 0);
  await shot("R04-outline-after");
  report.outline = { frame: 0, owner: plate.id, outline: outline.id, storedFrames: outline.points.length, box: data.boxes[0].box };

  sheet = await open(r04, "e:22");
  await sheet.getByRole("combobox").first().selectOption("T1");
  await sheet.getByRole("rowheader", { name: /^T1/ }).first().waitFor();
  const queried = [];
  await page.route("**/frame-data?**", async route => {
    const f = new URL(route.request().url()).searchParams.get("frame");
    queried.push(f);
    await new Promise(resolve => setTimeout(resolve, 70));
    await route.continue();
  });
  const input = sheet.getByRole("spinbutton", { name: "원본 프레임" });
  await input.fill("");
  await input.pressSequentially("145", { delay: 120 });
  assert.equal(await input.inputValue(), "145");
  assert(await input.evaluate(el => el === document.activeElement));
  await input.press("Enter");
  await sheet.getByText(/프레임 145 · 원본/).waitFor();
  const target = disk(r04, "perception/tracks.json").find(t => t.id === "T1").points.find(p => p.f === 145);
  await sheet.getByRole("cell", { name: target.box.map(n => Number(n.toFixed(1))).join(", "), exact: true }).waitFor();
  assert.deepEqual(queried, ["145"]);
  await shot("R04-typing-after");
  report.typed = { frame: 145, queried, focusPreserved: await input.evaluate(el => el === document.activeElement), pts: disk(r04, "pts.json")[145], box: target.box };
  await page.unroute("**/frame-data?**");

  const failedRun = "eval_1208011937_673d";
  const failed = (await api(failedRun, "records")).find(r => r.group.startsWith("인물 person-9") && r.title === "실패 결과");
  assert.equal(disk(failedRun, failed.requestGroup + "/result.json").status, "failed");
  sheet = await open(failedRun, "r:" + failed.id);
  await sheet.getByRole("heading", { name: "실패 결과", exact: true }).waitFor();
  assert.equal(await sheet.getByRole("button", { name: "분석가 첫 입력에서 보기" }).count(), 0);
  await shot("R02-failed-vlm-after");
  const inspect = docs.filter(r => r.requestGroup.startsWith("analyst/inspect/"));
  const groups = [...new Set(inspect.map(r => r.requestGroup))];
  assert.equal(groups.length, 3);
  for (const group of groups) {
    const items = inspect.filter(r => r.requestGroup === group);
    assert.deepEqual(items.map(r => r.title.split(" · ")[0]).sort(), ["재확인 요청", "재확인 응답", "이미지 1", "이미지 2", "이미지 3"].sort());
    assert(items.every(r => !r.call && !r.message));
    const request = items.find(r => r.title.startsWith("재확인 요청"));
    sheet = await open(r02, "r:" + request.id);
    await sheet.getByText(/개별 모델 호출 ID는 미기록/).waitFor();
    const raw = disk(r02, group + "/request.json");
    for (const [index, frame] of raw.frames.entries()) await sheet.getByText("이미지 " + (index + 1) + " · f" + frame[0], { exact: true }).waitFor();
    await sheet.locator(".ri-film img").first().scrollIntoViewIfNeeded();
    await page.waitForFunction(() => [...document.querySelectorAll(".ri-film img")].every(i => i.naturalWidth > 0));
  }
  await shot("R02-recheck-after");
  report.vlm = { failedRun, failed: "person-9", rechecks: groups, images: inspect.filter(r => r.kind === "image").length };
  assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(out, "browser-checks.json"), JSON.stringify({ ...report, errors }, null, 2) + "\n");
  console.log(JSON.stringify(report));
} finally { await browser.close(); }
