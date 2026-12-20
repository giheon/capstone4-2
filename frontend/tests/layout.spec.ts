// Where things are on the screen, on the mock backend (design 46). These are the targets of the redesign written
// as tests before the work: a target the screen does not meet yet is marked `test.fail` with the stage that will
// meet it. Such a test runs and has to fail; the day it passes the mark comes out. The mark is set after the screen
// has been reached, so a flow that breaks on the way is a real failure and not an expected one.
import { type Locator, type Page, expect, test } from "@playwright/test";
import {
  caseLine,
  caseSummary,
  change,
  changeTitle,
  checkFlags,
  chosenLanes,
  cutFlag,
  decideBar,
  editFlag,
  editSummary,
  folded,
  grounds,
  helpPanel,
  judgment,
  lane,
  laneArea,
  laneFilter,
  laneGround,
  laneHead,
  laneOrder,
  lanes,
  laneSegments,
  laneTreatment,
  manyTargets,
  methodChoice,
  onPicture,
  openCaseAs,
  origin,
  pick,
  pictureFrame,
  pictureTags,
  playButton,
  playerClock,
  pressOnPicture,
  rangeFields,
  ranges,
  reason,
  releaseChip,
  releasedLanes,
  releasedOnPicture,
  releaseMark,
  reviewPicture,
  reviewTab,
  rowsUnderListArea,
  saidBelow,
  sampleToQuestions,
  sampleToResult,
  sampleToReview,
  sampleToReviewOfMany,
  setMethod,
  struck,
  targetTimeline,
  tokenColor,
  treatmentRow,
  weakened,
  // fork home (design 46, stage 5)
  MANY_CASES,
  WAITING,
  chosenSource,
  exampleButton,
  homeAside,
  homeMain,
  homeWithCases,
  logLines,
  nextStep,
  pauseNotice,
  progress,
  progressMain,
  progressSide,
  progressTitle,
  recent,
  recentRows,
  recentState,
  recentWaiting,
  renderSteps,
  sampleToIdentity,
  sequenceRows,
  startButton,
  uploadArea,
} from "./helpers";

/** the header and what says where the case is may take this much of the top; the work starts under it */
const WORK_AREA_TOP = 128;
const DESKTOP = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];
/** the example's five targets in the order the list shows them: masks before what is kept, the riskier first, a target under the one it is on */
const FIVE = ["D-1", "D-2", "D-3", "D-5", "D-4"];

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

const measured = (name: string, value: number | string) => {
  test.info().annotations.push({ type: "measured", description: `${name} = ${value}` });
  console.log(`MEASURED|${test.info().title}|${name}|${value}`);
};

/** the top and the bottom of an element on the page as it stands (not scrolled); below the page when it is not shown */
async function span(locator: Locator): Promise<{ top: number; bottom: number }> {
  const box = (await locator.count()) ? await locator.first().boundingBox() : null;
  return box ? { top: Math.round(box.y), bottom: Math.round(box.y + box.height) } : { top: Infinity, bottom: Infinity };
}

const sidewaysOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

/** the box of a part that has to be on the page */
async function box(locator: Locator): Promise<{ left: number; top: number; bottom: number; width: number; height: number }> {
  const b = await locator.first().boundingBox();
  if (!b) throw new Error("not on the page");
  return { left: Math.round(b.x), top: Math.round(b.y), bottom: Math.round(b.y + b.height), width: Math.round(b.width), height: Math.round(b.height) };
}

const scrolled = (page: Page) => page.evaluate(() => window.scrollY);
/** whether the target list holds more rows than its area shows */
const listScrolls = (page: Page) => laneArea(page).evaluate((el) => el.scrollHeight > el.clientHeight + 1);

/**
 * What of the selected target's judgment is not on the first screen, with the page where it stands. The reason and
 * the grounds are read before the treatment is set, so they come above its row; a part a bar covers is not there.
 */
async function offFirstScreen(page: Page, height: number): Promise<string[]> {
  const bar = await box(decideBar(page));
  const control = await box(treatmentRow(page));
  const why = await box(reason(page).locator(".gline"));
  const basis = await box(grounds(page));
  const audit = await box(page.getByRole("button", { name: "감사 요청" }));
  const missing: string[] = [];
  if (why.bottom > control.top + 1) missing.push("first paragraph of the reason");
  if (basis.bottom > control.top + 1) missing.push("grounds");
  if (control.bottom > bar.top + 1) missing.push("treatment row");
  if (audit.bottom > height) missing.push("audit request");
  return missing;
}

/** the keyboard's way to a control: Tab (or Shift+Tab) until it has the focus */
async function tabTo(page: Page, target: Locator, key: "Tab" | "Shift+Tab" = "Tab"): Promise<void> {
  const focused = () => target.evaluate((el) => el === document.activeElement);
  for (let i = 0; i < 200 && !(await focused()); i += 1) await page.keyboard.press(key);
  await expect(target).toBeFocused();
}

/** the colour a part is drawn in, read once it has stopped changing (a selection may fade in) */
async function colourOf(locator: Locator): Promise<string> {
  let last = "";
  await expect
    .poll(async () => {
      const now = await locator.evaluate((el) => getComputedStyle(el).color);
      const still = now === last;
      last = now;
      return still;
    })
    .toBe(true);
  return last;
}

for (const size of DESKTOP) {
  test.describe(`review at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("the work area starts within 128 px of the top", async ({ page }) => {
      await sampleToReview(page);
      const { top } = await span(page.locator("main.case-page > .stage"));
      measured("work area top", top);
      expect(top).toBeLessThanOrEqual(WORK_AREA_TOP);
    });

    test("the first screen holds the reason, the grounds, the treatment row and the audit request for every target, with 5 targets and with 20", async ({ page }) => {
      test.setTimeout(90_000);
      await sampleToReview(page);
      // the first screen is the page before anything is scrolled
      await page.evaluate(() => window.scrollTo(0, 0));
      expect(await listScrolls(page), "five rows fit without scrolling the list").toBe(false);
      const picture = await box(pictureFrame(page));
      measured("picture", `${picture.width}x${picture.height}`);
      const startWithFive = (await box(judgment(page))).top;
      for (const id of await laneOrder(page)) {
        await pick(page, id);
        expect(await scrolled(page), `${id}: choosing a target does not scroll the page`).toBe(0);
        expect(await offFirstScreen(page, size.height), `${id}: off the first screen`).toEqual([]);
      }
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);

      // twenty targets: the list scrolls in its own place, and nothing else gives way to it
      await openCaseAs(page, manyTargets);
      await expect(lanes(page)).toHaveCount(20);
      await page.evaluate(() => window.scrollTo(0, 0));
      await expect.poll(async () => (await box(judgment(page))).top, { message: "the judgment starts where it starts with 5 targets" }).toBe(startWithFive);
      measured("judgment starts at (5 targets / 20 targets)", `${startWithFive} / ${(await box(judgment(page))).top}`);
      expect(await listScrolls(page), "with 20 targets the list scrolls in its place").toBe(true);
      await expect.poll(async () => (await box(pictureFrame(page))).height, { message: "the picture keeps its size" }).toBe(picture.height);
      const listEnd = (await box(laneArea(page))).bottom;
      const barTop = (await box(decideBar(page))).top;
      measured("list ends at / decide bar starts at", `${listEnd} / ${barTop}`);
      expect(listEnd, "the list ends above the decide bar").toBeLessThanOrEqual(barTop + 1);
      for (const id of ["D-1", "D-12", "D-20"]) {
        await pick(page, id);
        expect(await scrolled(page), `${id} of 20: choosing a target does not scroll the page`).toBe(0);
        expect(await offFirstScreen(page, size.height), `${id} of 20: off the first screen`).toEqual([]);
      }
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });

    test("a ground tag on the picture stays inside the picture, second by second through the video", async ({ page }) => {
      await sampleToReview(page);
      const frame = (await pictureFrame(page).first().boundingBox())!;
      // the first scene's number takes the clock to the start; the example video is 72 s long
      await page.getByRole("button", { name: /^장면 1 / }).click();
      const outside = new Set<string>();
      let seen = 0;
      for (let second = 0; second <= 72; second += 1) {
        const tags = await pictureTags(page).evaluateAll((els) =>
          els.map((el) => {
            const r = el.getBoundingClientRect();
            return { words: (el.textContent ?? "").trim(), left: r.left, right: r.right };
          }),
        );
        seen += tags.length;
        for (const tag of tags) {
          if (tag.left < frame.x - 1 || tag.right > frame.x + frame.width + 1) {
            outside.add(`"${tag.words}" at ${Math.round(tag.left)}–${Math.round(tag.right)}, picture ${Math.round(frame.x)}–${Math.round(frame.x + frame.width)}`);
          }
        }
        await page.keyboard.press("ArrowRight");
      }
      measured("tags read on the picture", seen);
      expect(seen).toBeGreaterThan(20);
      expect([...outside]).toEqual([]);
    });

    test("every stretch on the track is one height, whether its row's name takes one line or two", async ({ page }) => {
      await sampleToReview(page);
      const heights: Record<string, number> = {};
      for (const id of await laneOrder(page)) heights[id] = Math.round((await laneSegments(page, id).first().boundingBox())!.height);
      const rows = await lanes(page).evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().height)));
      measured("row heights / stretch heights", `${rows.join(" ")} / ${Object.values(heights).join(" ")}`);
      expect(new Set(Object.values(heights)).size, "a taller row does not make a thicker stretch: thickness is not a state").toBe(1);
    });

    test("a row's marks keep to their columns: a case number is not broken, and no mark runs into the next one or into the track", async ({ page }) => {
      await sampleToReview(page);
      // a ruling as the ground of D-3: its number is longer than any provision of the example
      await openCaseAs(page, (detail) => {
        const guide = detail.plan.guide;
        const card = guide.cards.find((g: { decisionIds: string[] }) => g.decisionIds.includes("D-3"));
        for (const id of card.evidence) guide.refs[id].label = "대법원 2021다219116 판결";
      });
      await expect(lane(page, "D-3").locator(".lane-marks .gtag")).toContainText("2021다219116");
      const rows = await lanes(page).evaluateAll((els) =>
        els.map((el) => ({
          id: el.getAttribute("data-decision") ?? "",
          track: el.querySelector(".lane-track")!.getBoundingClientRect().left,
          marks: [...el.querySelectorAll(".lane-marks > *")].map((m) => {
            const r = m.getBoundingClientRect();
            return { left: r.left, right: r.right, height: r.height };
          }),
        })),
      );
      measured("marks of D-3 (left–right × height)", rows.find((r) => r.id === "D-3")!.marks.map((m) => `${Math.round(m.left)}–${Math.round(m.right)}×${Math.round(m.height)}`).join(" "));
      for (const row of rows) {
        const drawn = row.marks.filter((m) => m.right > m.left);
        for (const [i, m] of drawn.entries()) {
          expect(m.height, `${row.id}: a mark is one line`).toBeLessThanOrEqual(22);
          const next = drawn[i + 1]?.left ?? row.track;
          expect(m.right, `${row.id}: mark ${i + 1} ends before what follows it`).toBeLessThanOrEqual(next + 0.5);
        }
      }
      // the marks of every row start at the same three places
      for (const column of [0, 1, 2]) expect(new Set(rows.map((r) => Math.round(r.marks[column].left))).size, `column ${column + 1} lines up down the list`).toBe(1);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });

    test("with a legally required mosaic taken off, the warning, the treatment row and the audit request are in view together", async ({ page }) => {
      await sampleToReview(page);
      await setMethod(page, "D-2", "keep");
      const alert = judgment(page).getByRole("alert");
      await expect(alert).toBeInViewport({ ratio: 1 });
      const bar = decideBar(page);
      await expect.poll(async () => (await box(alert)).bottom - (await box(bar)).top, { message: "the warning ends above the decide bar" }).toBeLessThanOrEqual(1);
      // the page has come to rest (the warning is brought into view with a glide)
      let last = -1;
      await expect
        .poll(async () => {
          const now = await scrolled(page);
          const still = now === last;
          last = now;
          return still;
        })
        .toBe(true);
      const [warning, control, barBox] = [await box(alert), await box(treatmentRow(page)), await box(bar)];
      measured("page scrolled / warning / treatment row / decide bar", `${last} / ${warning.top}–${warning.bottom} / ${control.top}–${control.bottom} / ${barBox.top}`);
      expect(control.bottom, "the treatment row is above the decide bar").toBeLessThanOrEqual(barBox.top + 1);
      expect(control.top, "the treatment row is under the frame").toBeGreaterThanOrEqual(WORK_AREA_TOP - 32);
      await expect(page.getByRole("button", { name: "감사 요청" })).toBeInViewport({ ratio: 1 });
      await expect(releaseChip(page)).toBeInViewport({ ratio: 1 });
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });
  });
}

// Design 46, stage 2: the frame of a case is two rows, the header and the work bar. The work bar says which video
// this is, where the case stands among the seven steps and what waits for the user; the step's work starts under it.
for (const size of DESKTOP) {
  test.describe(`the frame of a case at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("the header and the work bar take one 48 px row each, and no part of the bar runs into another", async ({ page }) => {
      await sampleToReview(page);
      const header = (await page.locator(".app-header").boundingBox())!;
      const bar = (await page.locator(".workbar").boundingBox())!;
      measured("header height", header.height);
      measured("work bar top", bar.y);
      measured("work bar height", bar.height);
      expect(header.height).toBe(48);
      expect(bar.y).toBe(48);
      expect(bar.height).toBe(48);
      expect(bar.width).toBe(size.width);
      // the seven steps, each with its name, on the bar's one row and inside the window
      const steps = await page.locator(".workbar .step").evaluateAll((els) =>
        els.map((el) => {
          const r = el.getBoundingClientRect();
          return { top: r.top, bottom: r.bottom, right: r.right, name: (el.querySelector(".step-label")?.textContent ?? "").trim() };
        }),
      );
      // a done step also says 완료 to a screen reader, and the step the case waits in says what it waits for
      expect(steps.map((step) => step.name.replace(/\s*(완료|응답 필요|필요 없음|멈춤)$/, ""))).toEqual(["업로드", "영상 분석", "대상 확인", "법적 판단", "계획 검토", "감사", "결과"]);
      for (const step of steps) {
        expect(step.top, step.name).toBeGreaterThanOrEqual(48);
        expect(step.bottom, step.name).toBeLessThanOrEqual(96);
        expect(step.right, step.name).toBeLessThanOrEqual(size.width);
      }
      // the case, the steps and the links stand side by side
      const parts = await page.locator(".workbar > *").evaluateAll((els) => els.map((el) => el.getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.right)]));
      expect(parts.length).toBe(3);
      for (let i = 1; i < parts.length; i += 1) expect(parts[i][0], `part ${i + 1} starts after part ${i} ends`).toBeGreaterThanOrEqual(parts[i - 1][1]);
    });

    test("the seven steps are shown in full, not folded into the short line", async ({ page }) => {
      await sampleToReview(page);
      // the folded list keeps its boxes for a screen reader, so its place is not evidence: ask what is drawn
      await expect(page.locator(".workbar .stepper-short")).toBeHidden();
      const list = await page.locator(".workbar .stepper").evaluate((el) => ({ position: getComputedStyle(el).position, width: el.getBoundingClientRect().width }));
      measured("stepper width", Math.round(list.width));
      expect(list.position).toBe("static");
      expect(list.width).toBeGreaterThan(400);
    });

    test("the frame runs edge to edge: the case's name under the brand, the links under the header's button", async ({ page }) => {
      await sampleToReview(page);
      // The frame stands still from step to step, whatever width the step's work takes (the look chosen at gate 1
      // has the review edge to edge at 1920), and the work under it starts at the frame's own left edge.
      const brand = (await page.locator(".app-header .brand").boundingBox())!;
      const name = (await page.locator(".workbar .case-title").boundingBox())!;
      const headerEnd = (await page.locator(".app-header .header-right").boundingBox())!;
      const barEnd = (await page.locator(".workbar .workbar-end").boundingBox())!;
      // the review lays its two columns to the window's edges itself, so the edge is read off what it shows first: the picture
      const work = (await box(pictureFrame(page))).left;
      measured("name left", Math.round(name.x));
      measured("work left", Math.round(work));
      expect(Math.round(name.x)).toBe(Math.round(brand.x));
      expect(Math.round(barEnd.x + barEnd.width)).toBe(Math.round(headerEnd.x + headerEnd.width));
      // and the step's work hangs from the same left edge, on a wide window too
      expect(Math.round(work)).toBe(Math.round(name.x));
    });
  });
}

test.describe("the frame of a case", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("the work bar says what the case header said: the file, its state, the video's specifications, the way to the lab", async ({ page }) => {
    await sampleToReview(page);
    const bar = page.locator(".workbar");
    await expect(bar.getByRole("heading", { level: 1 })).toHaveText(/\S/);
    await expect(bar.locator(".case-status")).toHaveText("응답이 필요합니다 · 검토 필요");
    await expect(bar.locator(".case-specs")).toContainText(/\d+×\d+ · [\d.]+.* fps/);
    await expect(bar.getByRole("link", { name: "실험실에서 보기" })).toHaveAttribute("href", /\/lab\/runs\//);
    // the live mark has a name a screen reader can read
    await expect(bar.getByRole("img", { name: /실시간 연결됨|연결 대기/ })).toBeVisible();
  });

  test("nothing the frame says is set smaller than 12 px", async ({ page }) => {
    await sampleToReview(page);
    // the number inside a step's mark is part of the mark, not a line to read
    const small = await page.locator(".app-header, .workbar").evaluateAll((frames) =>
      frames.flatMap((frame) =>
        [...frame.querySelectorAll("*")]
          .filter((el) => !el.closest(".step-mark") && [...el.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim() !== ""))
          .map((el) => ({ what: `${el.className || el.tagName}: ${(el.textContent ?? "").trim().slice(0, 24)}`, size: parseFloat(getComputedStyle(el).fontSize) }))
          .filter((t) => t.size < 12),
      ),
    );
    expect(small).toEqual([]);
  });

  test("the work bar stays under the header when the page scrolls", async ({ page }) => {
    await sampleToReview(page);
    // the review fits a 900 px window nearly whole (stage 3): a short window gives the page the length to scroll
    await page.setViewportSize({ width: 1440, height: 560 });
    await page.mouse.wheel(0, 900);
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(300);
    const bar = (await page.locator(".workbar").boundingBox())!;
    expect(Math.round(bar.y)).toBe(48);
    // and what scrolls goes under it, not over it
    const onTop = await page.evaluate(() => document.elementFromPoint(window.innerWidth / 2, 72)?.closest(".workbar") !== null);
    expect(onTop).toBe(true);
  });

  test("a step's state is told by its mark and in words, not by colour alone", async ({ page }) => {
    await sampleToReview(page);
    const done = page.locator(".workbar .step.is-done").first();
    await expect(done.locator(".step-mark svg")).toBeVisible();
    await expect(done).toContainText("완료");
    const current = page.locator('.workbar .step[aria-current="step"]');
    await expect(current).toHaveCount(1);
    await expect(current).toContainText("계획 검토");
    await expect(current).toContainText("응답 필요");
    // the current step's mark is filled, a step to come is an outline: told apart without their colours
    const fill = (locator: Locator) => locator.locator(".step-mark").evaluate((el) => getComputedStyle(el).backgroundColor);
    const next = page.locator(".workbar .step").nth(5);
    expect(await fill(current)).not.toBe("rgba(0, 0, 0, 0)");
    expect(await fill(next)).toBe("rgba(0, 0, 0, 0)");
  });
});

test.describe("the frame of a case on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the steps fold into one line that still names the step", async ({ page }) => {
    await sampleToReview(page);
    const short = page.locator(".workbar .stepper-short");
    await expect(short).toBeVisible();
    await expect(short).toHaveText(/5\s*\/\s*7\s*계획 검토/);
    const bar = (await page.locator(".workbar").boundingBox())!;
    expect(bar.height).toBeLessThanOrEqual(56);
    // a way out that is only an icon here is still wide enough to press
    const link = (await page.locator(".workbar .workbar-link").first().boundingBox())!;
    expect(link.width).toBeGreaterThanOrEqual(24);
    expect(link.height).toBeGreaterThanOrEqual(24);
  });

  test("the header's parts each stay on one line and none runs into the next", async ({ page }) => {
    await sampleToReview(page);
    // the mock badge is the header's longest word here: it is cut to fit before it is broken in two
    const badge = page.locator(".app-header .mock-badge");
    const lines = await badge.evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
    });
    expect(lines).toBe(1);
    const parts = await page.locator(".app-header > *, .app-header .header-right > *").evaluateAll((els) =>
      els.filter((el) => !el.classList.contains("header-right")).map((el) => el.getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.right)]),
    );
    for (let i = 1; i < parts.length; i += 1) expect(parts[i][0], `part ${i + 1} starts after part ${i} ends`).toBeGreaterThanOrEqual(parts[i - 1][1]);
    expect(parts[parts.length - 1][1]).toBeLessThanOrEqual(390);
  });
});

test.describe("review", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("a changed treatment keeps what the analysis recommended beside it, in the judgment and in the row", async ({ page }) => {
    await sampleToReview(page);
    await pick(page, "D-2");
    await expect(origin(page)).toContainText(/분석 권고\s*모자이크/);
    await expect(origin(page)).not.toContainText("사용자 변경");
    await expect(struck(page, "D-2")).toHaveCount(0);

    await judgment(page).getByRole("radiogroup", { name: "D-2 처리 방식" }).getByText("유지").click();
    // the judgment: the recommendation and the change, both
    await expect(origin(page)).toContainText(/분석 권고\s*모자이크/);
    await expect(origin(page)).toContainText(/사용자 변경\s*유지/);
    // the row: the recommendation struck through and named as the analysis', then the change
    await expect(struck(page, "D-2")).toHaveText("모자이크");
    await expect(laneHead(page, "D-2")).toContainText(/분석 권고\s*모자이크/);
    await expect(laneHead(page, "D-2")).toContainText(/사용자 변경\s*유지/);
    await expect(laneTreatment(page, "D-2")).toHaveText("유지");

    await origin(page).getByRole("button", { name: "되돌리기" }).click();
    await expect(origin(page)).not.toContainText("사용자 변경");
    await expect(struck(page, "D-2")).toHaveCount(0);
    await expect(laneTreatment(page, "D-2")).toHaveText("모자이크");
    await expect(editSummary(page)).toHaveText("변경 없음");
  });

  test("a legally required mosaic taken off is said in five places, and what it means is in view the moment it is taken off", async ({ page }) => {
    await sampleToReview(page);
    await expect(caseLine(page)).toHaveText("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2");
    await setMethod(page, "D-2", "keep");
    const alert = judgment(page).getByRole("alert");
    // the summary at the head of the decisions, the row's mark, the stretch on the track (by its name), the judgment, the decide bar
    await expect(page.getByRole("region", { name: "모자이크 해제 · 축소 요약" })).toContainText("법적으로 필요한 모자이크 해제 1건");
    await expect(releaseMark(page, "D-2")).toBeVisible();
    await expect(lane(page, "D-2").getByRole("button", { name: /^D-2 유지 · 법적으로 필요한 모자이크 해제 / })).toBeVisible();
    await expect(alert).toContainText("법적으로 필요한 모자이크 해제");
    await expect(releaseChip(page)).toHaveText("법적으로 필요한 모자이크 해제 1건");
    await expect(editSummary(page)).toHaveText("변경 1건");
    // the case's one line counts it too
    await expect(caseLine(page)).toHaveText("모자이크 2 (법적 필요 1 · 권고 1) · 유지 3 (법적 필요 해제 1)");
    // what the change means is read without scrolling for it: in the window, and not under the decide bar
    await expect(alert).toBeInViewport({ ratio: 1 });
    await expect.poll(async () => (await box(alert)).bottom - (await box(decideBar(page))).top, { message: "the warning ends above the decide bar" }).toBeLessThanOrEqual(1);

    // undone where it is said, all five take it back
    await alert.getByRole("button", { name: "되돌리기" }).click();
    await expect(weakened(page)).toHaveCount(0);
    await expect(releaseMark(page, "D-2")).toHaveCount(0);
    await expect(lane(page, "D-2").getByRole("button", { name: /법적으로 필요한 모자이크 해제/ })).toHaveCount(0);
    await expect(change(page)).toHaveCount(0);
    await expect(releaseChip(page)).toHaveCount(0);
    await expect(editSummary(page)).toHaveText("변경 없음");
    await expect(caseLine(page)).toHaveText("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2");
  });

  test("the judgment names the recommended treatment's ground in the words of the ground list under it", async ({ page }) => {
    await sampleToReview(page);
    for (const id of await laneOrder(page)) {
      await pick(page, id);
      const tag = origin(page).locator(".gtag-code");
      if (!(await tag.count())) continue;
      // the list's entries each end with the ground's own name; the tag's ground is one of them, written the same way
      const names = await grounds(page).locator("li, .ground").evaluateAll((els) => els.map((el) => (el.textContent ?? "").replace(/\s+/g, " ").trim()));
      const said = ((await tag.first().textContent()) ?? "").replace(/\s+외 \d+$/, "").replace(/\s+/g, " ").trim();
      measured(`${id}: the tag's ground`, said);
      expect(names.some((name) => name.endsWith(said)), `${id}: "${said}" is not how the list writes any of its grounds: ${names.join(" | ")}`).toBe(true);
    }
  });

  test("the decide bar's warning is a button of the bar's own height, and the ways back from one edit look alike", async ({ page }) => {
    await sampleToReview(page);
    await setMethod(page, "D-2", "keep");
    const chip = await box(releaseChip(page));
    const audit = await box(page.getByRole("button", { name: "감사 요청" }));
    measured("warning button / audit request height", `${chip.height} / ${audit.height}`);
    expect(chip.height).toBe(audit.height);
    // one edit can be taken back from the summary, from the judgment's own line and from its warning
    const looks = await page.locator(".review-panel, #review-tabpanel").first().getByRole("button", { name: "되돌리기" }).evaluateAll((els) =>
      els.map((el) => {
        const style = getComputedStyle(el);
        return `${style.height} ${style.borderTopWidth} ${style.borderTopColor} ${style.backgroundColor} ${style.color}`;
      }),
    );
    measured("ways back", looks.length);
    expect(looks.length).toBe(3);
    expect(new Set(looks).size, looks.join(" | ")).toBe(1);
  });

  test("a range made longer is an edit and not a warning: its row carries the edit flag", async ({ page }) => {
    await sampleToReview(page);
    await pick(page, "D-3");
    const end = rangeFields(page).nth(1);
    await expect(end).toHaveValue("48.5");
    await end.fill("50");
    // the treatment is the one recommended, so nothing is struck through: the row says only that it was edited
    await expect(editFlag(page, "D-3")).toHaveText("변경");
    await expect(struck(page, "D-3")).toHaveCount(0);
    await expect(laneTreatment(page, "D-3")).toHaveText("모자이크");
    await expect(origin(page)).toContainText(/사용자 변경\s*구간 00:41\.0–00:50\.0/);
    await expect(laneFilter(page, "변경됨")).toHaveText(/변경됨\s*1$/);
    await expect(editSummary(page)).toHaveText("변경 1건");
    // a mask that covers more takes nothing off
    await expect(weakened(page)).toHaveCount(0);
    await expect(change(page)).toHaveCount(0);
    await expect(releaseChip(page)).toHaveCount(0);

    await decideBar(page).getByRole("button", { name: "모두 되돌리기" }).click();
    await expect(editFlag(page, "D-3")).toHaveCount(0);
    await expect(end).toHaveValue("48.5");
    await expect(editSummary(page)).toHaveText("변경 없음");
  });

  test("a legally required mosaic made shorter is said wherever one taken off is: the summary, the judgment, the decide bar, its row, the stretch it no longer covers and the picture of that stretch", async ({ page }) => {
    await sampleToReview(page);
    await pick(page, "D-2");
    await rangeFields(page).nth(1).fill("20");
    const said = "법적으로 필요한 모자이크 구간 축소";
    await expect(page.getByRole("region", { name: "모자이크 해제 · 축소 요약" })).toContainText(`${said} 1건`);
    await expect(weakened(page)).toContainText("구간 18.0초 축소");
    await expect(judgment(page).getByRole("alert")).toContainText(said);
    await expect(releaseChip(page)).toHaveText(`${said} 1건`);
    // the row says it where an edit is flagged, in the words of the other places
    // (its first words are for a screen reader: the flag shows "구간 축소" beside the red mark)
    await expect(cutFlag(page, "D-2")).toHaveText("법적으로 필요한 모자이크 구간 축소");
    await expect(editFlag(page, "D-2")).toHaveCount(0);
    // the target is still covered for the rest of its time: its treatment is not that of a mosaic taken off
    await expect(releaseMark(page, "D-2")).toHaveCount(0);
    await expect(releasedLanes(page)).toHaveCount(0);
    await expect(laneTreatment(page, "D-2")).toHaveText("모자이크");
    // the track: the stretch still covered, then the stretch the mosaic no longer covers, drawn as one taken off
    const stretches = laneSegments(page, "D-2");
    await expect(stretches).toHaveCount(2);
    await expect(stretches.nth(0)).toHaveClass(/is-mosaic/);
    await expect(stretches.nth(0)).toHaveAccessibleName(/^D-2 모자이크 00:05/);
    await expect(stretches.nth(1)).toHaveClass(/is-released/);
    await expect(stretches.nth(1)).toHaveAccessibleName("D-2 법적으로 필요한 모자이크 해제 구간 00:20.0부터 00:38.0까지");
    // the case's one line counts it
    await expect(caseLine(page)).toHaveText("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2 (법적 필요 구간 축소 1)");
    // the picture of that stretch draws the target as one whose required mosaic is off; pressed there, it is D-2 that is chosen
    await pick(page, "D-1");
    await stretches.nth(1).click();
    await expect(releasedOnPicture(page)).toHaveCount(1);
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
    await pick(page, "D-1");
    await releasedOnPicture(page).locator(".ov-shape").click();
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
    // what the audit is asked to check is the plan as edited: five decisions, none of them the stretch
    await expect(lanes(page)).toHaveCount(5);

    // undone where it is said, every place takes it back
    await judgment(page).getByRole("alert").getByRole("button", { name: "되돌리기" }).click();
    await expect(cutFlag(page, "D-2")).toHaveCount(0);
    await expect(laneSegments(page, "D-2")).toHaveCount(1);
    await expect(releasedOnPicture(page)).toHaveCount(0);
    await expect(releaseChip(page)).toHaveCount(0);
    await expect(caseLine(page)).toHaveText("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2");
  });

  test("a recommended mosaic made shorter shows the stretch it no longer covers as kept: an edit, and no red", async ({ page }) => {
    await sampleToReview(page);
    await pick(page, "D-3");
    const end = rangeFields(page).nth(1);
    await expect(end).toHaveValue("48.5");
    await end.fill("45");
    const stretches = laneSegments(page, "D-3");
    await expect(stretches).toHaveCount(2);
    await expect(stretches.nth(0)).toHaveClass(/is-mosaic/);
    await expect(stretches.nth(1)).toHaveClass(/is-keep/);
    await expect(stretches.nth(1)).toHaveAccessibleName("D-3 권고 모자이크 해제 구간 00:45.0부터 00:48.5까지");
    await expect(cutFlag(page, "D-3")).toHaveCount(0);
    await expect(editFlag(page, "D-3")).toHaveText("변경");
    await expect(releaseChip(page)).toHaveCount(0);
    await expect(judgment(page).getByRole("alert")).toHaveCount(0);
    await expect(caseLine(page)).toHaveText("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2");
  });

  test("a ground tag names a ground only when the judgment's reason points to one; otherwise it says how many grounds there are", async ({ page }) => {
    await sampleToReview(page);
    // the reasons of D-1 (a required mosaic) and D-4 (a kept target) now point to their analyses only, to no document
    await openCaseAs(page, (detail) => {
      for (const id of ["D-1", "D-4"]) {
        const card = detail.plan.guide.cards.find((g: { decisionIds: string[] }) => g.decisionIds.includes(id));
        for (const line of card.sections.why) line.refs = line.refs.filter((ref: string) => !/^E\d+$/.test(ref));
      }
    });
    await expect(laneGround(page, "D-1")).toHaveText(/^필요\s*근거 3건$/);
    await expect(laneGround(page, "D-4")).toHaveText(/^근거\s*2건$/);
    // a row whose reason does point to a provision still names it
    await expect(laneGround(page, "D-2")).toContainText("제2조");
    for (const [id, tag, count] of [["D-1", /^법적으로 필요\s*근거 3건$/, 3], ["D-4", /^근거\s*2건$/, 2]] as const) {
      await pick(page, id);
      await expect(origin(page).locator(".gtag")).toHaveText(tag);
      // nothing sets one of them apart, so the judgment lists them all
      await expect(grounds(page).locator(".ground")).toHaveCount(count);
    }
  });

  test("the judgment lists the grounds its reason points to; a document cited only where an exception is weighed is left to the full list", async ({ page }) => {
    await sampleToReview(page);
    await pick(page, "D-1");
    // the reason rests on E1 and E2; E3 is a ruling the judgment weighs under 반대 · 예외 사정
    await expect(grounds(page).locator(".ground-id")).toHaveText(["E1", "E2"]);
    await expect(origin(page).locator(".gtag-code")).toHaveText(/^개인정보 보호법 제17조제1항\s*외 1$/);
    await expect(grounds(page)).not.toContainText("2004다16280");
    // the rest is one press away, in the list of everything the judgment cites
    const all = folded(page, /^근거 전체 3건$/);
    await expect(all).not.toHaveAttribute("open", "");
    await judgment(page).getByRole("button", { name: "그 밖의 인용 자료 1건" }).click();
    await expect(all).toHaveAttribute("open", "");
    await expect(all).toContainText("2004다16280");
    await expect(all.locator("summary")).toBeInViewport({ ratio: 1 });
    // a judgment whose reason points to every document it cites has nothing more to point to
    await pick(page, "D-2");
    await expect(judgment(page).getByRole("button", { name: /^그 밖의 인용 자료/ })).toHaveCount(0);
  });

  test("a mosaic the user adds is not tagged with the ground the analysis kept the target on", async ({ page }) => {
    await sampleToReview(page);
    // the interviewee is kept on a provision: while the plan stands, the row's tag names it
    await expect(laneGround(page, "D-4")).toContainText("제15조");
    await setMethod(page, "D-4", "mosaic");
    await expect(laneGround(page, "D-4")).toHaveText(/^사용자\s*추가$/);
    // on the picture, beside the mosaic the user added
    await laneSegments(page, "D-4").first().click();
    await expect.poll(async () => (await pictureTags(page).allInnerTexts()).map((text) => text.replace(/\s+/g, " ").trim())).toContain("사용자 추가");
    for (const text of await pictureTags(page).allInnerTexts()) expect(text).not.toContain("제15조");
    // the judgment still says what the keeping rested on, beside the recommendation it belongs to
    await expect(origin(page)).toContainText(/분석 권고\s*유지\s*근거\s*개인정보 보호법 제15조제1항제1호/);
    await expect(origin(page)).toContainText(/사용자 변경\s*모자이크/);

    await origin(page).getByRole("button", { name: "되돌리기" }).click();
    await expect(laneGround(page, "D-4")).toContainText("제15조");
  });

  test("with a legally required mosaic taken off, one block of the panel is filled red: what the change means, beside the control that made it", async ({ page }) => {
    await sampleToReview(page);
    await setMethod(page, "D-2", "keep");
    const [surface, soft, red] = [await tokenColor(page, "--surface"), await tokenColor(page, "--err-soft"), await tokenColor(page, "--err")];
    const look = (block: Locator) => block.evaluate((el) => [getComputedStyle(el).backgroundColor, getComputedStyle(el).borderTopColor]);
    // the list of what was taken off, above the judgments: ruled in red, on the panel's own ground
    expect(await look(weakened(page))).toEqual([surface, red]);
    // what this change means, under the controls: the one filled block, and the one said aloud
    expect(await look(change(page))).toEqual([soft, red]);
    await expect(change(page)).toHaveAttribute("role", "alert");
    // the same thing is called by the same name in each place
    await expect(weakened(page).locator(".weakened-head h2").first()).toHaveText("법적으로 필요한 모자이크 해제 1건");
    await expect(changeTitle(page)).toHaveText("법적으로 필요한 모자이크 해제");
    await expect(releaseChip(page)).toHaveText("법적으로 필요한 모자이크 해제 1건");
  });

  test("a chosen row whose legally required mosaic was taken off still shows it: the warning mark, and a word no other chosen row is drawn with", async ({ page }) => {
    await sampleToReview(page);
    // what a chosen row's treatment looks like when nothing was taken off: a target that is kept, and a mosaic
    await pick(page, "D-4");
    const chosenKept = await colourOf(laneTreatment(page, "D-4"));
    await pick(page, "D-1");
    const chosenMosaic = await colourOf(laneTreatment(page, "D-1"));

    await setMethod(page, "D-2", "keep");
    await expect(laneHead(page, "D-2")).toHaveAttribute("aria-pressed", "true");
    await expect(releaseMark(page, "D-2")).toBeVisible();
    await expect(laneTreatment(page, "D-2")).toHaveText("유지");
    const chosenReleased = await colourOf(laneTreatment(page, "D-2"));
    measured("treatment word of a chosen row (kept / mosaic / taken off)", `${chosenKept} / ${chosenMosaic} / ${chosenReleased}`);
    expect(chosenReleased, "not the colour of a chosen row that is merely kept").not.toBe(chosenKept);
    expect(chosenReleased, "not the colour of a chosen row's mosaic").not.toBe(chosenMosaic);

    // and with another row chosen it is told from a target that is merely kept, as before
    await pick(page, "D-4");
    await expect(releaseMark(page, "D-2")).toBeVisible();
    const released = await colourOf(laneTreatment(page, "D-2"));
    const kept = await colourOf(laneTreatment(page, "D-5"));
    measured("treatment word of a row not chosen (kept / taken off)", `${kept} / ${released}`);
    expect(released).not.toBe(kept);
  });

  test("a chosen row keeps its ink ground under the pointer, so its name can still be read there", async ({ page }) => {
    await sampleToReview(page);
    const [id] = await laneOrder(page);
    await pick(page, id);
    const drawn = () =>
      laneHead(page, id).evaluate((el) => {
        const style = getComputedStyle(el);
        return { ground: style.backgroundColor, words: style.color };
      });
    // the pointer rests on the row that was just pressed, then leaves it
    await laneHead(page, id).hover();
    const under = await drawn();
    await page.mouse.move(0, 0);
    const away = await drawn();
    measured("chosen row under the pointer / away from it (ground, words)", `${under.ground} ${under.words} / ${away.ground} ${away.words}`);
    expect(under).toEqual(away);
  });

  test("the list, the track, the keys, the judgment's pager and the case summary choose one and the same target", async ({ page }) => {
    await sampleToReview(page);
    expect(await laneOrder(page)).toEqual(FIVE);
    // the first row is chosen when the screen opens
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-1");
    await expect(laneHead(page, "D-1")).toHaveAttribute("aria-pressed", "true");
    await expect(chosenLanes(page)).toHaveCount(1);
    // a stretch on the track: its target, and the picture at the stretch's start
    await laneSegments(page, "D-3").first().click();
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-3");
    await expect(laneHead(page, "D-3")).toHaveAttribute("aria-pressed", "true");
    await expect(chosenLanes(page)).toHaveCount(1);
    await expect.poll(() => playerClock(page)).toBe(41);
    // the keys: down and up through the list in the order shown
    await page.keyboard.press("ArrowDown");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-5");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("ArrowUp");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
    await expect(chosenLanes(page)).toHaveCount(1);
    // the judgment's own way to the next target
    await judgment(page).getByRole("navigation", { name: "대상 이동" }).getByRole("button", { name: "다음 대상" }).click();
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-3");
    await expect(chosenLanes(page)).toHaveCount(1);
    // the case summary's "look at this first": the target it names, with its judgment in view
    await caseSummary(page).locator("summary").click();
    const look = caseSummary(page).getByRole("button", { name: /^D-\d+ 보기$/ }).last();
    const named = (await look.innerText()).replace(/\s*보기$/, "").trim();
    await pick(page, FIVE.find((id) => id !== named) ?? "");
    await look.click();
    await expect(judgment(page)).toHaveAttribute("data-decision", named);
    await expect(laneHead(page, named)).toHaveAttribute("aria-pressed", "true");
    await expect(chosenLanes(page)).toHaveCount(1);
    await expect(judgment(page).getByRole("heading", { level: 2 })).toBeInViewport();
  });

  test("a target on the picture is chosen by pressing it there", async ({ page }) => {
    await sampleToReview(page);
    // the example's picture opens at 00:12, with the staff member's face and name tag on screen
    expect(await playerClock(page)).toBe(12);
    await expect(onPicture(page, "D-1")).toBeVisible();
    await expect(onPicture(page, "D-2")).toBeVisible();
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-1");
    await pressOnPicture(page, "D-2");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
    await expect(laneHead(page, "D-2")).toHaveAttribute("aria-pressed", "true");
    await expect(chosenLanes(page)).toHaveCount(1);
    // choosing is not seeking, and not scrolling
    expect(await playerClock(page)).toBe(12);
    expect(await scrolled(page)).toBe(0);
  });

  test("the arrow keys move the clock: a second a press, a tenth of one with Shift", async ({ page }) => {
    await sampleToReview(page);
    // a row that was clicked keeps the focus, and the keys stay the picture's
    await pick(page, "D-1");
    const start = await playerClock(page);
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => playerClock(page)).toBeCloseTo(start + 1, 3);
    await page.keyboard.press("Shift+ArrowRight");
    await expect.poll(() => playerClock(page)).toBeCloseTo(start + 1.1, 3);
    await page.keyboard.press("ArrowLeft");
    await expect.poll(() => playerClock(page)).toBeCloseTo(start + 0.1, 3);
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-1");
  });

  test("a control reached with the keyboard keeps the space bar: it is pressed, and the picture does not play", async ({ page }) => {
    await sampleToReview(page);
    const play = playButton(page);
    const filter = laneFilter(page, "모자이크");
    // Tab to the filter, as someone without a mouse does
    await tabTo(page, filter);
    await page.keyboard.press("Space");
    await expect(filter).toHaveAttribute("aria-pressed", "true");
    await expect(lanes(page)).toHaveCount(3);
    await expect(play).toHaveAccessibleName("재생");
    // space on the play button itself plays once, not twice
    await tabTo(page, play, "Shift+Tab");
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("일시정지");
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("재생");
    // with the focus on nothing, the space bar is the picture's
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("일시정지");
  });

  test("click a row, press space: the picture plays, and the row is not pressed again", async ({ page }) => {
    await sampleToReview(page);
    const play = playButton(page);
    // the path a person takes: the row keeps the focus after the click
    await laneHead(page, "D-3").click();
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("일시정지");
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("재생");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-3");
    await expect(chosenLanes(page)).toHaveCount(1);
    // after "장면 보기" too: the picture goes to the target's stretch, and the space bar is still the picture's
    await judgment(page).getByRole("button", { name: "장면 보기" }).click();
    await expect.poll(() => playerClock(page)).toBeGreaterThanOrEqual(41);
    expect(await playerClock(page)).toBeLessThanOrEqual(48.5);
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("일시정지");
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("재생");
    // where a key is typed it still is: a range's field keeps the space bar
    await rangeFields(page).first().focus();
    await page.keyboard.press("Space");
    await expect(play).toHaveAccessibleName("재생");
    // Enter still presses the button that has the focus
    await laneHead(page, "D-5").focus();
    await page.keyboard.press("Enter");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-5");
  });

  test("a treatment that was clicked leaves the arrow keys to the picture", async ({ page }) => {
    await sampleToReview(page);
    const mosaic = methodChoice(page, "D-1", "mosaic");
    await expect(mosaic).toBeChecked();
    const before = await playerClock(page);
    // click the treatment the target already has, then →: the clock moves a second and the treatment stays
    await judgment(page).getByRole("radiogroup", { name: "D-1 처리 방식" }).getByText("모자이크").click();
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => playerClock(page)).toBeCloseTo(before + 1, 3);
    await expect(mosaic).toBeChecked();
    await expect(change(page)).toHaveCount(0);
    await expect(editSummary(page)).toHaveText("변경 없음");
  });

  test("a treatment reached with Tab is changed by the arrow keys, as a group of choices is anywhere", async ({ page }) => {
    await sampleToReview(page);
    const keep = methodChoice(page, "D-1", "keep");
    const mosaic = methodChoice(page, "D-1", "mosaic");
    // Tab stops on the choice that is set
    await tabTo(page, mosaic);
    const before = await playerClock(page);
    // → from the last choice goes round to the first: the treatment changes, the clock does not
    await page.keyboard.press("ArrowRight");
    await expect(keep).toBeChecked();
    await expect(judgment(page).getByRole("alert")).toContainText("법적으로 필요한 모자이크 해제");
    expect(await playerClock(page)).toBe(before);
    await page.keyboard.press("ArrowRight");
    await expect(mosaic).toBeChecked();
    await expect(change(page)).toHaveCount(0);
    expect(await playerClock(page)).toBe(before);
  });

  test("the arrow keys on the tabs move between the tabs, and the clock stays", async ({ page }) => {
    await sampleToReview(page);
    await reviewTab(page, "decisions").click();
    const before = await playerClock(page);
    await page.keyboard.press("ArrowRight");
    await expect(reviewTab(page, "facts")).toHaveAttribute("aria-selected", "true");
    await expect(reviewTab(page, "facts")).toBeFocused();
    await expect(page.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "review-tab-facts");
    await expect(judgment(page)).toHaveCount(0);
    await page.keyboard.press("ArrowLeft");
    await expect(reviewTab(page, "decisions")).toHaveAttribute("aria-selected", "true");
    await expect(judgment(page)).toHaveAttribute("data-decision", "D-1");
    expect(await playerClock(page)).toBe(before);
  });

  test("the filters keep the rows they name, and say so when none is left", async ({ page }) => {
    await sampleToReview(page);
    const count = async (word: string) => Number((await laneFilter(page, word).innerText()).replace(/\D/g, ""));
    const none = page.getByText("이 조건에 맞는 대상이 없습니다.");
    expect([await count("전체"), await count("모자이크"), await count("유지"), await count("변경됨")]).toEqual([5, 3, 2, 0]);
    await expect(laneFilter(page, "전체")).toHaveAttribute("aria-pressed", "true");

    await laneFilter(page, "유지").click();
    await expect(laneFilter(page, "유지")).toHaveAttribute("aria-pressed", "true");
    await expect(laneFilter(page, "전체")).toHaveAttribute("aria-pressed", "false");
    await expect(lanes(page)).toHaveCount(2);
    expect(await laneOrder(page)).toEqual(["D-5", "D-4"]);
    await laneFilter(page, "모자이크").click();
    await expect(lanes(page)).toHaveCount(3);
    expect(await laneOrder(page)).toEqual(["D-1", "D-2", "D-3"]);
    // the targets the review guide lists something to check about: each carries the flag
    const toCheck = await count("확인 필요");
    expect(toCheck).toBeGreaterThan(0);
    await laneFilter(page, "확인 필요").click();
    await expect(lanes(page)).toHaveCount(toCheck);
    await expect(checkFlags(page)).toHaveCount(toCheck);
    // nothing was edited: the list says so in words, in place of rows
    await laneFilter(page, "변경됨").click();
    await expect(lanes(page)).toHaveCount(0);
    await expect(none).toBeVisible();
    await laneFilter(page, "전체").click();
    await expect(lanes(page)).toHaveCount(5);
    await expect(none).toHaveCount(0);

    // an edit moves its target from one filter to another, and under "변경됨"
    await setMethod(page, "D-3", "keep");
    await expect(laneFilter(page, "변경됨")).toHaveText(/변경됨\s*1$/);
    expect([await count("전체"), await count("모자이크"), await count("유지")]).toEqual([5, 2, 3]);
    await laneFilter(page, "변경됨").click();
    await expect(lanes(page)).toHaveCount(1);
    expect(await laneOrder(page)).toEqual(["D-3"]);
  });

  test("a list longer than its area says how many targets are below, and a list that fits says nothing", async ({ page }) => {
    await sampleToReview(page);
    const more = page.getByRole("button", { name: /^아래 \d+건/ });
    await expect(lanes(page)).toHaveCount(5);
    await expect(more).toHaveCount(0);

    await openCaseAs(page, manyTargets);
    await expect(lanes(page)).toHaveCount(20);
    await expect(more).toBeVisible();
    // the number is that of the rows the area does not show
    const first = await saidBelow(page);
    measured("targets below", first);
    expect(first).toBeGreaterThan(0);
    expect(first).toBe(await rowsUnderListArea(page));
    // pressing it brings the next rows up, in the list's own area
    await more.click();
    await expect.poll(() => laneArea(page).evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
    await expect.poll(() => saidBelow(page)).toBeLessThan(first);
    await expect.poll(async () => (await saidBelow(page)) - (await rowsUnderListArea(page)), { message: "the number follows the list as it scrolls" }).toBe(0);
    // at the end of the list there is nothing below to count
    await laneArea(page).evaluate((el) => el.scrollTo(0, el.scrollHeight));
    await expect(more).toHaveCount(0);
    expect(await scrolled(page)).toBe(0);
  });

  test("with 20 targets the keys walk the whole list: the list follows the selection, and the page stays where it is", async ({ page }) => {
    test.setTimeout(60_000);
    await sampleToReviewOfMany(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    const order = await laneOrder(page);
    expect(order.length).toBe(20);
    await pick(page, order[0]);
    for (const id of order.slice(1)) {
      await page.keyboard.press("ArrowDown");
      await expect(judgment(page)).toHaveAttribute("data-decision", id);
    }
    // the last row was far below the list's area: it is inside it now, and the page did not move to show it
    const area = await box(laneArea(page));
    const last = await box(lane(page, order[19]));
    measured("list area / last row", `${area.top}–${area.bottom} / ${last.top}–${last.bottom}`);
    expect(last.top).toBeGreaterThanOrEqual(area.top - 1);
    expect(last.bottom).toBeLessThanOrEqual(area.bottom + 1);
    expect(await scrolled(page)).toBe(0);
    await expect(chosenLanes(page)).toHaveCount(1);
    // there is no row after the last
    await page.keyboard.press("ArrowDown");
    await expect(judgment(page)).toHaveAttribute("data-decision", order[19]);
  });

  test("a changed row keeps its marks in the columns of the other rows, and both ranges start at the same place", async ({ page }) => {
    await sampleToReview(page);
    const columns = async () => {
      const xs: number[] = [];
      for (const id of FIVE) xs.push((await box(laneTreatment(page, id))).left);
      return xs;
    };
    const before = await columns();
    measured("treatment column", before.join(" "));
    before.forEach((x, i) => expect(Math.abs(x - before[0]), FIVE[i]).toBeLessThanOrEqual(1));
    // a treatment changed (the recommendation struck through in the row), and an edit that keeps the treatment (the flag)
    await setMethod(page, "D-2", "keep");
    await expect(struck(page, "D-2")).toHaveText("모자이크");
    await pick(page, "D-3");
    await rangeFields(page).nth(1).fill("50");
    await expect(editFlag(page, "D-3")).toBeVisible();
    const after = await columns();
    measured("treatment column after the changes", after.join(" "));
    after.forEach((x, i) => expect(Math.abs(x - before[i]), FIVE[i]).toBeLessThanOrEqual(1));
    // the staff member is on screen twice: the two ranges are set one under the other
    await pick(page, "D-1");
    await expect(ranges(page)).toHaveCount(2);
    const [first, second] = [await box(ranges(page).nth(0)), await box(ranges(page).nth(1))];
    expect(Math.abs(first.left - second.left)).toBeLessThanOrEqual(1);
  });

  test("the picture starts where the list starts", async ({ page }) => {
    await sampleToReview(page);
    for (const size of DESKTOP) {
      await page.setViewportSize(size);
      await expect
        .poll(async () => Math.abs((await box(reviewPicture(page))).left - (await box(targetTimeline(page))).left), { message: `${size.width}×${size.height}` })
        .toBeLessThanOrEqual(1);
    }
  });

  test("a mark at a sentence's end can be matched to its ground: the grounds carry the same numbers", async ({ page }) => {
    await sampleToReview(page);
    for (const id of FIVE) {
      await pick(page, id);
      const marks = await reason(page)
        .locator(".gref")
        .evaluateAll((els) => els.map((el) => (el.textContent ?? "").trim()).filter((text) => /^E\d+$/.test(text)));
      if (id === "D-1") expect(marks.length, "the staff member's reason rests on provisions").toBeGreaterThan(0);
      const numbers = await grounds(page).locator(".ground-id").allInnerTexts();
      for (const mark of new Set(marks)) expect(numbers, `${id}: ${mark}`).toContain(mark);
    }
  });

  test("how the screen is read and its keys are behind one button, not written out over the list", async ({ page }) => {
    await sampleToReview(page);
    const help = helpPanel(page);
    // the panel is in the page, closed: what must not be there is a key cap that shows before the button is pressed
    await expect(targetTimeline(page).locator("kbd:visible")).toHaveCount(0);
    await expect(help).toBeHidden();
    const button = page.getByRole("button", { name: "읽는 법 · 단축키" });
    await expect(button).toHaveCount(1);
    await button.click();
    await expect(help).toBeVisible();
    await expect(help).toBeInViewport({ ratio: 1 });
    await expect(help.getByRole("heading")).toHaveText(["영상 표시", "문장 끝 표시", "단축키"]);
    // the three keys, each with what it does
    await expect(help.locator("dt")).toHaveCount(3);
    await expect(help.locator("kbd")).toHaveText(["Space", "←", "→", "↑", "↓"]);
    await expect(help.locator("dd")).toHaveText([/재생/, /1초/, /대상 이동/]);
    await page.keyboard.press("Escape");
    await expect(help).toBeHidden();
  });

  test("the reason is set to be read: 35 to 45 characters a line, lines at least 1.5 apart", async ({ page }) => {
    await sampleToReview(page);
    const set = await reason(page)
      .locator(".gline")
      .first()
      .evaluate((el) => {
        const style = getComputedStyle(el);
        const size = parseFloat(style.fontSize);
        return { size, perLine: Math.round(el.getBoundingClientRect().width / size), leading: Math.round((parseFloat(style.lineHeight) / size) * 100) / 100 };
      });
    measured("font size", set.size);
    measured("characters a line", set.perLine);
    measured("line height", set.leading);
    expect(set.leading).toBeGreaterThanOrEqual(1.5);
    expect(set.perLine).toBeGreaterThanOrEqual(35);
    expect(set.perLine).toBeLessThanOrEqual(45);
  });
});

test.describe("at 390 px nothing spills sideways", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("home", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: /예시 영상/ }).waitFor();
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });

  test("questions", async ({ page }) => {
    await sampleToQuestions(page);
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });

  test("review", async ({ page }) => {
    await sampleToReview(page);
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });

  test("review with a legally required mosaic taken off", async ({ page }) => {
    await sampleToReview(page);
    await setMethod(page, "D-2", "keep");
    await releaseChip(page).waitFor();
    await releaseMark(page, "D-2").waitFor();
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });

  test("review with 20 targets", async ({ page }) => {
    await sampleToReviewOfMany(page);
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });

  test("result", async ({ page }) => {
    await sampleToResult(page);
    const over = await sidewaysOverflow(page);
    measured("overflow", over);
    expect(over).toBeLessThanOrEqual(0);
  });
});

/* ================= fork home (design 46, stage 5): the home, and the screens of a case that wait ================= */

/** where the first line of a block of text stands: the bottom of a zero-size box set on its baseline */
const baselineOf = (locator: Locator) =>
  locator.first().evaluate((el) => {
    const probe = document.createElement("span");
    probe.style.cssText = "display:inline-block;width:0;height:0";
    el.prepend(probe);
    const y = probe.getBoundingClientRect().bottom;
    probe.remove();
    return Math.round(y);
  });

/** the icon a mark is drawn with (lucide names its icons in their class) */
const iconOf = (locator: Locator) => locator.locator("svg").first().evaluate((el) => [...el.classList].find((name) => name.startsWith("lucide-")) ?? "");

/** the mark and the words the work bar says each state with (CasePage.tsx: StatusMark, STATUS_LABEL) */
const STATE_OF: Record<string, { icon: string; words: string }> = {
  ANALYZING: { icon: "lucide-loader-circle", words: "영상 분석 중" },
  RENDERING: { icon: "lucide-loader-circle", words: "출력 영상 만드는 중" },
  AWAITING_REVIEW: { icon: "lucide-circle-alert", words: "검토 필요" },
  AWAITING_ANSWERS: { icon: "lucide-circle-alert", words: "질문 답변 필요" },
  AWAITING_AUDIT_CONFIRM: { icon: "lucide-circle-alert", words: "감사 권고 확인 필요" },
  PAUSED: { icon: "lucide-pause", words: "멈춤" },
  COMPLETED: { icon: "lucide-check", words: "완료" },
  FAILED: { icon: "lucide-x", words: "실패" },
  partial: { icon: "lucide-circle-dashed", words: "일부 구간만 실행" },
};

for (const size of DESKTOP) {
  test.describe(`home at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("the home hangs from the frame's left edge, and the screen after 분석 시작 has its two columns in the same places", async ({ page }) => {
      await homeWithCases(page, []);
      const brand = await box(page.locator(".app-header .brand"));
      const main = await box(homeMain(page));
      const aside = await box(homeAside(page));
      measured("home main left", main.left);
      measured("home main width", main.width);
      measured("home aside left", aside.left);
      expect(main.left).toBe(brand.left);
      // a column to read: it does not run wider than a line of the log can be followed across
      expect(main.width).toBeLessThanOrEqual(860);
      expect(aside.left).toBeGreaterThanOrEqual(main.left + main.width + 32);
      expect(aside.left + aside.width).toBeLessThanOrEqual(size.width - brand.left);

      // start the example: the screen that follows keeps both columns where they were
      await page.unroute("**/api/cases");
      await page.request.post("/api/lab/settings", { data: { speed: 0.5 } });
      await exampleButton(page).click();
      await startButton(page).click();
      await progressTitle(page).waitFor();
      const next = { main: await box(progressMain(page)), side: await box(progressSide(page)) };
      await page.request.post("/api/lab/settings", { data: { speed: 8 } });
      measured("progress main left", next.main.left);
      measured("progress side left", next.side.left);
      expect(next.main.left).toBe(main.left);
      expect(next.main.width).toBe(main.width);
      expect(next.side.left).toBe(aside.left);
    });

    test("the first screen holds the upload area, the example video, 분석 시작, the seven steps and the recent work", async ({ page }) => {
      await homeWithCases(page, MANY_CASES.slice(0, 3));
      await expect(sequenceRows(page)).toHaveCount(7);
      const parts: [string, Locator][] = [
        ["upload area", uploadArea(page)],
        ["example video", exampleButton(page)],
        ["분석 시작", startButton(page)],
        ["the last step of 진행 순서", sequenceRows(page).last()],
        ["the third recent case", recentRows(page).nth(2)],
      ];
      for (const [name, part] of parts) {
        const at = await span(part);
        measured(`${name} bottom`, at.bottom);
        expect(at.bottom, `${name} is on the first screen`).toBeLessThanOrEqual(size.height);
      }
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });

    test("the upload area is the largest thing to press, and the example video is a button of its own under it", async ({ page }) => {
      await homeWithCases(page, []);
      const area = await box(uploadArea(page));
      const example = await box(exampleButton(page));
      const start = await box(startButton(page));
      measured("upload area", `${area.width}×${area.height}`);
      measured("example button", `${example.width}×${example.height}`);
      expect(area.width * area.height).toBeGreaterThan(8 * start.width * start.height);
      expect(area.height).toBeGreaterThanOrEqual(120);
      // a control with an edge of its own, as tall as a button: not a word inside a sentence
      expect(example.height).toBeGreaterThanOrEqual(30);
      expect(await exampleButton(page).evaluate((el) => getComputedStyle(el).borderTopStyle)).toBe("solid");
      expect(example.top).toBeGreaterThanOrEqual(area.bottom);
      // …and the one filled action comes after both, clear of the upload area
      expect(start.top).toBeGreaterThanOrEqual(example.bottom);
      expect(start.top - area.bottom).toBeGreaterThanOrEqual(12);
    });
  });
}

test.describe("home, its parts", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("진행 순서 is the work bar's seven steps in the work bar's notation", async ({ page }) => {
    await sampleToIdentity(page);
    const bar = await page.locator(".workbar .step").evaluateAll((steps) =>
      steps.map((step) => {
        const mark = step.querySelector(".step-mark")!;
        const style = getComputedStyle(mark);
        return { name: step.querySelector(".step-name")?.textContent ?? "", width: style.width, height: style.height, radius: style.borderRadius, size: style.fontSize };
      }),
    );
    await homeWithCases(page, []);
    const rows = await sequenceRows(page).evaluateAll((items) =>
      items.map((item) => {
        const mark = item.querySelector(".step-mark");
        const style = mark ? getComputedStyle(mark) : null;
        return { name: item.querySelector(".how-name")?.textContent ?? "", number: mark?.textContent ?? "", width: style?.width, height: style?.height, radius: style?.borderRadius, size: style?.fontSize, words: (item.querySelector(".how-text")?.textContent ?? "").length };
      }),
    );
    expect(rows.map((row) => row.name)).toEqual(bar.map((step) => step.name));
    expect(rows.map((row) => row.number)).toEqual(["1", "2", "3", "4", "5", "6", "7"]);
    for (const row of rows) {
      expect({ width: row.width, height: row.height, radius: row.radius, size: row.size }, row.name).toEqual({ width: bar[0].width, height: bar[0].height, radius: bar[0].radius, size: bar[0].size });
      expect(row.words, `${row.name} says what happens in it`).toBeGreaterThan(8);
    }
    // the steps that can wait for the user say so in a word, and the others do not
    const asked = await sequenceRows(page).evaluateAll((items) => items.filter((item) => /응답/.test(item.querySelector(".how-asks")?.textContent ?? "")).map((item) => item.querySelector(".how-name")?.textContent));
    expect(asked).toEqual(["대상 확인", "법적 판단", "계획 검토", "감사"]);
    // the home is the upload step: its mark is the one of the step a case stands on (filled), the others are outlined
    const filled = await sequenceRows(page).evaluateAll((items) => items.map((item) => getComputedStyle(item.querySelector(".step-mark")!).backgroundColor !== "rgba(0, 0, 0, 0)"));
    expect(filled).toEqual([true, false, false, false, false, false, false]);
  });

  test("a recent case says its state with the work bar's mark and words, and each kind of state has a mark of its own", async ({ page }) => {
    await homeWithCases(page, MANY_CASES);
    await page.getByRole("button", { name: /나머지 \d+건/ }).click();
    await expect(recentRows(page)).toHaveCount(MANY_CASES.length);
    const kinds = new Map<string, string>();
    for (const [i, listed] of MANY_CASES.entries()) {
      const want = STATE_OF[listed.stoppedAfter ? "partial" : listed.status];
      const state = recentState(recentRows(page).nth(i));
      await expect(state, listed.name).toHaveText(want.words);
      expect(await iconOf(state), listed.name).toBe(want.icon);
      kinds.set(want.icon, want.words);
    }
    // running · waiting for an answer · paused · done · partly run · failed: six forms, told apart without their colours
    expect(kinds.size).toBe(6);
    // the bar itself, on a case that waits for an answer, draws the same mark
    await page.unroute("**/api/cases");
    await sampleToIdentity(page);
    expect(await iconOf(page.locator(".workbar .case-status-mark"))).toBe(STATE_OF.AWAITING_REVIEW.icon);
  });

  test("a recent case's name is shown whole, with when it was started", async ({ page }) => {
    await homeWithCases(page, MANY_CASES);
    const long = recentRows(page).nth(2);
    const name = long.locator(".recent-title");
    await expect(name).toHaveText(MANY_CASES[2].name);
    const set = await name.evaluate((el) => ({ cut: el.scrollWidth > el.clientWidth + 1, overflow: getComputedStyle(el).textOverflow, lines: Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)) }));
    measured("lines of the long name", set.lines);
    expect(set.cut).toBe(false);
    expect(set.overflow).not.toBe("ellipsis");
    expect(set.lines).toBeGreaterThan(1);
    await expect(long.locator(".recent-meta")).toContainText("31분 전");
    // the row is one link to the case, as wide as the list
    const row = await box(long);
    const list = await box(recent(page).locator("ul"));
    expect(row.width).toBe(list.width);
    expect(await long.evaluate((el) => el.tagName)).toBe("A");
  });

  test("the title of the recent work counts the cases that wait for an answer", async ({ page }) => {
    await homeWithCases(page, MANY_CASES);
    await expect(recentWaiting(page)).toHaveText("응답 필요 3");
    await homeWithCases(page, MANY_CASES.filter((c) => !c.status.startsWith("AWAITING")));
    await expect(recentWaiting(page)).toHaveCount(0);
  });

  test("more than eight cases: eight are listed and the rest opens in place", async ({ page }) => {
    await homeWithCases(page, MANY_CASES);
    await expect(recentRows(page)).toHaveCount(8);
    const more = page.getByRole("button", { name: "나머지 4건 보기" });
    await expect(more).toHaveAttribute("aria-expanded", "false");
    await more.click();
    await expect(recentRows(page)).toHaveCount(12);
    await expect(page.getByRole("button", { name: "최근 8건만 보기" })).toHaveAttribute("aria-expanded", "true");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    // eight or fewer: nothing to open
    await homeWithCases(page, MANY_CASES.slice(0, 8));
    await expect(recentRows(page)).toHaveCount(8);
    await expect(page.getByRole("button", { name: /나머지/ })).toHaveCount(0);
  });

  test("with no case yet the list says so in a sentence: the only dashed edge on the screen is the upload area's", async ({ page }) => {
    await homeWithCases(page, []);
    await expect(recent(page)).toContainText("아직 작업이 없습니다");
    const dashed = await page.locator("main.home *").evaluateAll((els) => els.filter((el) => getComputedStyle(el).borderTopStyle === "dashed").map((el) => el.className));
    expect(dashed).toEqual(["dropzone"]);
  });

  test("새 작업 and 최근 작업 stand on one line of text", async ({ page }) => {
    await homeWithCases(page, MANY_CASES.slice(0, 2));
    const title = page.getByRole("heading", { level: 1, name: "새 작업" });
    await expect(title).toBeVisible();
    const [left, right] = [await baselineOf(title), await baselineOf(recent(page).getByRole("heading"))];
    measured("baselines", `${left} / ${right}`);
    expect(Math.abs(left - right)).toBeLessThanOrEqual(1);
  });

  test("a chosen video is drawn as a chosen thing, and can be taken back", async ({ page }) => {
    await homeWithCases(page, []);
    await expect(startButton(page)).toBeDisabled();
    await expect(page.locator(".submit-note")).toHaveText("영상을 먼저 고르세요.");
    await exampleButton(page).click();
    await expect(uploadArea(page)).toHaveCount(0);
    const card = chosenSource(page);
    await expect(card).toBeVisible();
    // ink-edged, as a chosen choice card is
    const edge = await card.evaluate((el) => getComputedStyle(el).borderTopColor);
    const ink = await page.locator("body").evaluate(() => getComputedStyle(document.querySelector(".theme-service")!).getPropertyValue("--ink").trim());
    expect(edge).toBe(await page.evaluate((hex) => { const el = document.createElement("i"); el.style.color = hex; document.body.append(el); const c = getComputedStyle(el).color; el.remove(); return c; }, ink));
    await expect(startButton(page)).toBeEnabled();
    await expect(page.locator(".submit-note")).toHaveCount(0);
    await card.getByRole("button", { name: "바꾸기" }).click();
    await expect(uploadArea(page)).toBeVisible();
    await expect(startButton(page)).toBeDisabled();
  });
});

test.describe("home at 390 px", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("one column: the new case, then the recent work, then the steps, and nothing spills sideways", async ({ page }) => {
    await homeWithCases(page, MANY_CASES);
    const [area, list, steps] = [await box(uploadArea(page)), await box(recent(page)), await box(sequenceRows(page).first())];
    expect(list.top).toBeGreaterThan((await box(startButton(page))).bottom);
    expect(steps.top).toBeGreaterThan(list.bottom - 1);
    expect(area.width).toBeGreaterThanOrEqual(390 - 2 * 16 - 1);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    // each step still has its mark, its name and its line of what happens
    const first = sequenceRows(page).nth(3);
    await expect(first.locator(".how-name")).toBeVisible();
    await expect(first.locator(".how-text")).toBeVisible();
    await page.getByRole("button", { name: /나머지 \d+건/ }).click();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });
});

for (const size of DESKTOP) {
  test.describe(`a case that waits at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("analysis, legal judgment, audit and rendering stand in one frame: the title, the log, and beside them what comes next", async ({ page }) => {
      await sampleToReview(page);
      const next: Record<string, string> = { analyzing: "대상 확인", legal: "계획 검토", auditing: "감사", rendering: "결과" };
      const seen: { state: string; title: number; main: number; side: number; sideWidth: number }[] = [];
      for (const state of ["analyzing", "legal", "auditing", "rendering"] as const) {
        await openCaseAs(page, WAITING[state]);
        await expect(progressTitle(page)).toBeVisible();
        const [title, main, side] = [await box(progressTitle(page)), await box(progressMain(page)), await box(progressSide(page))];
        seen.push({ state, title: title.top, main: main.left, side: side.left, sideWidth: side.width });
        // the work starts right under the work bar, at the frame's left edge
        expect(title.top, state).toBeLessThanOrEqual(WORK_AREA_TOP);
        expect(main.left, state).toBe((await box(page.locator(".workbar .case-title"))).left);
        // the log, under a title of its own
        await expect(progressMain(page).getByRole("heading", { name: "진행 기록" })).toBeVisible();
        expect(await logLines(page).count(), state).toBeGreaterThan(0);
        // what comes next: the step after this one, drawn with the work bar's mark for a step to come
        await expect(progressSide(page).getByRole("heading", { name: "다음 순서" })).toBeVisible();
        await expect(nextStep(page).locator(".next-name"), state).toHaveText(next[state]);
        await expect(nextStep(page).locator(".step-mark"), state).toHaveText(String(["업로드", "영상 분석", "대상 확인", "법적 판단", "계획 검토", "감사", "결과"].indexOf(next[state]) + 1));
        expect(await sidewaysOverflow(page), state).toBeLessThanOrEqual(0);
      }
      measured("title top", seen.map((s) => s.title).join(" · "));
      measured("side left", seen.map((s) => s.side).join(" · "));
      for (const s of seen) expect({ title: s.title, main: s.main, side: s.side, sideWidth: s.sideWidth }, s.state).toEqual({ title: seen[0].title, main: seen[0].main, side: seen[0].side, sideWidth: seen[0].sideWidth });
    });

    test("a paused case says why in a notice, and its one action is in the decision bar at the bottom of the window", async ({ page }) => {
      await sampleToReview(page);
      await openCaseAs(page, WAITING.paused);
      const notice = pauseNotice(page);
      await expect(notice).toContainText("요청에 따라 멈췄습니다");
      // a caution, not an error: an edge and a title in the waiting colour on the white surface
      expect(await notice.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(255, 255, 255)");
      await expect(notice.locator("svg").first()).toBeVisible();
      const bar = decideBar(page);
      await expect(bar.getByRole("button", { name: "계속" })).toBeEnabled();
      await expect(progressMain(page).getByRole("button")).toHaveCount(0); // the action is the bar's, not the notice's
      const at = await box(bar);
      measured("decide bar", `${at.top}–${at.bottom}`);
      expect(at.bottom).toBe(size.height);
      expect(at.width).toBe(Math.min(size.width, 1920));
      expect((await box(notice)).bottom).toBeLessThan(at.top);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });
  });
}

test.describe("a case that waits", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("nothing on a waiting screen measures a progress it does not know, and the step is not said again as a header", async ({ page }) => {
    await sampleToReview(page);
    for (const state of ["analyzing", "legal", "auditing", "rendering"] as const) {
      await openCaseAs(page, WAITING[state]);
      const stage = page.locator("main.case-page > .stage");
      await expect(progressTitle(page)).toBeVisible();
      await expect(stage.locator('[role="progressbar"], [role="meter"], progress, meter'), state).toHaveCount(0);
      await expect(stage, state).not.toContainText(/\d\s?%/);
      // the work bar names the step and the state: under it there is no second list of steps and no heading that is the step's name
      await expect(stage.locator(".stepper"), state).toHaveCount(0);
      const step = (await page.locator('.workbar .step[aria-current="step"] .step-name').textContent()) ?? "";
      expect(await stage.getByRole("heading").allTextContents(), state).not.toContain(step);
      // the run is said to be working in words and with the spinner, and the screen has one title
      await expect(progressTitle(page), state).toHaveText(/고 있습니다$/);
      await expect(progressTitle(page).locator(".spinner"), state).toBeVisible();
      await expect(stage.getByRole("heading", { level: 2 }).filter({ visible: true }).first()).toHaveClass(/progress-title/);
    }
  });

  test("the log is whole and newest first, and each line says how long after the start it came, with its unit", async ({ page }) => {
    await sampleToReview(page);
    const lines = Array.from({ length: 15 }, (_, i) => ({ seq: i + 1, t: i * 21_500, text: `기록 ${i + 1}번째 줄입니다.`, tone: (["info", "done", "wait", "warn"] as const)[i % 4] }));
    await openCaseAs(page, (d) => {
      WAITING.legal(d);
      d.activity = lines;
    });
    await expect(logLines(page)).toHaveCount(15);
    await expect(logLines(page).first()).toContainText("기록 15번째");
    await expect(logLines(page).last()).toContainText("기록 1번째");
    const times = await logLines(page).locator(".feed-time").allTextContents();
    expect(times[0]).toBe("5분 1초");
    expect(times[14]).toBe("0초");
    for (const time of times) expect(time).toMatch(/^(\d+분 )?\d+초$/);
    // the four kinds of line are told apart by their marks: four different icons
    const icons = new Set<string>();
    for (let i = 0; i < 4; i += 1) icons.add(await iconOf(logLines(page).nth(i)));
    expect(icons.size).toBe(4);
    // a time is a number in the text face, not in the code face
    expect(await logLines(page).first().locator(".feed-time").evaluate((el) => getComputedStyle(el).fontFamily)).toContain("Pretendard");
  });

  test("the sub-steps of rendering say their state with a mark and in words that are shown", async ({ page }) => {
    await sampleToReview(page);
    await openCaseAs(page, WAITING.rendering);
    await expect(renderSteps(page)).toHaveCount(4);
    await expect(renderSteps(page).locator(".render-state")).toHaveText(["완료", "진행 중", "대기", "대기"]);
    for (const word of await renderSteps(page).locator(".render-state").all()) await expect(word).toBeVisible();
    // done: a check. In progress: the filled mark of the step a case stands on. To come: an outlined number.
    expect(await iconOf(renderSteps(page).nth(0).locator(".step-mark"))).toBe("lucide-check");
    const marks = await renderSteps(page).locator(".step-mark").evaluateAll((els) => els.map((el) => ({ text: el.textContent, filled: getComputedStyle(el).backgroundColor !== "rgba(0, 0, 0, 0)" })));
    expect(marks.slice(1)).toEqual([{ text: "2", filled: true }, { text: "3", filled: false }, { text: "4", filled: false }]);
    // what the render applies is beside it: how many targets get a mosaic and how many are kept, with the treatment marks
    const plan = progressSide(page).locator(".plan-counts");
    await expect(plan).toContainText(/모자이크 \d+건/);
    await expect(plan).toContainText(/유지 \d+건/);
    await expect(plan.locator(".swatch-mosaic")).toHaveCount(1);
    await expect(plan.locator(".swatch-keep")).toHaveCount(1);
    await expect(progressSide(page).getByRole("heading", { name: "출력 검증 항목" })).toBeVisible();
  });

  test("while the video is analysed the side says nothing has been found yet, and once it has, the four counts", async ({ page }) => {
    await sampleToReview(page);
    await openCaseAs(page, WAITING.analyzing);
    const found = progressSide(page).locator("section.found");
    await expect(found.getByRole("heading")).toHaveText("영상 분석 결과");
    await expect(found.locator("dl")).toHaveCount(0);
    await expect(found).toContainText("영상을 분석하면 여기에 정리됩니다.");
    await openCaseAs(page, WAITING.legal);
    await expect(found.locator("dt")).toHaveText(["사람", "번호판", "글자", "장면"]);
    await expect(found.locator("dd")).toHaveText(["2", "1", "3", "4"]);
    // the counts are a line of facts, not four headline figures
    expect(await found.locator("dd").first().evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeLessThanOrEqual(16);
    await expect(progressSide(page).getByRole("heading", { name: "사용자 답변" })).toBeVisible();
  });

  test("with reduced motion the spinner stands still and the screen still says the run is working", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await sampleToReview(page);
    await openCaseAs(page, WAITING.legal);
    await expect(progressTitle(page)).toHaveText(/고 있습니다$/);
    const spins = await progressTitle(page).locator(".spinner svg").evaluate((el) => el.getAnimations().some((a) => a.playState === "running" && (a.effect?.getComputedTiming().duration as number) > 50));
    expect(spins).toBe(false);
    await expect(page.locator(".workbar .case-status")).toContainText("법적 근거 분석 중");
  });

  test("a paused run with a cost cap keeps its field: a cap at or under what was spent cannot be sent", async ({ page }) => {
    await sampleToReview(page);
    const id = await openCaseAs(page, (d) => {
      WAITING.paused(d);
      Object.assign(d, { pauseReason: "budget", costUsd: 0.3021, costCapUsd: 0.3 });
    });
    await expect(pauseNotice(page)).toContainText("비용 상한에 닿아 멈췄습니다");
    const cap = page.getByLabel("새 비용 상한 (USD)");
    const go = decideBar(page).getByRole("button", { name: "상한 올리고 계속" });
    await expect(cap).toHaveValue("0.45");
    await expect(go).toBeEnabled();
    await cap.fill("0.2");
    await expect(go).toBeDisabled();
    await expect(page.locator("#pause-cap-hint")).toContainText("보다 크고");
    await cap.fill("0.6");
    const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === `/api/cases/${id}/resume`), go.click()]);
    expect(sent.postDataJSON()).toEqual({ costCapUsd: 0.6 });
  });
});

test.describe("a case that waits at 390 px", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("one column and nothing spills sideways: analysis, rendering, paused", async ({ page }) => {
    await sampleToReview(page);
    for (const state of ["analyzing", "legal", "rendering", "paused"] as const) {
      await openCaseAs(page, WAITING[state]);
      await expect(progress(page)).toBeVisible();
      const [main, side] = [await box(progressMain(page)), await box(progressSide(page))];
      expect(side.top, state).toBeGreaterThanOrEqual(main.bottom);
      expect(await sidewaysOverflow(page), state).toBeLessThanOrEqual(0);
    }
  });
});

test.describe("a page that does not exist", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("keeps the frame's header and says where to go, at the frame's left edge", async ({ page }) => {
    await page.goto("/no/such/page");
    const title = page.getByRole("heading", { level: 1, name: "없는 페이지입니다" });
    await expect(title).toBeVisible();
    const header = page.locator(".app-header");
    await expect(header).toBeVisible();
    await expect(header.getByRole("link", { name: "PrivFrame 홈" })).toHaveAttribute("href", "/");
    expect((await box(header)).height).toBe(48);
    expect((await box(title)).left).toBe((await box(header.locator(".brand"))).left);
    await expect(page.getByRole("link", { name: "서비스로" })).toHaveAttribute("href", "/");
    await expect(page.getByRole("link", { name: "실험실로" })).toHaveAttribute("href", "/lab");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });
});

/* ---------- fork `result` (design 46, stage 5): the result is a document that is read ---------- */
// The imports of this block are its own, so the list at the top of the file is not touched by it.
import { barsBottom, finalSummary, resultClock, resultDoc, resultIssues, resultLines, resultMedia, resultPicture, resultState, resultToc, sectionNames, stageIn, tocBar, tocHere, tocLink, tocNames } from "./helpers";

/**
 * The result's page was about 8,000 px tall in one sheet (1280: 8,061 · 1440: 7,972 · 1920: 8,121), 3,278 px of it
 * the judgments and 1,294 px the legal questions. Folded, the page is to be under three quarters of that, the
 * judgments one line a decision and the questions one line each. (The first number written here was 4,800: the text
 * set at 35 to 45 characters a line runs longer than it did across the whole window, and nothing was hidden to
 * reach a number — stage 5's record says so.)
 */
const RESULT_PAGE_MAX = 6000;
const RESULT_TARGETS_MAX = 700;
const RESULT_ISSUES_MAX = 500;

test.describe("result: a document with its contents in reach", () => {
  for (const size of DESKTOP) {
    test(`${size.width}×${size.height}: the conclusion, the final summary, the output picture and the downloads are on the first screen`, async ({ page }) => {
      await page.setViewportSize(size);
      await sampleToResult(page);
      await stageIn(page);
      const first = {
        contents: await box(resultToc(page)),
        conclusion: await box(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })),
        state: await box(resultState(page)),
        "final counts": await box(finalSummary(page).locator("dl")),
        picture: await box(resultPicture(page)),
        "video download": await box(resultMedia(page).getByText(/^출력 영상 · /)),
        "report PDF": await box(resultMedia(page).getByRole("link", { name: /보고서 PDF/ })),
      };
      const top = await barsBottom(page);
      for (const [name, b] of Object.entries(first)) {
        measured(`${name} bottom`, b.bottom);
        expect(b.top, `${name} is not under the bars`).toBeGreaterThanOrEqual(top);
        expect(b.bottom, `${name} is on the first screen`).toBeLessThanOrEqual(size.height);
      }
      const height = await page.evaluate(() => document.documentElement.scrollHeight);
      measured("page height", height);
      expect(height).toBeLessThanOrEqual(RESULT_PAGE_MAX);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
      const [targets, issues] = [await box(page.locator("#r-targets")), await box(page.locator("#r-issues"))];
      measured("judgments, folded", targets.height);
      measured("legal questions, folded", issues.height);
      expect(targets.height).toBeLessThanOrEqual(RESULT_TARGETS_MAX);
      expect(issues.height).toBeLessThanOrEqual(RESULT_ISSUES_MAX);

      // one line per decision under "대상별 판단", each short enough to scan; the judgments are behind them
      const lines = await resultLines(page).evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().height)));
      measured("decision lines", lines.join(","));
      expect(lines).toHaveLength(6);
      for (const h of lines) expect(h).toBeLessThanOrEqual(64);

      // every section starts at the same left edge and is as wide as the column
      const edges = await resultDoc(page).locator("section.result-section").evaluateAll((els) => els.map((el) => [Math.round(el.getBoundingClientRect().left), Math.round(el.getBoundingClientRect().width)]));
      expect(new Set(edges.map(([left]) => left)).size, "one left edge").toBe(1);
      expect(new Set(edges.map(([, width]) => width)).size, "one width").toBe(1);

      // the text that is read: 35 to 45 characters a line, lines at least 1.5 apart
      const set = await page.locator("#r-first .gline").first().evaluate((el) => {
        const style = getComputedStyle(el);
        const fontSize = parseFloat(style.fontSize);
        return { fontSize, perLine: Math.round(el.getBoundingClientRect().width / fontSize), leading: Math.round((parseFloat(style.lineHeight) / fontSize) * 100) / 100 };
      });
      measured("font size", set.fontSize);
      measured("characters a line", set.perLine);
      measured("line height", set.leading);
      expect(set.leading).toBeGreaterThanOrEqual(1.5);
      expect(set.perLine).toBeGreaterThanOrEqual(35);
      expect(set.perLine).toBeLessThanOrEqual(45);
    });

    test(`${size.width}×${size.height}: the contents stay beside the text, say where the reader is, and a time of the script moves a picture that is in view`, async ({ page }) => {
      await page.setViewportSize(size);
      await sampleToResult(page);
      await stageIn(page);
      // every section of the document is in the contents, in the document's order
      expect(await tocNames(page)).toEqual(await sectionNames(page));
      expect((await tocNames(page)).length).toBeGreaterThanOrEqual(12);
      await expect(tocHere(page)).toHaveText("최종 처리 요약");

      // a section chosen in the contents comes up right under the frame's bars; the contents and the picture are still there
      const bars = await barsBottom(page);
      await tocLink(page, "초 단위 스크립트").click();
      await expect(tocHere(page)).toHaveText("초 단위 스크립트");
      const head = await box(page.getByRole("heading", { name: "초 단위 스크립트", exact: true }));
      measured("chosen section top − bars", head.top - bars);
      expect(head.top).toBeGreaterThanOrEqual(bars);
      expect(head.top).toBeLessThanOrEqual(bars + 48);
      const rail = await box(resultToc(page));
      expect(rail.top).toBeGreaterThanOrEqual(bars);
      expect(rail.bottom).toBeLessThanOrEqual(size.height);

      // a time of the script moves the picture, and the picture is on the screen when it does
      const before = await resultClock(page);
      await page.locator("table.script tbody tr").nth(2).locator("td:first-child button").click();
      await expect.poll(() => resultClock(page)).not.toBe(before);
      const picture = await box(resultPicture(page));
      measured("picture top after a script time", picture.top);
      expect(picture.top).toBeGreaterThanOrEqual(bars);
      expect(picture.bottom).toBeLessThanOrEqual(size.height);

      // reading on, the mark follows the text; the last section, which the page cannot bring to the top, is marked when chosen
      await page.locator("#r-targets").evaluate((el) => el.scrollIntoView());
      await expect(tocHere(page)).toHaveText("대상별 판단");
      await tocLink(page, "인용한 근거").click();
      await expect(tocHere(page)).toHaveText("인용한 근거");
      await expect(tocHere(page)).toHaveCount(1);
    });
  }

  test("390 px: nothing spills with every fold and the contents open, and the contents bar stays under the work bar", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await sampleToResult(page);
    await stageIn(page);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    // first: the conclusion and the picture, under the bars (the step before may have left the page scrolled); the
    // downloads come with the picture, before the text
    const top = await barsBottom(page);
    const first = { conclusion: await box(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })), picture: await box(resultPicture(page)) };
    for (const [name, b] of Object.entries(first)) {
      measured(`${name} top / bottom`, `${b.top} / ${b.bottom}`);
      expect(b.top, `${name} is not under the bars`).toBeGreaterThanOrEqual(top);
      expect(b.bottom, name).toBeLessThanOrEqual(844);
    }
    const doc = await box(resultDoc(page));
    expect((await box(resultMedia(page).getByRole("link", { name: /보고서 PDF/ }))).bottom).toBeLessThanOrEqual(doc.top);

    await page.getByRole("button", { name: "모두 펼치기" }).click();
    for (const head of await resultIssues(page).locator("> summary").all()) await head.click();
    const open = await sidewaysOverflow(page);
    measured("overflow, folds open", open);
    expect(open).toBeLessThanOrEqual(0);

    // the bar names the section being read and opens the list; a section chosen there closes it and comes up under the bar
    await tocBar(page).click();
    await expect(tocBar(page)).toHaveAttribute("aria-expanded", "true");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    await tocLink(page, "출력 검증").click();
    await expect(tocBar(page)).toHaveAttribute("aria-expanded", "false");
    await expect(tocBar(page)).toContainText("출력 검증");
    const bars = await barsBottom(page);
    const bar = await box(tocBar(page));
    measured("contents bar top − bars", bar.top - bars);
    expect(Math.abs(bar.top - bars)).toBeLessThanOrEqual(1);
    const head = await box(page.getByRole("heading", { name: "출력 검증", exact: true }));
    expect(head.top).toBeGreaterThanOrEqual(bar.bottom);
    expect(head.top).toBeLessThanOrEqual(bar.bottom + 48);

    // a time of the script brings the picture to the screen, and one press goes back to the row that was read
    const time = page.locator("table.script tbody tr").nth(2).locator("td:first-child button");
    await time.scrollIntoViewIfNeeded();
    const at = await page.evaluate(() => window.scrollY);
    await time.click();
    await expect(resultPicture(page)).toBeInViewport({ ratio: 1 });
    await resultMedia(page).getByRole("button", { name: "읽던 자리로 돌아가기" }).click();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(at);
  });
});
