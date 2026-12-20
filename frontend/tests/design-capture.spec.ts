// Not a test of behaviour: photographs of the screens on the mock backend, in the same framing every time, so a
// screen can be compared before and after a change (design 46). It runs only when asked:
//
//   PRIVFRAME_CAPTURE_DIR=<folder> PRIVFRAME_E2E_REAL=0 npx playwright test --project=capture
//
// Per screen: the first screen at 1440×900 (what is seen without scrolling), the same with everything blurred (the
// check of whether the product can be told apart once the words are gone), and the whole page.
import fs from "node:fs";
import path from "node:path";
import { type Page, test } from "@playwright/test";
import {
  auditReleased,
  finding,
  finishedDemoRun,
  refusalMeans,
  rejectChoice,
  longQuestion,
  openCaseAs,
  peopleCheck,
  perPersonQuestions,
  releaseChip,
  sampleToAudit,
  sampleToAuditAfter,
  sampleToIdentity,
  sampleToQuestions,
  sampleToResult,
  sampleToResultReleased,
  sampleToReview,
  sampleToReviewOfMany,
  secondRound,
  setMethod,
  sixQuestions,
  // fork home (design 46, stage 5)
  MANY_CASES,
  WAITING,
  bodySent,
  chosenSource,
  homeWithCases,
  newCase,
  pauseNotice,
  progressTitle,
  recentRows,
  reportsBodySent,
} from "./helpers";

const DIR = process.env.PRIVFRAME_CAPTURE_DIR ?? "";
const SIZES = [
  { width: 1280, height: 720 },
  { width: 1920, height: 1080 },
];

test.use({ viewport: { width: 1440, height: 900 } });
test.describe.configure({ mode: "parallel" });

test.beforeAll(() => {
  if (DIR) fs.mkdirSync(DIR, { recursive: true });
});

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

const file = (name: string) => path.join(DIR, `${name}.png`);

/** first screen, blurred first screen, whole page; `sizes` adds the first screen at the other desktop sizes */
async function shoot(page: Page, name: string, { sizes = false }: { sizes?: boolean } = {}): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(400); // fonts, stills and the first frame of the player
  await page.screenshot({ path: file(`${name}-1440x900`), animations: "disabled" });
  await page.screenshot({ path: file(`${name}-full`), fullPage: true, animations: "disabled" });
  const blur = await page.addStyleTag({ content: "body { filter: blur(7px) !important; }" });
  await page.screenshot({ path: file(`${name}-1440x900-blur`), animations: "disabled" });
  await blur.evaluate((el) => (el as Element).remove());
  if (sizes) {
    for (const size of SIZES) {
      await page.setViewportSize(size);
      await page.waitForTimeout(200);
      await page.screenshot({ path: file(`${name}-${size.width}x${size.height}`), animations: "disabled" });
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  }
}

test("service: home", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).waitFor();
  await shoot(page, "s1-home");
});

test("service: identity", async ({ page }) => {
  await sampleToIdentity(page);
  await shoot(page, "s2-identity", { sizes: true });
});

test("service: questions", async ({ page }) => {
  await sampleToQuestions(page);
  await shoot(page, "s3-questions", { sizes: true });
  await shootPhone(page, "s3-questions");
});

// Design 46, stage 4 (fork answers): the states of the two answer screens the example does not open in.
const PHONE = { width: 390, height: 844 };
const SAVE_FAILED = { status: 500, json: { detail: "답을 저장하지 못했습니다. 잠시 뒤 다시 시도하세요." } };

/** the first screen and the whole page on a phone, then back to the desktop size */
async function shootPhone(page: Page, name: string): Promise<void> {
  await page.setViewportSize(PHONE);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(300);
  await page.screenshot({ path: file(`${name}-390x844`), animations: "disabled" });
  await page.screenshot({ path: file(`${name}-390-full`), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 900 });
}

test("service: identity, chosen, refused by the server, with nothing to confirm, on a phone", async ({ page }) => {
  await sampleToIdentity(page);
  await shootPhone(page, "s2-identity");
  await page.getByLabel("같은 사람", { exact: true }).check();
  await shoot(page, "s2-identity-chosen");
  await page.route("**/api/cases/*/identity", (route) => route.fulfill(SAVE_FAILED));
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await page.getByRole("alert").waitFor();
  await shoot(page, "s2-identity-error");
  await page.unroute("**/api/cases/*/identity");
  await openCaseAs(page, (detail) => {
    detail.identity = null;
  });
  await shoot(page, "s2-identity-empty");
});

test("service: questions, answered and refused by the server", async ({ page }) => {
  await sampleToQuestions(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="unknown"]').check();
  await page.locator('input[name="q-Q3"][value="later"]').check();
  await page.locator("details.qcard-grounds summary").first().click();
  await shoot(page, "s3-questions-answered");
  await page.route("**/api/cases/*/answers", (route) => route.fulfill(SAVE_FAILED));
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await page.getByRole("alert").waitFor();
  await shoot(page, "s3-questions-error");
});

for (const [name, alter] of [
  ["people", perPersonQuestions],
  ["six", sixQuestions],
  ["long", longQuestion],
  ["second", secondRound],
  ["check", peopleCheck],
] as const) {
  test(`service: questions, ${name}`, async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, alter);
    if (name === "people") {
      await page.locator('input[name="q-Q5"]').first().check();
      await page.locator('input[name="q-Q6"][value="other"]').check();
      await page.locator(".other-text input").fill("촬영 현장에서 구두로 동의를 받았습니다");
    }
    if (name === "check") await page.locator("details.pcard-others summary").click();
    await shoot(page, `s3-questions-${name}`, { sizes: name === "people" });
    if (name === "people" || name === "long") await shootPhone(page, `s3-questions-${name}`);
  });
}

/** the page has stopped scrolling (a warning that appears is brought into view with a glide) */
async function atRest(page: Page): Promise<void> {
  let last = -1;
  for (let i = 0; i < 40; i += 1) {
    const now = await page.evaluate(() => window.scrollY);
    if (now === last) return;
    last = now;
    await page.waitForTimeout(120);
  }
}

test("service: review, as proposed and with a required mosaic released", async ({ page }) => {
  await sampleToReview(page);
  await shoot(page, "s4-review", { sizes: true });
  await setMethod(page, "D-2", "keep");
  await releaseChip(page).waitFor();
  await atRest(page);
  await shoot(page, "s5-review-released");
  // what is on the screen the moment the mosaic is taken off, at each size: the page as it comes to rest, not its top
  for (const size of [...SIZES, { width: 1440, height: 900 }]) {
    await page.getByRole("button", { name: "모두 되돌리기" }).click();
    await page.setViewportSize(size);
    await page.evaluate(() => window.scrollTo(0, 0));
    await setMethod(page, "D-2", "keep");
    await releaseChip(page).waitFor();
    await atRest(page);
    await page.screenshot({ path: file(`s5-review-released-rest-${size.width}x${size.height}`), animations: "disabled" });
  }
});

test("service: review with 20 targets (synthetic)", async ({ page }) => {
  await sampleToReviewOfMany(page);
  await shoot(page, "s5b-review-many", { sizes: true });
});

/** the first screen and the whole page on a phone (390 wide) */
async function onPhone(page: Page, name: string): Promise<void> {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(300);
  await page.screenshot({ path: file(`${name}-390x844`), animations: "disabled" });
  await page.screenshot({ path: file(`${name}-390-full`), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 900 });
}

test("service: audit", async ({ page }) => {
  await sampleToAudit(page);
  await shoot(page, "s6-audit", { sizes: true });
  await onPhone(page, "s6-audit");
});

// Design 46, stage 4: one step after a legally required mosaic was taken off in the review. The audit's finding about
// it and the decide bar carry the review's warning; refusing that finding says what the output is left without.
test("service: audit, with a required mosaic released in the review", async ({ page }) => {
  await sampleToAuditAfter(page, (p) => setMethod(p, "D-2", "keep"));
  await auditReleased(page).waitFor();
  await shoot(page, "s6b-audit-released", { sizes: true });
  await onPhone(page, "s6b-audit-released");
  const unmet = finding(page, "REQ-2가 충족되지 않습니다");
  await rejectChoice(unmet).check();
  await refusalMeans(unmet).waitFor();
  // the bar's warning leads to the finding: the page as it comes to rest there
  await auditReleased(page).click();
  await atRest(page);
  await page.screenshot({ path: file("s6c-audit-refused-1440x900"), animations: "disabled" });
});

test("service: result", async ({ page }) => {
  await sampleToResult(page);
  await shoot(page, "s7-result", { sizes: true });
});

test("lab: runs, one run, experiments, profiles, model candidates, datasets", async ({ page, request }) => {
  await page.goto("/lab/runs");
  await page.locator("table tbody tr").first().waitFor();
  await shoot(page, "l1-runs");
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}`);
  await page.locator('.react-flow__node[data-id="report"] .st-done').waitFor();
  await shoot(page, "l2-topology");
  for (const [name, url] of [["l3-experiments", "/lab/experiments"], ["l4-profiles", "/lab/profiles"], ["l5-catalog", "/lab/catalog"], ["l6-datasets", "/lab/datasets"]] as const) {
    await page.goto(url);
    await page.locator("table tbody tr, .empty-state").first().waitFor();
    await page.waitForTimeout(600); // the lists fill in after the frame is up (the event stream keeps the network busy)
    await shoot(page, name);
  }
});

// Design 46, stage 2: the frame on the screens that wait (progress), on a phone, and the specimen of tokens and parts.
test("service: progress, and the frame on a phone", async ({ page, request }) => {
  await request.post("/api/lab/settings", { data: { speed: 1 } });
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).click();
  await page.getByRole("button", { name: "분석 시작" }).click();
  await page.locator(".workbar").waitFor();
  await page.waitForTimeout(1500);
  await shoot(page, "s0-analyzing", { sizes: true });
  await request.post("/api/lab/settings", { data: { speed: 8 } });
  await page.getByRole("heading", { name: /같은 사람인가요/ }).waitFor({ timeout: 90_000 });
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await page.getByRole("heading", { name: /판단에 필요한 사실/ }).waitFor({ timeout: 90_000 });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: file("s3-questions-390x844"), animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("foundations: the specimen", async ({ page }) => {
  await page.goto("/design/parts");
  await page.locator(".workbar").first().waitFor();
  await shoot(page, "p-parts");
});

// Design 46, stage 1: the looks under comparison (/design). `bare` leaves the development switcher out of the picture.
for (const look of ["a", "b", "c"]) {
  test(`looks: ${look}`, async ({ page }) => {
    for (const [name, url] of [["review", "review?bare=1"], ["released", "review?state=released&bare=1"], ["many", "review?state=many&bare=1"], ["result", "result?bare=1"], ["home", "home?bare=1"]] as const) {
      await page.goto(`/design/${look}/${url}`);
      await page.locator(".dz-main").waitFor();
      await shoot(page, `d-${look}-${name}`, { sizes: name === "review" });
    }
  });
}

test("looks: the compare page", async ({ page }) => {
  await page.goto("/design");
  await page.locator(".dz-compare").waitFor();
  await page.waitForTimeout(1500); // the three live previews
  await shoot(page, "d-compare");
});

// Design 46, stage 5 (fork home): the home in its states, the screens of a case that waits, a page that is not there.
test("stage 5: the home in its states", async ({ page }) => {
  await homeWithCases(page, []);
  await shoot(page, "s1-home-empty", { sizes: true });
  await homeWithCases(page, MANY_CASES);
  await shoot(page, "s1-home-many", { sizes: true });
  await page.getByRole("button", { name: /나머지 \d+건/ }).click();
  await recentRows(page).nth(11).waitFor();
  await page.screenshot({ path: file("s1-home-many-open-full"), fullPage: true, animations: "disabled" });
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "회의록.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await newCase(page).getByRole("alert").waitFor();
  await page.screenshot({ path: file("s1-home-refused-1440x900"), animations: "disabled" });
  await newCase(page).getByRole("button", { name: /예시 영상/ }).click();
  await chosenSource(page).waitFor();
  await page.waitForTimeout(300);
  await page.screenshot({ path: file("s1-home-chosen-1440x900"), animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  await homeWithCases(page, MANY_CASES);
  await page.waitForTimeout(300);
  await page.screenshot({ path: file("s1-home-many-390x844"), animations: "disabled" });
  await page.screenshot({ path: file("s1-home-many-390-full"), fullPage: true, animations: "disabled" });
});

test("stage 5: an upload that is with the server, and one it refused", async ({ page }) => {
  await page.route("**/api/config", (route) => route.fulfill({ json: { backend: "real", sampleAvailable: false } }));
  let answer: () => void = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route("**/api/cases", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    await held;
    await route.fulfill({ status: 413, json: { detail: "영상이 5분을 넘습니다. 5분 이하로 잘라서 올려 주세요." } });
  });
  await reportsBodySent(page);
  await page.goto("/");
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "매장 홍보 영상 2차.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") });
  await newCase(page).getByRole("button", { name: "분석 시작" }).click();
  await newCase(page).locator(".upload-progress").waitFor();
  await page.waitForTimeout(400);
  await page.screenshot({ path: file("s1-home-uploading-1440x900"), animations: "disabled" });
  await bodySent(page);
  await newCase(page).locator(".upload-progress", { hasText: "올렸습니다" }).waitFor();
  await page.waitForTimeout(400);
  await page.screenshot({ path: file("s1-home-sent-1440x900"), animations: "disabled" });
  answer();
  await newCase(page).getByRole("alert").waitFor();
  await page.screenshot({ path: file("s1-home-upload-refused-1440x900"), animations: "disabled" });
});

test("stage 5: the screens of a case that waits", async ({ page }) => {
  await sampleToReview(page);
  for (const state of ["analyzing", "legal", "auditing", "rendering"] as const) {
    await openCaseAs(page, WAITING[state]);
    await progressTitle(page).waitFor();
    await shoot(page, `s0-wait-${state}`, { sizes: state === "legal" || state === "rendering" });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: file("s0-wait-rendering-390x844"), animations: "disabled" });
  await page.screenshot({ path: file("s0-wait-rendering-390-full"), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await openCaseAs(page, WAITING.paused);
  await pauseNotice(page).waitFor();
  await shoot(page, "s0-paused", { sizes: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: file("s0-paused-390x844"), animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await openCaseAs(page, (d) => {
    WAITING.paused(d);
    Object.assign(d, { pauseReason: "budget", costUsd: 0.3021, costCapUsd: 0.3 });
  });
  await page.getByLabel("새 비용 상한 (USD)").waitFor();
  await page.screenshot({ path: file("s0-paused-budget-1440x900"), animations: "disabled" });
});

test("stage 5: a page that does not exist", async ({ page }) => {
  await page.goto("/no/such/page");
  await page.getByRole("heading", { level: 1, name: "없는 페이지입니다" }).waitFor();
  await page.locator(".app-header").waitFor();
  await shoot(page, "s9-not-found");
});

/* ---------- fork `result` (design 46, stage 5): the result in its other states, and on a phone ---------- */

/* shootPhone (the first screen and the whole page on a phone) is defined above, in the answers block. */

test("service: result with a required mosaic released, folded and opened", async ({ page }) => {
  await sampleToResultReleased(page, { narrow: true });
  await shoot(page, "s7b-result-released", { sizes: true });
  await shootPhone(page, "s7b-result-released");
  await page.getByRole("button", { name: "모두 펼치기" }).click();
  await page.waitForTimeout(200);
  await page.screenshot({ path: file("s7b-result-released-open-full"), fullPage: true, animations: "disabled" });
});

test("service: result with a failed verification", async ({ page }) => {
  await sampleToResult(page);
  await openCaseAs(page, (detail) => {
    Object.assign(detail, { status: "FAILED", error: "출력 검증 실패: 프레임 수" });
    detail.report.verification[0].verdict = "fail";
  });
  await page.getByRole("heading", { name: "출력 검증에 실패한 항목이 있습니다" }).waitFor();
  await shoot(page, "s7c-result-failed");
});

test("service: partial result", async ({ page }) => {
  await sampleToReview(page);
  await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "review_guide", report: null }));
  await page.getByRole("heading", { name: "요청한 구간까지만 실행한 실험용 실행입니다" }).waitFor();
  await shoot(page, "s7d-partial");
  await shootPhone(page, "s7d-partial");
});
