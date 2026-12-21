// The audit's screen on the mock backend (design 46, stage 4): what the audit found in the plan, what is decided
// about each finding, and what goes on with the screen's one action. Written before the screen was rebuilt and seen
// failing on the old one; the record (docs/history/design/46-records/stage4-audit.md) says what each failed on.
import { type Locator, type Page, expect, test } from "@playwright/test";
import {
  applyAll,
  applyChoice,
  auditReleased,
  auditSummary,
  backToPlan,
  decideBar,
  finding,
  findingOf,
  findings,
  findingStill,
  findingTarget,
  findingTitle,
  goOn,
  openCaseAs,
  rangeFields,
  refusalMeans,
  rejectChoice,
  rejectReason,
  requirementRow,
  requirementRows,
  pick,
  sampleToAudit,
  sampleToAuditAfter,
  setMethod,
  severity,
  stageIn,
} from "./helpers";

const DESKTOP = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];
/** the frame's ink, and the red a filled warning mark is drawn in */
const INK = "rgb(21, 24, 29)";
const RED_FILL = "rgb(192, 39, 30)";
/** the header and the work bar: the step's work starts under them */
const FRAME = 96;
const WORK_AREA_TOP = 128;

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

const measured = (name: string, value: number | string) => {
  test.info().annotations.push({ type: "measured", description: `${name} = ${value}` });
  console.log(`MEASURED|${test.info().title}|${name}|${value}`);
};

/** the box of a part that has to be on the page */
async function box(locator: Locator): Promise<{ left: number; right: number; top: number; bottom: number; width: number; height: number }> {
  const b = await locator.first().boundingBox();
  if (!b) throw new Error("not on the page");
  return { left: Math.round(b.x), right: Math.round(b.x + b.width), top: Math.round(b.y), bottom: Math.round(b.y + b.height), width: Math.round(b.width), height: Math.round(b.height) };
}

const sidewaysOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

interface Red {
  what: string;
  /** the finding it is in (F-1), when it is in one */
  finding: string | null;
  inBar: boolean;
}

/**
 * Every place in the step's work that is drawn in red: words, a filled ground, an edge, an icon. Red is the colour of
 * a legally required mosaic that is off and of an error (the Two Reds Rule), so on this screen it may stand only on
 * the finding about such a mosaic and on the decide bar's warning.
 */
const reds = (page: Page): Promise<Red[]> =>
  page.evaluate(() => {
    const isRed = (value: string) => {
      const m = /rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)/.exec(value);
      if (!m) return false;
      const [r, g, b] = [Number(m[1]), Number(m[2]), Number(m[3])];
      if (m[4] !== undefined && Number(m[4]) === 0) return false;
      // the red of words and fills, on white and on ink; and its pale ground
      return (r >= 170 && g <= 150 && b <= 150 && r - g >= 60) || (r >= 240 && g >= 200 && r - g >= 12 && r - b >= 12);
    };
    const out: { what: string; finding: string | null; inBar: boolean }[] = [];
    for (const el of document.querySelectorAll("main.case-page > .stage *")) {
      const cs = getComputedStyle(el);
      if (cs.display === "none" || cs.visibility === "hidden") continue;
      const words = [...el.childNodes].some((n) => n.nodeType === 3 && (n.textContent ?? "").trim() !== "");
      const hits = [
        words && isRed(cs.color) ? "words" : "",
        el.tagName.toLowerCase() === "svg" && isRed(cs.color) ? "icon" : "",
        isRed(cs.backgroundColor) ? "ground" : "",
        ["Top", "Right", "Bottom", "Left"].some((side) => parseFloat(cs.getPropertyValue(`border-${side.toLowerCase()}-width`)) > 0 && isRed(cs.getPropertyValue(`border-${side.toLowerCase()}-color`))) ? "edge" : "",
      ].filter(Boolean);
      if (!hits.length) continue;
      const cls = el.getAttribute("class") ?? "";
      out.push({ what: `${el.tagName.toLowerCase()}${cls ? `.${cls.trim().split(/\s+/).join(".")}` : ""} [${hits.join(" ")}]`, finding: el.closest("li.finding")?.getAttribute("data-finding") ?? null, inBar: !!el.closest(".decide-bar") });
    }
    return out;
  });

/** take off the name tag's mosaic, which the analysis judged legally required (the example's D-2) */
const releaseNameTag = (page: Page) => setMethod(page, "D-2", "keep");

test("the decide bar is the frame's own: at the window's lower edge from side to side, opaque ink, with the screen's one filled action in it", async ({ page }) => {
  await sampleToAudit(page);
  await stageIn(page);
  const bar = decideBar(page);
  await expect(bar).toBeVisible();
  for (const size of DESKTOP) {
    await page.setViewportSize(size);
    const b = await box(bar);
    measured(`${size.width}x${size.height} bar`, `x ${b.left}–${b.right}, y ${b.top}–${b.bottom}`);
    expect(b.left).toBe(0);
    expect(b.right).toBe(size.width);
    expect(b.bottom).toBe(size.height);
    // one row of controls: it does not grow into the findings
    expect(b.height).toBeLessThanOrEqual(58);
  }
  expect(await bar.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(INK);
  // one filled action on the screen, and it is the bar's
  await expect(page.locator("main .btn-primary")).toHaveCount(1);
  await expect(bar.locator(".btn-primary")).toHaveText(/출력 영상 만들기/);
  // at the end of the page the bar is still the window's lower edge: no strip of the page shows under it
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  expect((await box(bar)).bottom).toBe(DESKTOP[2].height);
});

test("what is decided so far and what is still open are said in the bar beside the action, and the action waits for all of it", async ({ page }) => {
  await sampleToAudit(page);
  const all = findings(page);
  await expect(all).toHaveCount(3);
  await expect(auditSummary(page)).toContainText("결정 0 / 3");
  await expect(auditSummary(page)).toContainText("미정 3건");
  await expect(goOn(page)).toBeDisabled();

  await applyChoice(all.nth(0)).check();
  await expect(auditSummary(page)).toContainText("결정 1 / 3");
  await expect(auditSummary(page)).toContainText("권고 적용 1");
  await expect(auditSummary(page)).toContainText("미정 2건");

  // a refusal is not decided until its reason is written, and the bar says that this is what is missing
  await rejectChoice(all.nth(1)).check();
  await expect(rejectReason(all.nth(1))).toBeVisible();
  await expect(auditSummary(page)).toContainText("결정 1 / 3");
  await expect(auditSummary(page)).toContainText("위험 수용 0");
  await expect(auditSummary(page)).toContainText("미정 1건");
  await expect(auditSummary(page)).toContainText("거부 사유 1건 필요");
  await expect(goOn(page)).toBeDisabled();
  await rejectReason(all.nth(1)).fill("진입 0.8초는 화면 밖이라 번호를 읽을 수 없음");
  await expect(auditSummary(page)).toContainText("결정 2 / 3");
  await expect(auditSummary(page)).toContainText("위험 수용 1");
  await expect(auditSummary(page)).not.toContainText("거부 사유");

  await applyChoice(all.nth(2)).check();
  await expect(auditSummary(page)).toContainText("결정 3 / 3");
  await expect(auditSummary(page)).not.toContainText("미정");
  await expect(goOn(page)).toBeEnabled();
});

test("severity is a word with a mark, in ink: nothing on the screen is red while no legally required mosaic is off", async ({ page }) => {
  await sampleToAudit(page);
  await stageIn(page);
  const words = await severity(findings(page)).allInnerTexts();
  expect(words.map((w) => w.trim())).toEqual(["심각", "보통", "낮음"]);
  // the mark counts: three bars, two, one
  expect(await severity(findings(page)).evaluateAll((tags) => tags.map((tag) => tag.querySelectorAll("svg .is-on").length))).toEqual([3, 2, 1]);
  expect((await reds(page)).map((r) => r.what)).toEqual([]);
  // nor once every choice is open: a refusal on its own is not a red thing
  await rejectChoice(findings(page).nth(0)).check();
  expect((await reds(page)).map((r) => r.what)).toEqual([]);
});

test("a finding names the target it is about with the review's own marks: its number, its treatment and the ground the treatment rests on", async ({ page }) => {
  await sampleToAudit(page);
  // the plate's range: decision D-3, a mosaic the analysis judged legally required
  const plate = findingTarget(finding(page, "번호판이 결정 구간보다 먼저 보입니다"));
  await expect(plate).toContainText("D-3");
  await expect(plate.locator(".treat.is-mosaic")).toHaveText("모자이크");
  await expect(plate.locator(".gtag")).toHaveCount(1);
  // the tattoo is not in the plan yet: the finding's own name for it, and no treatment to show
  const tattoo = findingTarget(finding(page, "문신으로 직원을 알아볼 수 있습니다"));
  await expect(tattoo).toContainText("왼팔 문신");
  await expect(tattoo).toContainText("계획에 없는 대상");
  await expect(tattoo.locator(".treat")).toHaveCount(0);
});

test("real audit choices request a fix while the current plan stays visible, including findings without a tracked range", async ({ page }) => {
  await sampleToAuditAfter(page, releaseNameTag);
  const caseId = await openCaseAs(page, (detail) => {
    detail.media = { ready: false, frame: "", proxy: "", geometry: "" };
    const tag = detail.findings.find((f: { title: string }) => f.title.includes("REQ-2"));
    detail.findings = [
      { ...tag, id: "F-1", title: "요건 REQ-2을(를) 충족하지 못합니다" },
      { ...tag, id: "F-2", title: "법적으로 필요하다고 판단한 처리(REQ-2)를 적용할 수 없습니다", ranges: [],
        recommendation: "영상을 쓰기 전에 이 대상을 직접 편집하거나, 이 상태로 쓸 수 있는지 다시 판단하세요. 시스템이 대신 적용할 수 있는 처리는 없습니다." },
      { ...tag, id: "F-3", title: "요건 REQ-1을(를) 충족하지 못합니다" },
    ];
  });
  const req = requirementRow(page, "REQ-2");
  await expect(req.getByRole("button")).toHaveText(["F-1 확인 필요", "F-2 확인 필요"]);
  await expect(requirementRow(page, "REQ-1").getByRole("button")).toHaveText("F-3 확인 필요");
  await expect(requirementRow(page, "REQ-3")).toContainText("연결된 미충족 소견 없음");
  await expect(findings(page).nth(1)).toContainText("시스템이 대신 적용할 수 있는 처리는 없습니다");
  await expect(findings(page).nth(1).getByText("소견에 기록된 구간 없음")).toBeVisible();
  await expect(findings(page).nth(1).locator(".frame-thumb, figcaption")).toHaveCount(0);
  await expect(findings(page).first().locator(".finding-still figcaption")).toBeVisible();
  for (const f of await findings(page).all()) await f.getByRole("radio", { name: "권고 반영 요청" }).check();
  await expect(req.getByRole("button")).toHaveText(["F-1 권고 반영 요청", "F-2 권고 반영 요청"]);
  await expect(auditSummary(page)).toContainText("권고 반영 요청 3 · 거부 선택 0");
  await expect(auditReleased(page)).toHaveText("현재 계획 · 법적으로 필요한 모자이크 해제 1건");
  await expect(page.getByText(/반영을 요청해도 시스템이 적용할 수 없는 처리는 위험 수용으로 기록됩니다/)).toBeVisible();
  const path = `/api/cases/${caseId}/audit`;
  await page.route(`**${path}`, (route) => route.fulfill({ json: { ok: true } }));
  const sent = page.waitForRequest((request) => request.url().endsWith(path) && request.method() === "POST");
  await goOn(page).click();
  expect((await sent).postDataJSON().resolutions).toEqual(["F-1", "F-2", "F-3"].map((findingId) => ({ findingId, action: "apply" })));
});

test("a legally required mosaic taken off in the review is still said one step later: on its finding, and in the bar until its recommendation is applied", async ({ page }) => {
  await sampleToAuditAfter(page, releaseNameTag);
  const unmet = finding(page, "REQ-2가 충족되지 않습니다");
  await expect(unmet).toHaveCount(1);
  // the same mark the review's row carried, the recommendation struck beside it, and the ground it rested on
  const target = findingTarget(unmet);
  await expect(target).toContainText("D-2");
  await expect(target.locator('[aria-label="법적으로 필요한 모자이크 해제"]')).toHaveCount(1);
  await expect(target.locator(".treat.is-released")).toContainText("유지");
  await expect(target.locator("s")).toHaveText("모자이크");
  await expect(target.locator(".gtag.is-required")).toHaveCount(1);
  await expect(target).toContainText("법적으로 필요한 모자이크 해제");

  // the bar's warning is the review's: the same words, a filled red mark, as tall as the bar's buttons
  const chip = auditReleased(page);
  await expect(chip).toHaveText("법적으로 필요한 모자이크 해제 1건");
  expect(await chip.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(RED_FILL);
  expect((await box(chip)).height).toBe((await box(goOn(page))).height);

  // red stands on that finding and on the bar's warning, and nowhere else
  const red = await reds(page);
  const id = await unmet.getAttribute("data-finding");
  expect(red.filter((r) => !r.inBar && r.finding !== id).map((r) => r.what)).toEqual([]);
  expect(red.filter((r) => r.finding === id).length).toBeGreaterThan(0);

  // the warning leads to its finding
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await chip.click();
  await expect(findingTitle(unmet)).toBeFocused();
  await expect(findingTitle(unmet)).toBeInViewport();
  // the finding lands whole: its severity, above the conclusion, is not under the work bar that stays at the top
  expect((await box(severity(unmet))).top).toBeGreaterThanOrEqual(FRAME);

  // applying the recommendation puts the mosaic back, so going on no longer leaves it off
  await applyChoice(unmet).check();
  await expect(chip).toHaveCount(0);
  // refusing keeps it off: the finding says what that leaves in the output, and the warning goes on with the action
  await rejectChoice(unmet).check();
  await expect(refusalMeans(unmet)).toContainText("법적으로 필요한 모자이크 없이 출력됩니다");
  await rejectReason(unmet).fill("명찰은 매장 안에서 이미 공개된 정보라 유지");
  for (const f of await findings(page).all()) if ((await f.getAttribute("data-finding")) !== id) await applyChoice(f).check();
  await expect(goOn(page)).toBeEnabled();
  await expect(chip).toHaveText("법적으로 필요한 모자이크 해제 1건");
});

test("a legally required mosaic made shorter in the review is counted in the bar too, and its finding says by how much", async ({ page }) => {
  await sampleToAuditAfter(page, async (p) => {
    // the employee's face (D-1) is covered from 5 s to 38 s: the first range now ends at 20 s
    await pick(p, "D-1");
    await rangeFields(p).nth(1).fill("20");
    await rangeFields(p).nth(1).blur();
  });
  const unmet = finding(page, "REQ-1가 충족되지 않습니다");
  await expect(unmet).toHaveCount(1);
  const target = findingTarget(unmet);
  await expect(target.locator(".treat.is-mosaic")).toHaveCount(1);
  await expect(target).toContainText("법적으로 필요한 모자이크 구간 축소 18.0초");
  await expect(auditReleased(page)).toHaveText("법적으로 필요한 모자이크 구간 축소 1건");
});

test("without the plan's first recommendation on record, a mask the user turned into a keep is still told by what the decision carries", async ({ page }) => {
  await sampleToAuditAfter(page, releaseNameTag);
  // a profile whose review guide is made by rule stores no first recommendation
  await openCaseAs(page, (detail) => {
    delete detail.plan.recommended;
  });
  await expect(auditReleased(page)).toHaveText("법적으로 필요한 모자이크 해제 1건");
  await expect(findingTarget(finding(page, "REQ-2가 충족되지 않습니다")).locator(".treat.is-released")).toHaveCount(1);
});

test("a requirement the audit found something about leads to that finding and follows what is decided; a requirement that is met says so with a mark", async ({ page }) => {
  await sampleToAudit(page);
  await expect(requirementRows(page)).toHaveCount(3);
  const met = requirementRow(page, "REQ-2");
  await expect(met).toContainText("충족");
  await expect(met.locator("svg")).toHaveCount(1);
  await expect(met.getByRole("button")).toHaveCount(0);

  const open = requirementRow(page, "REQ-3");
  await expect(open.getByRole("button")).toHaveText("F-2 확인 필요");
  await page.evaluate(() => window.scrollTo(0, 0));
  await open.getByRole("button").click();
  await expect(findingTitle(findingOf(page, "F-2"))).toBeFocused();
  await expect(findingTitle(findingOf(page, "F-2"))).toBeInViewport();
  // the title is not under the work bar that stays at the top
  expect((await box(findingTitle(findingOf(page, "F-2")))).top).toBeGreaterThanOrEqual(FRAME);

  await applyChoice(findingOf(page, "F-2")).check();
  await expect(open.getByRole("button")).toHaveText("F-2 권고 적용");
  // a refusal is a risk taken once its reason is written, as the decide bar counts it: until then the row says what is missing
  await rejectChoice(findingOf(page, "F-2")).check();
  await expect(open.getByRole("button")).toHaveText("F-2 거부 사유 필요");
  await expect(open.locator(".audit-req-state")).toHaveClass(/is-open/);
  await rejectReason(findingOf(page, "F-2")).fill("번호판이 흐릿해 읽을 수 없음");
  await expect(open.getByRole("button")).toHaveText("F-2 위험 수용");
  await expect(open.locator(".audit-req-state")).not.toHaveClass(/is-open/);
});

test("the first finding is on the first screen from its conclusion to its choice, with the scene beside it, at the three desktop sizes", async ({ page }) => {
  await sampleToAudit(page);
  await stageIn(page);
  const first = findings(page).first();
  for (const size of DESKTOP) {
    await page.setViewportSize(size);
    await page.evaluate(() => window.scrollTo(0, 0));
    const bar = await box(decideBar(page));
    const heading = await box(page.getByRole("heading", { name: /감사에서 확인할 사항/ }));
    const title = await box(findingTitle(first));
    const still = await box(findingStill(first));
    const choice = await box(first.getByRole("radiogroup"));
    const at = `${size.width}x${size.height}`;
    measured(`${at} work top`, heading.top);
    measured(`${at} first finding title`, `${title.top}–${title.bottom}`);
    measured(`${at} first finding choice`, `${choice.top}–${choice.bottom}`);
    measured(`${at} bar top`, bar.top);
    expect(heading.top).toBeGreaterThanOrEqual(FRAME);
    expect(heading.top).toBeLessThanOrEqual(WORK_AREA_TOP);
    expect(choice.bottom).toBeLessThanOrEqual(bar.top);
    // the scene stands beside the words it is about, not under them
    expect(still.left).toBeGreaterThanOrEqual(title.right - 1);
    expect(still.top).toBeLessThan(choice.top);
    // the column to read stays a column: not wider than the measure the step's screens share
    expect((await box(first)).width).toBeLessThanOrEqual(860);
  }
});

test("the labelled lines of every finding share one label column, and no scene pushes a line out of it", async ({ page }) => {
  await sampleToAudit(page);
  await stageIn(page);
  const lefts = await page.locator("li.finding .finding-label").evaluateAll((labels) => labels.map((label) => [Math.round(label.getBoundingClientRect().left), Math.round((label.nextElementSibling as HTMLElement).getBoundingClientRect().left)]));
  expect(lefts.length).toBeGreaterThanOrEqual(9);
  expect(new Set(lefts.map(([label]) => label)).size, "the labels start at one x").toBe(1);
  expect(new Set(lefts.map(([, content]) => content)).size, "what they label starts at one x").toBe(1);
  // the labels are names, not clauses
  const said = new Set(await page.locator("li.finding .finding-label").allInnerTexts());
  expect([...said].sort()).toEqual(["결정", "권고", "근거", "대상"].sort());
});

test("twelve findings: the bar stays at the window's edge, counts them all, and nothing spills", async ({ page }) => {
  await sampleToAudit(page);
  await openCaseAs(page, (detail) => {
    const base: Record<string, unknown>[] = detail.findings;
    detail.findings = Array.from({ length: 12 }, (_, i) => ({ ...base[i % base.length], id: `F-${i + 1}` }));
  });
  await expect(findings(page)).toHaveCount(12);
  await expect(page.getByRole("heading", { name: "감사에서 확인할 사항 12건" })).toBeVisible();
  await expect(auditSummary(page)).toContainText("결정 0 / 12");
  expect((await box(decideBar(page))).bottom).toBe(900);
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  await applyAll(page);
  await expect(auditSummary(page)).toContainText("결정 12 / 12");
  await expect(goOn(page)).toBeEnabled();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
});

const LONG_TITLE = "법적으로 필요하다고 판단한 처리(REQ-1)를 적용할 수 없고 같은 사람의 다른 구간에서도 식별 단서가 남아 있어 출력 영상을 그대로 쓰기 어렵습니다";
const LONG_TARGET = "인터뷰에 응한 직원의 왼팔 안쪽에 있는 영문 필기체 문자 문신과 그 아래의 작은 그림";

/** the example's first finding with everything long: its title, its text, the target's name, the recommendation and six grounds */
function longFinding(detail: Record<string, any>): void {
  const f = detail.findings[0];
  f.title = LONG_TITLE;
  f.detail = "검토에서 바뀐 계획이 이 대상의 필요한 구간을 처리하지 않습니다. ".repeat(9).trim();
  f.targetLabel = LONG_TARGET;
  f.recommendation = "영상을 쓰기 전에 이 대상을 직접 편집하거나, 이 상태로 쓸 수 있는지 다시 판단하세요. 시스템이 대신 적용할 수 있는 처리는 없습니다. ".repeat(3).trim();
  const more = (label: string, authority: number, tag: string) => (f.citations as Record<string, unknown>[]).map((c, i) => ({ ...c, id: `${String(c.id)}-${tag}${i}`, label, authority, note: tag === "r" ? undefined : c.note }));
  f.citations = [...f.citations, ...more("개인정보보호위원회 제2023-107-017호 별지 2.가. 영상정보의 처리와 정보주체의 권리에 관한 결정", 2, "d"), ...more("대법원 2021다219116 판결요지 [1]", 2, "r")];
}

/** what of a finding is cut off: an ellipsis, a clamp, or words wider than a box that hides what does not fit */
const cut = (f: Locator): Promise<string[]> =>
  f.evaluate((root) => {
    const out: string[] = [];
    for (const el of root.querySelectorAll<HTMLElement>("*")) {
      if (el.closest(".finding-still, .sr-only") || el.classList.contains("sr-only")) continue;
      const cs = getComputedStyle(el);
      const name = `${el.tagName.toLowerCase()}.${el.className}`;
      if (cs.textOverflow === "ellipsis" || cs.getPropertyValue("-webkit-line-clamp") !== "none") out.push(`${name}: set to be cut`);
      else if (cs.overflowX !== "visible" && el.scrollWidth > el.clientWidth + 1) out.push(`${name}: ${el.scrollWidth} in ${el.clientWidth}`);
      else if (el.getBoundingClientRect().right > root.getBoundingClientRect().right + 1) out.push(`${name}: runs out of the finding`);
    }
    return out;
  });

test("a long finding is shown whole: nothing is cut, clamped or pushed out of its column, on a laptop and on a phone", async ({ page }) => {
  await sampleToAudit(page);
  await openCaseAs(page, longFinding);
  const long = finding(page, LONG_TITLE);
  await expect(long).toHaveCount(1);
  await expect(findingTarget(long)).toContainText(LONG_TARGET);
  await expect(long.locator(".ground")).toHaveCount(6);
  for (const size of [{ width: 1280, height: 720 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(size);
    expect(await cut(long), `${size.width} wide`).toEqual([]);
    expect(await sidewaysOverflow(page), `${size.width} wide`).toBeLessThanOrEqual(0);
    measured(`${size.width} wide: the long finding's height`, (await box(long)).height);
  }
});

test("at 390 px nothing spills sideways, as found and with a legally required mosaic off; the bar's parts each stay whole", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await sampleToAuditAfter(page, releaseNameTag);
  await auditReleased(page).waitFor();
  const over = await sidewaysOverflow(page);
  measured("overflow", over);
  expect(over).toBeLessThanOrEqual(0);
  const bar = await box(decideBar(page));
  measured("bar", `${bar.top}–${bar.bottom}`);
  expect(bar.bottom).toBe(844);
  for (const part of [auditSummary(page), auditReleased(page), goOn(page), backToPlan(page)]) {
    const b = await box(part);
    expect(b.left).toBeGreaterThanOrEqual(0);
    expect(b.right).toBeLessThanOrEqual(390);
  }
  // the bar leaves the findings most of the screen
  expect(bar.height).toBeLessThanOrEqual(844 * 0.4);
});

test("an audit with nothing found says so, and the action goes on without decisions", async ({ page }) => {
  await sampleToAudit(page);
  await openCaseAs(page, (detail) => {
    detail.findings = [];
  });
  await expect(page.getByRole("heading", { name: "감사에서 확인할 사항이 없습니다" })).toBeVisible();
  await expect(findings(page)).toHaveCount(0);
  await expect(auditSummary(page)).toContainText("감사 소견 없음");
  await expect(goOn(page)).toBeEnabled();
  await expect(requirementRows(page).filter({ hasText: "충족" })).toHaveCount(3);
});

test("a submission that fails says so in the bar, keeps every choice, and can be sent again", async ({ page }) => {
  await sampleToAudit(page);
  await applyAll(page);
  let fail = true;
  await page.route("**/api/cases/*/audit", (route) => (fail ? route.fulfill({ status: 500, json: { detail: "감사 결정을 반영하지 못했습니다." } }) : route.fallback()));
  await goOn(page).click();
  const alert = decideBar(page).getByRole("alert");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/반영하지 못했습니다|500/);
  for (const f of await findings(page).all()) await expect(applyChoice(f)).toBeChecked();
  await expect(auditSummary(page)).toContainText("결정 3 / 3");
  await expect(goOn(page)).toBeEnabled();
  // the bar is still one bar at the window's edge with the message in it
  expect((await box(decideBar(page))).bottom).toBe(900);
  fail = false;
  await goOn(page).click();
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toHaveCount(0, { timeout: 60_000 });
});

test("while the decisions are being sent the action shows it and neither way out can be pressed twice", async ({ page }) => {
  await sampleToAudit(page);
  await applyAll(page);
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/cases/*/audit", async (route) => {
    await held;
    await route.fallback();
  });
  await goOn(page).click();
  await expect(goOn(page)).toBeDisabled();
  await expect(goOn(page).locator(".spinner")).toHaveCount(1);
  await expect(backToPlan(page)).toBeDisabled();
  release();
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toHaveCount(0, { timeout: 60_000 });
});

test("going back to the plan is offered once: the second audit has no way back, and says nothing about one", async ({ page }) => {
  test.setTimeout(90_000);
  await sampleToAudit(page);
  await expect(backToPlan(page)).toBeEnabled();
  await backToPlan(page).click();
  await page.getByRole("button", { name: "감사 요청" }).waitFor({ timeout: 60_000 });
  await stageIn(page);
  await page.getByRole("button", { name: "감사 요청" }).click();
  await page.getByRole("heading", { name: /감사에서 확인할 사항/ }).waitFor({ timeout: 60_000 });
  await expect(findings(page)).toHaveCount(3);
  await expect(backToPlan(page)).toHaveCount(0);
  await expect(goOn(page)).toBeDisabled();
});
