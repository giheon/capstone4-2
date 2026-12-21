// Accessibility, screen by screen, on the mock backend (design 46): axe-core's WCAG 2.2 A and AA rules.
//
// The target is no violation on any screen. KNOWN is what each screen breaks today, so the list can only get
// shorter: a rule that is not in it fails the test, and so does a rule in it that the screen no longer breaks
// (take it out when a stage fixes it). axe finds only what a program can find; the checks made by hand are in
// docs/history/design/46-frontend-redesign.md.
import AxeBuilder from "@axe-core/playwright";
import { type Page, expect, test } from "@playwright/test";
import {
  applyAll,
  auditReleased,
  caseSentences,
  caseSummary,
  contrast,
  decideBar,
  finding,
  findings,
  finishedDemoRun,
  goOn,
  refusalMeans,
  rejectChoice,
  rejectReason,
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
  setMethod,
  transitionsDone,
  // fork home (design 46, stage 5)
  WAITING,
  chosenSource,
  newCase,
  pauseNotice,
  progressTitle,
} from "./helpers";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Remaining short targets in a time-scaled track. */
const KNOWN: Record<string, string[]> = {
  "lab-topology": ["target-size"],
};

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

async function check(page: Page, screen: string): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  for (const v of violations) console.log(`A11Y|${screen}|${v.id}|${v.impact}|${v.nodes.length}|${v.nodes[0]?.target.join(" ")}`);
  test.info().annotations.push({ type: "violations", description: violations.map((v) => `${v.id} ×${v.nodes.length}`).join(", ") || "none" });
  const found = violations.map((v) => v.id).sort();
  const known = [...(KNOWN[screen] ?? [])].sort();
  const detail = violations.map((v) => `  ${v.id} (${v.impact}, ${v.nodes.length} places): ${v.help}\n    ${v.nodes[0]?.target.join(" ")}`).join("\n");
  if (screen === "lab-topology") {
    const small = violations.find((v) => v.id === "target-size")?.nodes ?? [];
    expect(small.filter((node) => !/class="[^"]*\btl-bar\b/.test(node.html)).map((node) => node.target)).toEqual([]);
  }
  expect(found.filter((id) => !known.includes(id)), `${screen} breaks rules that are not in KNOWN:\n${detail}`).toEqual([]);
  expect(known.filter((id) => !found.includes(id)), `${screen} no longer breaks these rules: take them out of KNOWN`).toEqual([]);
}

test("service: home", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).waitFor();
  await check(page, "home");
});

// Design 46, stage 4 (fork answers): the two answer screens in the states they can be in, not only as they open.
const SAVE_FAILED = { status: 500, json: { detail: "답을 저장하지 못했습니다. 잠시 뒤 다시 시도하세요." } };

test("service: identity", async ({ page }) => {
  await sampleToIdentity(page);
  await check(page, "identity");
  // a choice made (the bar says it and the action is on), then the server refusing it (the error in the bar)
  await page.getByLabel("같은 사람", { exact: true }).check();
  await transitionsDone(page);
  await check(page, "identity-chosen");
  await page.route("**/api/cases/*/identity", (route) => route.fulfill(SAVE_FAILED));
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await page.getByRole("alert").waitFor();
  await check(page, "identity-error");
});

test("service: identity with nothing to confirm", async ({ page }) => {
  await sampleToIdentity(page);
  await openCaseAs(page, (detail) => {
    detail.identity = null;
  });
  await check(page, "identity-empty");
});

test("service: questions", async ({ page }) => {
  await sampleToQuestions(page);
  await check(page, "questions");
  // answered, put off and unknown, with a question's grounds unfolded; then the server refusing the answers
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="unknown"]').check();
  await page.locator('input[name="q-Q3"][value="later"]').check();
  await page.locator("details.qcard-grounds summary").first().click();
  await transitionsDone(page);
  await check(page, "questions-answered");
  await page.route("**/api/cases/*/answers", (route) => route.fulfill(SAVE_FAILED));
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await page.getByRole("alert").waitFor();
  await check(page, "questions-error");
});

test("service: questions asked of several people, with an answer typed", async ({ page }) => {
  await sampleToQuestions(page);
  await openCaseAs(page, perPersonQuestions);
  await page.locator('input[name="q-Q5"]').first().check();
  await page.locator('input[name="q-Q6"][value="other"]').check();
  await page.locator(".other-text input").fill("촬영 현장에서 구두로 동의를 받았습니다");
  await transitionsDone(page);
  await check(page, "questions-people");
  // axe checks text contrast. These boundaries identify the controls against their actual surfaces.
  for (const selector of [".other-text .input", ".choice:not(.is-checked)", ".choice-quiet:not(.is-checked)", ".app-header .btn-secondary"]) {
    const colours = await page.locator(selector).first().evaluate((el) => {
      let surface: Element | null = el;
      while (surface && getComputedStyle(surface).backgroundColor === "rgba(0, 0, 0, 0)") surface = surface.parentElement;
      return [getComputedStyle(el).borderTopColor, getComputedStyle(surface!).backgroundColor];
    });
    expect(contrast(colours[0], colours[1]), selector).toBeGreaterThanOrEqual(3);
  }
});

test("service: the people check before the analysis", async ({ page }) => {
  await sampleToQuestions(page);
  await openCaseAs(page, peopleCheck);
  await page.locator("details.pcard-others summary").click();
  await check(page, "questions-check");
});

test("service: review, as proposed and with a required mosaic released", async ({ page }) => {
  await sampleToReview(page);
  // the case's summary is opened: its sentences are part of the screen, and are checked with the rest of it
  await caseSummary(page).locator("summary").click();
  await caseSentences(page).waitFor();
  await check(page, "review");
  await setMethod(page, "D-2", "keep");
  await releaseChip(page).waitFor();
  await check(page, "review-released");
});

test("service: review with 20 targets", async ({ page }) => {
  await sampleToReviewOfMany(page);
  await check(page, "review-many");
  await page.setViewportSize({ width: 390, height: 844 });
  await check(page, "review-many-phone");
});

test("service: audit, as found, while a recommendation is refused, and after a submission failed", async ({ page }) => {
  await sampleToAudit(page);
  await check(page, "audit");
  // refusing opens the reason field under the finding and the bar says a reason is missing
  await rejectChoice(findings(page).first()).check();
  await rejectReason(findings(page).first()).waitFor();
  await check(page, "audit-refusing");
  // a submission that fails puts its message in the bar
  await applyAll(page);
  await page.route("**/api/cases/*/audit", (route) => route.fulfill({ status: 500, json: { detail: "감사 결정을 반영하지 못했습니다." } }));
  await goOn(page).click();
  await decideBar(page).getByRole("alert").waitFor();
  await check(page, "audit-failed");
});

test("service: audit with a legally required mosaic released in the review, as found and refused", async ({ page }) => {
  await sampleToAuditAfter(page, (p) => setMethod(p, "D-2", "keep"));
  await auditReleased(page).waitFor();
  await check(page, "audit-released");
  const unmet = finding(page, "REQ-2가 충족되지 않습니다");
  await rejectChoice(unmet).check();
  await refusalMeans(unmet).waitFor();
  await check(page, "audit-released-refused");
});

test("service: result", async ({ page }) => {
  await sampleToResult(page);
  await check(page, "result");
});

test("lab: runs", async ({ page }) => {
  await page.goto("/lab/runs");
  await page.locator("table tbody tr").first().waitFor();
  await check(page, "lab-runs");
});

test("lab: one run", async ({ page, request }) => {
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator('.react-flow__node[data-id="report"] .st-done').waitFor();
  await check(page, "lab-topology");
});

for (const [screen, url] of [["lab-experiments", "/lab/experiments"], ["lab-profiles", "/lab/profiles"], ["lab-catalog", "/lab/catalog"], ["lab-datasets", "/lab/datasets"]] as const) {
  test(`lab: ${screen.slice(4)}`, async ({ page }) => {
    await page.goto(url);
    await page.locator("table tbody tr, .empty-state").first().waitFor();
    await page.waitForTimeout(600); // the lists fill in after the frame is up
    await check(page, screen);
  });
}

// Design 46, stage 6: the Lab's other states. A section experiment with a run opened against the base, an
// evaluation experiment, the builder of a section experiment, a new profile, the catalog with a list of profiles
// opened, and the profile page on a phone with its list opened.
test("lab: a section experiment with a run opened", async ({ page }) => {
  await page.goto("/lab/experiments/sx_seed_vlm_3a9f");
  await page.locator(".sx-compare tbody tr").first().waitFor();
  await page.locator(".sx-runs tbody tr", { hasText: "Qwen3-VL-8B" }).getByRole("button", { name: /자세히$/ }).click();
  await page.locator(".run-detail .only-diff").waitFor();
  await check(page, "lab-experiment");
});

test("lab: an evaluation experiment", async ({ page }) => {
  const list = (await (await page.request.get("/api/lab/experiments")).json()) as { id: string; kind: string }[];
  await page.goto(`/lab/experiments/pipeline/${list.find((x) => x.kind === "computed")!.id}`);
  await page.locator(".measure-table tbody tr").first().waitFor();
  await check(page, "lab-pipeline");
});

for (const [screen, url, ready] of [
  ["lab-builder", "/lab/experiments/new", ".sx-builder"],
  ["lab-profile-new", "/lab/profiles/new?base=baseline-v2", ".editor"],
] as const) {
  test(`lab: ${screen.slice(4)}`, async ({ page }) => {
    await page.goto(url);
    await page.locator(ready).first().waitFor();
    await page.waitForTimeout(600);
    await check(page, screen);
  });
}

test("lab: the catalog with the profiles of a candidate opened", async ({ page }) => {
  await page.goto("/lab/catalog");
  await page.locator(".used-by-toggle").first().click();
  await page.locator(".used-by-list").first().waitFor();
  await check(page, "lab-catalog-open");
});

test("lab: the profile page on a phone, its list opened", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/lab/profiles");
  await page.getByRole("button", { name: /^프로필 목록/ }).click();
  await page.locator(".profile-nav .profile-row").first().waitFor();
  await check(page, "lab-profiles-phone");
});

// Design 46, stage 1: the looks under comparison (/design) have no KNOWN entry: they start without a violation.
for (const look of ["a", "b", "c"]) {
  test(`looks: ${look}`, async ({ page }) => {
    for (const [name, url] of [["review", "review"], ["released", "review?state=released"], ["many", "review?state=many"], ["result", "result"], ["home", "home"]] as const) {
      await page.goto(`/design/${look}/${url}`);
      await page.locator(".dz-main").waitFor();
      await page.locator(".dz-player .player-frame, .dz-home-main").first().waitFor();
      await check(page, `look-${look}-${name}`);
    }
  });
}

// Design 46, stage 2: the specimen of tokens and standard parts, drawn by the service's own sheets. No KNOWN entry.
test("foundations: the specimen of tokens and parts", async ({ page }) => {
  await page.goto("/design/parts");
  await page.getByRole("heading", { level: 1, name: "기반 견본" }).waitFor();
  await check(page, "parts");
});

test("looks: the compare page", async ({ page }) => {
  await page.goto("/design");
  await page.locator(".dz-compare").waitFor();
  await page.frameLocator("iframe").first().locator(".dz-detail").waitFor();
  await check(page, "look-compare");
});

// Design 46, stage 5 (fork home): the home in its states, the screens of a case that waits, a page that is not
// there. No KNOWN entry.
test("service: home with a chosen video and a refused file", async ({ page }) => {
  await page.goto("/");
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "회의록.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await newCase(page).getByRole("alert").waitFor();
  await check(page, "home-refused");
  await newCase(page).getByRole("button", { name: /예시 영상/ }).click();
  await chosenSource(page).waitFor();
  await check(page, "home-chosen");
});

test("service: a case that waits (analysis, legal judgment, audit, rendering, paused)", async ({ page }) => {
  await sampleToReview(page);
  for (const state of ["analyzing", "legal", "auditing", "rendering"] as const) {
    await openCaseAs(page, WAITING[state]);
    await progressTitle(page).waitFor();
    await check(page, `progress-${state}`);
  }
  await openCaseAs(page, WAITING.paused);
  await pauseNotice(page).waitFor();
  await check(page, "paused");
  await openCaseAs(page, (d) => {
    WAITING.paused(d);
    Object.assign(d, { pauseReason: "budget", costUsd: 0.3021, costCapUsd: 0.3 });
  });
  await page.getByLabel("새 비용 상한 (USD)").waitFor();
  await check(page, "paused-budget");
});

test("service: a page that does not exist", async ({ page }) => {
  await page.goto("/no/such/page");
  await page.getByRole("heading", { level: 1, name: "없는 페이지입니다" }).waitFor();
  await page.locator(".app-header").waitFor();
  await check(page, "not-found");
});

/* ---------- fork `result` (design 46, stage 5): the result in its other states ---------- */

test("service: result with a required mosaic released, every fold open", async ({ page }) => {
  await sampleToResultReleased(page);
  await page.getByRole("button", { name: "모두 펼치기" }).click();
  for (const issue of await page.locator("details.legal-issue").all()) await issue.evaluate((el) => ((el as HTMLDetailsElement).open = true));
  for (const more of await page.locator("article.rdoc").getByRole("button", { name: /전체 보기/ }).all()) await more.click();
  await check(page, "result-released");
});

test("service: result with a failed verification", async ({ page }) => {
  await sampleToResult(page);
  await openCaseAs(page, (detail) => {
    Object.assign(detail, { status: "FAILED", error: "출력 검증 실패: 프레임 수" });
    detail.report.verification[0].verdict = "fail";
  });
  await page.getByRole("heading", { name: "출력 검증에 실패한 항목이 있습니다" }).waitFor();
  await check(page, "result-failed");
});

test("service: partial result", async ({ page }) => {
  await sampleToReview(page);
  await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "review_guide", report: null }));
  await page.getByRole("heading", { name: "요청한 구간까지만 실행한 실험용 실행입니다" }).waitFor();
  await check(page, "partial");
});

test("wide dataset tables can be scrolled with the keyboard on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/lab/datasets");
  const tables = page.locator(".vset .table-wrap, [data-check] .table-wrap");
  await tables.first().waitFor();
  const wide = await tables.evaluateAll((boxes) =>
    boxes.flatMap((box, index) => box.scrollWidth > box.clientWidth + 1 ? [index] : []),
  );
  expect(wide.length).toBeGreaterThan(0);
  for (const index of wide) {
    const table = tables.nth(index);
    await expect(table).toHaveAttribute("tabindex", "0");
    await expect(table).toHaveAccessibleName(/.+/);
    await table.focus();
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => table.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
  }
});
