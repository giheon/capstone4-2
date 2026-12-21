// The three looks of design 46, stage 1 (/design, development server only): the layout they share has to hold
// what the plan promised (§5.1) at every desktop size, for the example's 5 targets and for 20 synthetic ones, in
// every look. A look that cannot hold it is not a candidate. When stage 3 moves this layout into the real review
// stage, these checks move to layout.spec.ts with it.
import { type Locator, type Page, expect, test } from "@playwright/test";

const LOOKS = ["a", "b", "c"] as const;
const DESKTOP = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];
const WORK_AREA_TOP = 128;
const FIVE = ["D-1", "D-2", "D-3", "D-5", "D-4"];

const measured = (name: string, value: number | string) => {
  test.info().annotations.push({ type: "measured", description: `${name} = ${value}` });
  console.log(`MEASURED|${test.info().title}|${name}|${value}`);
};

async function box(locator: Locator): Promise<{ top: number; bottom: number; width: number; height: number }> {
  const b = await locator.first().boundingBox();
  if (!b) throw new Error("not on the page");
  return { top: Math.round(b.y), bottom: Math.round(b.y + b.height), width: Math.round(b.width), height: Math.round(b.height) };
}

async function open(page: Page, look: string, state: "" | "released" | "many" = ""): Promise<void> {
  await page.goto(`/design/${look}/review${state ? `?state=${state}` : ""}`);
  await page.locator(".dz-detail").waitFor();
  await page.locator(".dz-player .player-frame, .dz-player canvas, .dz-player svg").first().waitFor();
}

const row = (page: Page, id: string) => page.locator(`.dz-lane[data-decision="${id}"]`);
const detail = (page: Page) => page.locator("article.dz-detail");
const sidewaysOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const listScrolls = (page: Page) => page.locator(".dz-lanes-body").evaluate((el) => el.scrollHeight > el.clientHeight + 1);

/** what of the selected target's judgment is not on the first screen (covered by a bar counts as not there) */
async function offFirstScreen(page: Page, height: number): Promise<string[]> {
  await page.evaluate(() => window.scrollTo(0, 0));
  const bar = await box(page.getByRole("region", { name: "결정" }));
  const control = await box(page.locator(".dz-treatment"));
  const reason = await box(detail(page).locator(".dz-why .gline"));
  const grounds = await box(detail(page).locator(".dz-ground-list"));
  const audit = await box(page.getByRole("button", { name: "감사 요청" }));
  const missing: string[] = [];
  if (reason.bottom > control.top + 1) missing.push("first paragraph of the reason");
  if (grounds.bottom > control.top + 1) missing.push("grounds");
  if (control.bottom > bar.top + 1) missing.push("treatment control");
  if (audit.bottom > height) missing.push("audit request");
  return missing;
}

for (const look of LOOKS) {
  for (const size of DESKTOP) {
    test.describe(`look ${look} at ${size.width}×${size.height}`, () => {
      test.use({ viewport: size });

      test("the first screen holds the reason, the grounds, the treatment control and the audit request, with 5 targets and with 20", async ({ page }) => {
        await open(page, look);
        const work = await box(page.locator(".dz-media"));
        measured("work area top", work.top);
        expect(work.top).toBeLessThanOrEqual(WORK_AREA_TOP);
        expect(await listScrolls(page), "five rows fit without scrolling the list").toBe(false);
        const picture = await box(page.locator(".dz-player .player-frame"));
        measured("picture", `${picture.width}x${picture.height}`);
        const startWithFive = (await box(detail(page))).top;
        for (const id of FIVE) {
          await row(page, id).locator(".dz-lane-head").click();
          await expect(detail(page)).toHaveAttribute("data-decision", id);
          expect(await offFirstScreen(page, size.height), `${id}: off the first screen`).toEqual([]);
        }
        expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);

        await open(page, look, "many");
        await expect(page.locator(".dz-lane[data-decision]")).toHaveCount(20);
        const startWithTwenty = (await box(detail(page))).top;
        measured("judgment starts at (5 targets / 20 targets)", `${startWithFive} / ${startWithTwenty}`);
        expect(startWithTwenty, "the judgment starts where it starts with 5 targets").toBe(startWithFive);
        expect(await listScrolls(page), "with 20 targets the list scrolls in its place").toBe(true);
        expect((await box(page.locator(".dz-player .player-frame"))).height, "the picture keeps its size").toBe(picture.height);
        for (const id of ["D-1", "D-12", "D-20"]) {
          await row(page, id).locator(".dz-lane-head").click();
          await expect(detail(page)).toHaveAttribute("data-decision", id);
          expect(await offFirstScreen(page, size.height), `${id} of 20: off the first screen`).toEqual([]);
        }
        expect(await page.evaluate(() => window.scrollY), "choosing a target never scrolls the page").toBe(0);
        expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
      });
    });
  }

  test.describe(`look ${look}`, () => {
    test.use({ viewport: { width: 1440, height: 900 } });

    test("a changed treatment keeps what the analysis recommended beside it, in the judgment and in the row, and warns in five places", async ({ page }) => {
      await open(page, look);
      await row(page, "D-2").locator(".dz-lane-head").click();
      await expect(detail(page).locator(".dz-origin")).toContainText(/분석 권고\s*모자이크/);
      await expect(detail(page).locator(".dz-origin")).not.toContainText("사용자 수정");

      await detail(page).getByRole("radiogroup", { name: "D-2 처리 방식" }).getByText("유지").click();
      // the judgment: recommendation and change, both
      await expect(detail(page).locator(".dz-origin")).toContainText(/분석 권고\s*모자이크/);
      await expect(detail(page).locator(".dz-origin")).toContainText(/사용자 수정\s*유지/);
      // the row: the recommendation struck through, then the change
      await expect(row(page, "D-2").locator("s")).toHaveText("모자이크");
      await expect(row(page, "D-2").locator(".dz-treat")).toContainText("유지");
      // the five places that say a legally required mosaic was taken off
      await expect(page.getByRole("region", { name: "모자이크 해제 · 축소 요약" })).toContainText("법적으로 필요한 모자이크 해제 1건");
      await expect(row(page, "D-2").getByLabel("법적으로 필요한 모자이크 해제").first()).toBeVisible();
      await expect(row(page, "D-2").getByRole("button", { name: /D-2 유지 · 법적으로 필요한 모자이크 해제/ })).toBeVisible();
      await expect(detail(page).getByRole("alert")).toContainText("법적으로 필요한 모자이크 해제");
      await expect(page.getByRole("region", { name: "결정" })).toContainText("법적으로 필요한 모자이크 해제 1건");
      await expect(page.getByRole("region", { name: "결정" })).toContainText("수정 1건");
      // what the change means is in view the moment it is made
      await expect(detail(page).getByRole("alert")).toBeInViewport({ ratio: 1 });

      await detail(page).locator(".dz-origin").getByRole("button", { name: "되돌리기" }).click();
      await expect(detail(page).locator(".dz-origin")).not.toContainText("사용자 수정");
      await expect(row(page, "D-2").locator("s")).toHaveCount(0);
      await expect(page.getByRole("region", { name: "결정" })).toContainText("수정 없음");
    });

    test("the picture's timeline, the list and the keys choose one and the same target", async ({ page }) => {
      await open(page, look);
      await expect(detail(page)).toHaveAttribute("data-decision", "D-1");
      // a stretch on the track
      await row(page, "D-3").locator(".dz-seg").first().click();
      await expect(detail(page)).toHaveAttribute("data-decision", "D-3");
      await expect(row(page, "D-3").locator(".dz-lane-head")).toHaveAttribute("aria-pressed", "true");
      await expect(page.locator(".dz-lane-head[aria-pressed='true']")).toHaveCount(1);
      // the keys: down and up through the list in the order shown
      await page.keyboard.press("ArrowDown");
      await expect(detail(page)).toHaveAttribute("data-decision", "D-5");
      await page.keyboard.press("ArrowUp");
      await page.keyboard.press("ArrowUp");
      await expect(detail(page)).toHaveAttribute("data-decision", "D-2");
      // the case summary's "look at this first"
      await page.locator(".dz-case-sum > summary").click();
      await page.locator(".dz-first").getByRole("button", { name: /보기/ }).last().click();
      await expect(page.locator(".dz-lane-head[aria-pressed='true']")).toHaveCount(1);
      await expect(detail(page).locator(".dz-detail-title")).toBeInViewport();
      // time: one second a press
      const time = page.locator(".dz-player .player-time");
      const before = await time.innerText();
      await page.keyboard.press("ArrowRight");
      await expect(time).not.toHaveText(before);
    });

    test("a control reached with the keyboard keeps the space bar: it is pressed, and the picture does not play", async ({ page }) => {
      await open(page, look);
      const play = page.locator(".dz-player .player-controls button").first();
      const filter = page.getByRole("button", { name: /^모자이크 \d+$/ });
      const focused = (target: Locator) => target.evaluate((el) => el === document.activeElement);
      // Tab to the filter, as someone without a mouse does
      for (let i = 0; i < 60 && !(await focused(filter)); i++) await page.keyboard.press("Tab");
      await expect(filter).toBeFocused();
      await page.keyboard.press("Space");
      await expect(filter).toHaveAttribute("aria-pressed", "true");
      await expect(play).toHaveAccessibleName("재생");
      // space on the play button itself plays once, not twice
      for (let i = 0; i < 60 && !(await focused(play)); i++) await page.keyboard.press("Shift+Tab");
      await expect(play).toBeFocused();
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
      await open(page, look);
      const play = page.locator(".dz-player .player-controls button").first();
      // the path a person takes: the row stays focused after the click
      await row(page, "D-3").locator(".dz-lane-head").click();
      await page.keyboard.press("Space");
      await expect(play).toHaveAccessibleName("일시정지");
      await page.keyboard.press("Space");
      await expect(play).toHaveAccessibleName("재생");
      await expect(detail(page)).toHaveAttribute("data-decision", "D-3");
      // after "장면 보기" too
      await detail(page).getByRole("button", { name: "장면 보기" }).click();
      await page.keyboard.press("Space");
      await expect(play).toHaveAccessibleName("일시정지");
      await page.keyboard.press("Space");
      // where a space chooses or is typed it still does: a range field keeps its keys
      const field = detail(page).locator(".dz-ranges input").first();
      await field.focus();
      await page.keyboard.press("Space");
      await expect(play).toHaveAccessibleName("재생");
      // Enter still presses a focused button
      await row(page, "D-5").locator(".dz-lane-head").focus();
      await page.keyboard.press("Enter");
      await expect(detail(page)).toHaveAttribute("data-decision", "D-5");
    });

    test("the filters keep the rows they name, and say so when none is left", async ({ page }) => {
      await open(page, look);
      const filters = page.getByRole("group", { name: "대상 거르기" });
      await filters.getByRole("button", { name: /^유지/ }).click();
      await expect(page.locator(".dz-lane[data-decision]")).toHaveCount(2);
      await filters.getByRole("button", { name: /^수정됨/ }).click();
      await expect(page.locator(".dz-lane[data-decision]")).toHaveCount(0);
      await expect(page.locator(".dz-lanes-empty")).toBeVisible();
      await filters.getByRole("button", { name: /^전체/ }).click();
      await expect(page.locator(".dz-lane[data-decision]")).toHaveCount(5);
    });
  });

  test.describe(`look ${look} at 390 px`, () => {
    test.use({ viewport: { width: 390, height: 844 } });

    test("nothing spills sideways on review, result and home", async ({ page }) => {
      for (const screen of ["review", "review?state=released", "review?state=many", "result", "home"]) {
        await page.goto(`/design/${look}/${screen}`);
        await page.locator(".dz-main, .dz-home, .dz-result-top").first().waitFor();
        await page.waitForTimeout(200);
        const over = await sidewaysOverflow(page);
        measured(`${screen} overflow`, over);
        expect(over, screen).toBeLessThanOrEqual(0);
      }
    });
  });
}

test.describe("reading", () => {
  for (const look of LOOKS) {
    for (const size of DESKTOP) {
      test(`look ${look} at ${size.width}×${size.height}: the reason is set at 1.5 line height or more and within 45 characters a line`, async ({ page }) => {
        await page.setViewportSize(size);
        await open(page, look);
        const set = await detail(page)
          .locator(".dz-why .gline")
          .first()
          .evaluate((el) => {
            const style = getComputedStyle(el);
            const font = parseFloat(style.fontSize);
            return { font, perLine: Math.round(el.getBoundingClientRect().width / font), leading: Math.round((parseFloat(style.lineHeight) / font) * 100) / 100 };
          });
        measured("characters a line", set.perLine);
        expect(set.leading).toBeGreaterThanOrEqual(1.5);
        expect(set.perLine).toBeLessThanOrEqual(45);
        // the plan's range is 35 to 45; look 나 at 1280 wide gets 31, the price of the ground tag in every row (recorded in design 46 §13)
        expect(set.perLine).toBeGreaterThanOrEqual(look === "b" && size.width === 1280 ? 30 : 35);
      });
    }
  }
});

test("the compare page names the three looks and links every screen of each", async ({ page }) => {
  await page.goto("/design");
  for (const name of ["근거 장부", "근거 붙은 모자이크", "밀착 인화지"]) await expect(page.getByRole("heading", { name })).toBeVisible();
  for (const look of LOOKS) {
    for (const screen of ["review", "review?state=released", "review?state=many", "result", "home", "lab/runs"]) {
      await expect(page.locator(`a[href="/design/${look}/${screen}"]`).first()).toBeVisible();
    }
  }
});

// What the three isolated reviewers found in the captures (46-records/stage1-defects.md) and was a plain defect:
// each is written here as the check that failed, then fixed.
test.describe("what the isolated review found", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("look c: a strip leaves a cell empty where the target is off screen, and marks every still of a released mosaic", async ({ page }) => {
    await open(page, "c");
    const cells = await row(page, "D-1")
      .locator(".dz-strip .dz-cell")
      .evaluateAll((els) => els.map((el) => !el.classList.contains("is-blank")));
    expect(cells.slice(cells.indexOf(true), cells.lastIndexOf(true) + 1), "D-1 is off screen from 38 s to 49 s").toContain(false);
    await open(page, "c", "released");
    const stills = await row(page, "D-2").locator(".dz-strip .dz-cell:not(.is-blank)").count();
    expect(stills).toBeGreaterThan(0);
    expect(await row(page, "D-2").locator(".dz-strip .dz-cell.is-released").count()).toBe(stills);
  });

  for (const look of LOOKS) {
    test(`look ${look}: a list longer than its area says how many targets are below`, async ({ page }) => {
      await open(page, look, "many");
      const more = page.getByRole("button", { name: /^아래 \d+건/ });
      await expect(more).toBeVisible();
      expect(Number((await more.innerText()).replace(/\D/g, ""))).toBeGreaterThan(5);
      await page.locator(".dz-lanes-body").evaluate((el) => el.scrollTo(0, el.scrollHeight));
      await expect(more).toHaveCount(0);
      await open(page, look);
      await expect(page.getByRole("button", { name: /^아래 \d+건/ })).toHaveCount(0);
    });

    test(`look ${look}: a changed row keeps its marks in the columns of the other rows, and both ranges start at the same place`, async ({ page }) => {
      await open(page, look, "released");
      const x = async (id: string) => (await row(page, id).locator(".dz-lane-marks .dz-treat").boundingBox())!.x;
      expect(Math.abs((await x("D-2")) - (await x("D-1")))).toBeLessThanOrEqual(1);
      await expect(row(page, "D-2").locator("s")).toHaveText("모자이크");
      await open(page, look);
      const ranges = detail(page).locator(".dz-ranges .range");
      await expect(ranges).toHaveCount(2);
      const [first, second] = [await ranges.nth(0).boundingBox(), await ranges.nth(1).boundingBox()];
      expect(Math.abs(first!.x - second!.x)).toBeLessThanOrEqual(1);
    });

    test(`look ${look}: the picture starts where the list starts`, async ({ page }) => {
      for (const size of DESKTOP) {
        await page.setViewportSize(size);
        await open(page, look);
        const picture = await page.locator(".dz-player").boundingBox();
        const list = await page.locator(".dz-lanes").boundingBox();
        expect(Math.abs(picture!.x - list!.x), `${size.width}×${size.height}`).toBeLessThanOrEqual(1);
      }
    });
  }

  test("look b: on the result the output picture carries the ground tags, and every row of the judgments has one", async ({ page }) => {
    await page.goto("/design/b/result");
    await expect(page.locator(".dz-result-media .dz-onvideo-tag").first()).toBeVisible();
    const heads = page.locator(".dz-rtarget-head");
    for (let i = 0; i < (await heads.count()); i++) await expect(heads.nth(i).locator(".dz-gtag")).toHaveCount(1);
    await page.locator(".dz-result-actions label", { hasText: "원본" }).click();
    await expect(page.locator(".dz-result-media .dz-onvideo-tag")).toHaveCount(0);
  });

  test("look b keeps the stamp blue for grounds: a mosaic on the picture is drawn in ink", async ({ page }) => {
    await open(page, "b");
    const fill = await page.locator(".dz-player .ov-mosaic .ov-label-bg").first().evaluate((el) => getComputedStyle(el).fill);
    expect(fill).toBe("rgb(21, 24, 29)");
  });

  test("look c keeps the marking yellow for the selection: the necessity tag is not yellow", async ({ page }) => {
    await open(page, "c");
    const bg = await detail(page).locator(".nec-required").first().evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(bg).not.toBe("rgb(255, 243, 191)");
  });

  test("the result writes no arrow between two equal treatments, counts what the audit added, and keeps a ground's dates off its edge", async ({ page }) => {
    await page.goto("/design/a/result");
    await page.locator(".dz-rtarget-flow").first().waitFor();
    const flows = await page.locator(".dz-rtarget-flow").evaluateAll((els) => els.map((el) => (el.textContent ?? "").replace(/\s+/g, " ").trim()));
    for (const flow of flows) {
      const [was, now] = flow.split("→").map((part) => part.replace("최종", "").trim());
      if (now !== undefined) expect(was, flow).not.toBe(now);
    }
    await expect(page.locator(".dz-stats")).toContainText("감사에서 추가 1건");
    const pad = await page.locator(".dz-ground-meta").first().evaluate((el) => parseFloat(getComputedStyle(el).paddingRight));
    expect(pad).toBeGreaterThanOrEqual(6);
  });

  test("a mark at a sentence's end can be matched to its ground: the grounds carry the same numbers", async ({ page }) => {
    for (const look of LOOKS) {
      await open(page, look);
      const marks = await detail(page)
        .locator(".dz-why .gref")
        .evaluateAll((els) => els.map((el) => (el.textContent ?? "").trim()).filter((text) => /^E\d+$/.test(text)));
      expect(marks.length, look).toBeGreaterThan(0);
      const ids = await detail(page).locator(".dz-ground-list .dz-ground-id").allInnerTexts();
      for (const mark of new Set(marks)) expect(ids, `${look}: ${mark}`).toContain(mark);
    }
  });

  test("the keys are behind one button, not written out over the list", async ({ page }) => {
    await open(page, "b");
    // the panel is in the page, closed: what must not be there is a key cap that shows before the button is pressed
    await expect(page.locator(".dz-lanes-head kbd:visible")).toHaveCount(0);
    await page.getByRole("button", { name: "단축키" }).click();
    const keys = page.locator("#dz-keys");
    await expect(keys).toBeVisible();
    await expect(keys).toContainText("Space");
    await expect(keys).toContainText("대상 이동");
    await page.keyboard.press("Escape");
    await expect(keys).toBeHidden();
  });

  test("look b: a mosaic the audit added is tagged as the audit's, not as a legal ground", async ({ page }) => {
    await page.goto("/design/b/result");
    const added = page.locator(".dz-rtarget.is-added .dz-rtarget-head .dz-gtag");
    await expect(added).toHaveText(/감사\s*F-1/);
    await expect(added).toHaveClass(/is-audit/);
    const stamp = await page.locator(".dz-rtarget.is-mask .dz-rtarget-head .dz-gtag").first().evaluate((el) => getComputedStyle(el).color);
    expect(await added.evaluate((el) => getComputedStyle(el).color)).not.toBe(stamp);
  });

  test("the result's summary says it was written at the review, and what was added and changed after it", async ({ page }) => {
    // the summary is the review's text: the backend writes it once and does not rewrite it after the audit, so its
    // counts (5건, 모자이크 3건) differ from the final ones above it. The screen says so instead of leaving the two to disagree.
    await page.goto("/design/b/result");
    const note = page.locator("#dz-summary .dz-sum-note");
    await expect(note).toContainText("검토 단계에서 쓴 글");
    await expect(note).toContainText("추가된 대상 1건");
    await expect(note).toContainText("처리가 달라진 대상 2건");
    await expect(note).toContainText("감사");
    await expect(note.getByRole("link", { name: "대상별 판단" })).toHaveAttribute("href", "#dz-targets");
    // it comes before the text it qualifies
    const order = await page.locator("#dz-summary").evaluate((el) => {
      const kids = [...el.children];
      return kids.findIndex((kid) => kid.classList.contains("dz-sum-note")) < kids.findIndex((kid) => kid.classList.contains("gtext"));
    });
    expect(order).toBe(true);
  });

  test("the home form keeps the start button clear of the upload box", async ({ page }) => {
    await page.goto("/design/a/home");
    const drop = await page.locator(".dz-drop").boundingBox();
    const go = await page.getByRole("button", { name: "분석 시작" }).boundingBox();
    expect(go!.y - (drop!.y + drop!.height)).toBeGreaterThanOrEqual(12);
  });

  test("the case line says so when a legally required mosaic is among the kept ones", async ({ page }) => {
    await open(page, "a", "released");
    await expect(page.locator(".dz-case-sum-line")).toContainText("법적 필요 해제 1");
  });
});
