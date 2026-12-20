// The foundations of design 46 stage 2, checked on the specimen page (/design/parts, development only): the tokens
// of the service theme and the standard parts, drawn by the service's own sheets.
import { type Locator, type Page, expect, test } from "@playwright/test";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ page }) => {
  await page.goto("/design/parts");
  await page.getByRole("heading", { level: 1, name: "기반 견본" }).waitFor();
});

test("the specimen shows the work bar and the nine standard parts by name", async ({ page }) => {
  const names = await page.locator(".pt-part-head h3").allInnerTexts();
  for (const name of ["작업 바", "버튼", "꼬리표", "알림 상자", "선택 카드", "탭", "구분 목록", "키–값 목록", "표", "결정 바"]) expect(names, name).toContain(name);
});

test("the service theme carries the spacing steps, the type roles, the layers and the frame's two rows", async ({ page }) => {
  const tokens = await page.locator(".theme-service").first().evaluate((el) => {
    const style = getComputedStyle(el);
    const read = (name: string) => style.getPropertyValue(name).trim();
    // a token that names another resolves where it is used: measure the ones that are lengths on a probe
    const px = (name: string) => {
      const probe = document.createElement("div");
      probe.style.cssText = `position:absolute;width:var(${name});font-size:var(${name})`;
      el.appendChild(probe);
      const value = getComputedStyle(probe).width;
      probe.remove();
      return value;
    };
    return {
      steps: ["--s-1", "--s-2", "--s-3", "--s-4", "--s-5", "--s-6", "--s-8", "--s-10", "--s-12"].map(px),
      header: px("--header-h"),
      workbar: px("--workbar-h"),
      decide: px("--decide-h"),
      body: px("--fs-body"),
      title: px("--fs-title"),
      layers: ["--z-sticky", "--z-bar", "--z-workbar", "--z-header", "--z-overlay"].map((name) => Number(read(name))),
      titleWeight: read("--fw-title"),
      keep: read("--m-keep"),
      mosaic: read("--m-mosaic"),
      err: read("--err"),
      font: read("--font-sans"),
    };
  });
  expect(tokens.steps).toEqual(["4px", "8px", "12px", "16px", "20px", "24px", "32px", "40px", "48px"]);
  expect([tokens.header, tokens.workbar, tokens.decide]).toEqual(["48px", "48px", "56px"]);
  expect([tokens.body, tokens.title, tokens.titleWeight]).toEqual(["15px", "20px", "800"]);
  expect([...tokens.layers].sort((a, b) => a - b)).toEqual(tokens.layers);
  // the names the video canvas reads are still there
  for (const value of [tokens.keep, tokens.mosaic, tokens.err, tokens.font]) expect(value).not.toBe("");
});

test("a mosaic and a kept range are told apart by form: the two are the same ink", async ({ page }) => {
  const mosaic = page.locator(".pt-seg.seg-mosaic");
  const keep = page.locator(".pt-seg.seg-keep");
  const look = (el: Element) => {
    const style = getComputedStyle(el);
    return { image: style.backgroundImage, fill: style.backgroundColor, ring: style.boxShadow };
  };
  const m = await mosaic.evaluate(look);
  const k = await keep.evaluate(look);
  expect(m.image, "a mosaic is a pattern").toContain("conic-gradient");
  expect(k.image, "a kept range has no fill").toBe("none");
  expect(k.fill).toBe("rgba(0, 0, 0, 0)");
  expect(k.ring, "a kept range is an outline").not.toBe("none");
  const same = await page.locator(".theme-service").first().evaluate((el) => getComputedStyle(el).getPropertyValue("--m-keep").trim() === getComputedStyle(el).getPropertyValue("--m-mosaic").trim());
  expect(same).toBe(true);
});

test("tabs: one stop in the tab order, the arrows move and select, Home and End jump", async ({ page }) => {
  const tabs = page.getByRole("tablist", { name: "검토 항목" }).getByRole("tab");
  await expect(tabs).toHaveCount(3);
  expect(await tabs.evaluateAll((els) => els.map((el) => (el as HTMLElement).tabIndex))).toEqual([0, -1, -1]);
  await tabs.nth(0).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tabs.nth(1)).toBeFocused();
  await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tabpanel")).toHaveText("사실 3건");
  await page.keyboard.press("End");
  await expect(tabs.nth(2)).toBeFocused();
  await expect(page.getByRole("tabpanel")).toHaveText("미답 질문 1건");
  await page.keyboard.press("ArrowRight");
  await expect(tabs.nth(0)).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(tabs.nth(2)).toBeFocused();
  await page.keyboard.press("Home");
  await expect(tabs.nth(0)).toHaveAttribute("aria-selected", "true");
  expect(await tabs.evaluateAll((els) => els.map((el) => (el as HTMLElement).tabIndex))).toEqual([0, -1, -1]);
  // the panel is named by the tab that shows it
  await expect(page.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "pt-tab-decisions");
});

test("a notice says its tone on its edge and its title; the sentence stays ink", async ({ page }) => {
  const notice = page.locator(".notice.tone-err");
  const colours = await notice.evaluate((el) => {
    const root = getComputedStyle(el.closest(".theme-service")!);
    const probe = (value: string) => {
      const span = document.createElement("span");
      span.style.color = value;
      el.appendChild(span);
      const rgb = getComputedStyle(span).color;
      span.remove();
      return rgb;
    };
    return {
      edge: getComputedStyle(el).borderTopColor,
      title: getComputedStyle(el.querySelector(".notice-title")!).color,
      sentence: getComputedStyle(el.querySelector(".notice-body")!).color,
      err: probe(root.getPropertyValue("--err")),
      ink: probe(root.getPropertyValue("--ink")),
    };
  });
  expect(colours.edge).toBe(colours.err);
  expect(colours.title).toBe(colours.err);
  expect(colours.sentence).toBe(colours.ink);
  // the surfaces are white and ruled: the one notice with a filled ground is the red one
  const fill = (tone: string) => page.locator(`.notice${tone}`).first().evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(await fill(".tone-ok")).toBe("rgb(255, 255, 255)");
  expect(await fill(".tone-warn")).toBe("rgb(255, 255, 255)");
  expect(await fill(".tone-err")).not.toBe("rgb(255, 255, 255)");
});

/** one row of the specimen's work bars, by the state it shows */
const bar = (page: Page, state: string) => page.locator(`.pt-bars figure[data-state="${state}"] .workbar`);
const STATES = ["running", "waiting", "audit", "skipped", "paused", "done", "partial", "failed", "long", "ways"];
const sideBySide = async (b: Locator, label: string) => {
  const parts = await b.locator(":scope > *").evaluateAll((els) => els.map((el) => el.getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.right)]));
  expect(parts.length, label).toBe(3);
  for (let j = 1; j < parts.length; j += 1) expect(parts[j][0], label).toBeGreaterThanOrEqual(parts[j - 1][1]);
};

test("the work bar shows its seven steps where they fit, in every state", async ({ page }) => {
  await expect(page.locator(".pt-bars .workbar")).toHaveCount(STATES.length);
  for (const state of STATES) {
    const b = bar(page, state);
    await expect(b.locator(".step")).toHaveCount(7);
    await expect(b.locator(".stepper-short"), state).toBeHidden();
    expect(await b.locator(".stepper").evaluate((el) => getComputedStyle(el).position), state).toBe("static");
    await sideBySide(b, state);
  }
  // the states are in words: a done step, the step waited in, a step that was not needed, a paused run
  await expect(bar(page, "waiting").locator('.step[aria-current="step"]')).toContainText("응답 필요");
  await expect(bar(page, "skipped").locator(".step.is-skipped")).toContainText("필요 없음");
  await expect(bar(page, "paused").locator('.step[aria-current="step"]')).toContainText("멈춤");
  await expect(bar(page, "done").locator(".step.is-done")).toHaveCount(7);
});

test("the steps stand in the same place in every state: what a step says under its name moves nothing", async ({ page }) => {
  const places = [];
  for (const state of STATES.filter((s) => s !== "ways")) {
    const b = bar(page, state);
    const box = await b.evaluate((el) => {
      const list = el.querySelector(".stepper")!.getBoundingClientRect();
      const own = el.getBoundingClientRect();
      return { left: Math.round(list.left - own.left), width: Math.round(list.width), centre: Math.round(list.left + list.width / 2 - (own.left + own.width / 2)) };
    });
    places.push({ state, ...box });
  }
  // in the middle of the bar, and the same width whether a step carries 응답 필요, 멈춤, 필요 없음, 실패 or nothing
  for (const place of places) {
    expect(place.width, place.state).toBe(places[0].width);
    expect(Math.abs(place.centre), place.state).toBeLessThanOrEqual(1);
  }
});

test("every name of a step stands on one line, whatever the step says under it", async ({ page }) => {
  for (const state of ["waiting", "audit", "paused", "skipped", "failed"]) {
    const tops = await bar(page, state).locator(".step-name").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)));
    expect(new Set(tops).size, `${state}: ${tops.join(" ")}`).toBe(1);
  }
});

test("the state of a case is said with a mark before its words, and a failed case in the error colour", async ({ page }) => {
  for (const state of STATES) await expect(bar(page, state).locator(".case-status > .case-status-mark svg").first(), state).toBeVisible();
  // running turns, the others stand still
  await expect(bar(page, "running").locator(".case-status .spinner")).toHaveCount(1);
  await expect(bar(page, "waiting").locator(".case-status .spinner")).toHaveCount(0);
  const failed = bar(page, "failed");
  await expect(failed.locator(".case-status")).toHaveText("실패");
  const colours = await failed.evaluate((el) => {
    const probe = document.createElement("span");
    probe.style.color = "var(--err)";
    el.appendChild(probe);
    const err = getComputedStyle(probe).color;
    probe.remove();
    return { err, status: getComputedStyle(el.querySelector(".case-status")!).color, mark: getComputedStyle(el.querySelector(".step.is-failed .step-mark")!).color };
  });
  expect(colours.status).toBe(colours.err);
  expect(colours.mark).toBe(colours.err);
});

test("a failed run is marked at the step it failed in: the steps before are done, the ones after are still to come", async ({ page }) => {
  const steps = bar(page, "failed").locator(".step");
  await expect(steps.nth(3)).toHaveClass(/is-failed/);
  await expect(steps.nth(3)).toContainText("법적 판단");
  await expect(steps.nth(3)).toContainText("실패");
  await expect(steps.nth(3).locator(".step-mark svg")).toBeVisible();
  for (const i of [0, 1, 2]) await expect(steps.nth(i)).toHaveClass(/is-done/);
  for (const i of [4, 5, 6]) await expect(steps.nth(i)).not.toHaveClass(/is-done|is-current|is-failed/);
  // a run that ended partway on purpose is not a failure: its steps are done up to there and none is in progress
  const partial = bar(page, "partial");
  await expect(partial.locator(".case-status")).toHaveText("일부 구간만 실행");
  await expect(partial.locator(".step.is-done")).toHaveCount(4);
  await expect(partial.locator(".step.is-current, .step.is-failed")).toHaveCount(0);
});

test("running, waiting, paused, skipped and to come are told apart by form, without their colours", async ({ page }) => {
  // what stands in the mark: a number (running, waiting, to come), a pause sign, a dash, a check, a cross
  const mark = (state: string, nth: number) => bar(page, state).locator(".step").nth(nth).locator(".step-mark");
  await expect(mark("running", 1)).toHaveText("2");
  await expect(mark("paused", 3).locator("svg")).toBeVisible();
  await expect(mark("paused", 3)).toHaveText("");
  await expect(mark("skipped", 2).locator("svg")).toBeVisible();
  await expect(mark("skipped", 2)).toHaveText("");
  // running and waiting both hold the number in a filled mark: the waiting step says 응답 필요 under its name
  await expect(bar(page, "running").locator('.step[aria-current="step"] .step-sub')).toHaveCount(0);
  await expect(bar(page, "waiting").locator('.step[aria-current="step"] .step-sub')).toHaveText("응답 필요");
  // a finished case is not waiting to connect: it has no live mark
  await expect(bar(page, "done").locator(".live-dot")).toHaveCount(0);
  await expect(bar(page, "failed").locator(".live-dot")).toHaveCount(0);
  await expect(bar(page, "running").locator(".live-dot")).toHaveCount(1);
});

test("a long file name is cut and the state is not; the steps do not move for it", async ({ page }) => {
  const long = bar(page, "long");
  const cut = await long.evaluate((el) => {
    const title = el.querySelector(".case-title") as HTMLElement;
    const status = el.querySelector(".case-status") as HTMLElement;
    return { title: title.scrollWidth > title.clientWidth, status: status.scrollWidth > status.clientWidth, name: title.title };
  });
  expect(cut.title).toBe(true);
  expect(cut.status).toBe(false);
  expect(cut.name).toContain(".mp4");
  const left = (state: string) => bar(page, state).evaluate((el) => Math.round(el.querySelector(".stepper")!.getBoundingClientRect().left - el.getBoundingClientRect().left));
  expect(await left("long")).toBe(await left("waiting"));
});

test.describe("in a narrower place", () => {
  test.use({ viewport: { width: 1100, height: 800 } });

  test("the work bar folds its steps into one line instead of running its parts together", async ({ page }) => {
    for (const state of STATES) {
      const b = bar(page, state);
      await expect(b.locator(".stepper-short"), state).toBeVisible();
      await sideBySide(b, state);
      // the list is still there for a screen reader
      await expect(b.getByRole("list", { name: "진행 단계" }).getByRole("listitem")).toHaveCount(7);
    }
    await expect(bar(page, "waiting").locator(".stepper-short")).toHaveText(/5\s*\/\s*7\s*계획 검토 · 응답 필요/);
  });
});

// The fold is set by the bar's own width. Just above it the bar is at its tightest: with every way out shown
// (멈춤, 구간 실험, 실험실에서 보기) the three parts still have to stand side by side.
for (const width of [1290, 1340, 1440]) {
  test.describe(`just above the fold (${width} px)`, () => {
    test.use({ viewport: { width, height: 800 } });

    test("with every way out shown the parts stand side by side, the steps in full", async ({ page }) => {
      const b = bar(page, "ways");
      await expect(b.getByRole("button", { name: "멈춤" })).toBeVisible();
      await expect(b.getByRole("link", { name: "구간 실험" })).toBeVisible();
      const inside = await b.evaluate((el) => el.clientWidth - parseFloat(getComputedStyle(el).paddingLeft) - parseFloat(getComputedStyle(el).paddingRight));
      test.info().annotations.push({ type: "measured", description: `bar inside = ${inside}` });
      if ((await b.locator(".stepper").evaluate((el) => getComputedStyle(el).position)) === "static") await expect(b.locator(".stepper-short")).toBeHidden();
      await sideBySide(b, `inside ${inside}`);
      const spill = await b.evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(spill).toBeLessThanOrEqual(0);
    });
  });
}

test("a primary button that cannot be pressed reads as off, and its words can still be read", async ({ page }) => {
  const off = page.locator("[aria-labelledby=pt-btn] .btn-primary:disabled").first();
  const look = await off.evaluate((el) => {
    const style = getComputedStyle(el);
    const lum = (rgb: string) => {
      const [r, g, b] = rgb.match(/[\d.]+/g)!.slice(0, 3).map((v) => {
        const c = Number(v) / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [a, b] = [lum(style.color), lum(style.backgroundColor)];
    return { opacity: style.opacity, contrast: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), fill: style.backgroundColor };
  });
  // not the filled ink of the button that can be pressed, and not a washed-out copy of it either
  expect(look.opacity).toBe("1");
  expect(look.contrast).toBeGreaterThanOrEqual(4.5);
  const on = await page.locator("[aria-labelledby=pt-btn] .btn-primary:not(:disabled)").first().evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(look.fill).not.toBe(on);
});

test("the chosen card is the one with the ink edge: a quiet card that is not chosen cannot be taken for it", async ({ page }) => {
  const cards = page.locator("[aria-labelledby=pt-choice] .choice");
  const look = (card: Locator) => card.evaluate((el) => ({ fill: getComputedStyle(el).backgroundColor, edge: getComputedStyle(el).boxShadow }));
  const chosen = await look(cards.filter({ has: page.locator("input:checked") }).first());
  const quiet = await look(page.locator("[aria-labelledby=pt-choice] .choice.choice-quiet").first());
  expect(chosen.fill).toBe("rgb(255, 255, 255)");
  expect(chosen.edge).toContain("inset");
  expect(quiet.edge).toBe("none");
  expect(quiet.fill).not.toBe(chosen.fill);
  // the keyboard's place is shown on the card, not only on its 16 px radio
  await cards.first().locator("input").focus();
  await page.keyboard.press("ArrowDown");
  const ring = await cards.filter({ has: page.locator("input:focus") }).first().evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(ring).toBe("solid");
  // a card that cannot be chosen says so
  await expect(page.locator("[aria-labelledby=pt-choice] .choice", { has: page.locator("input:disabled") })).toHaveCount(1);
});

test("the decision bar stays at the bottom of the window while the page scrolls", async ({ page }) => {
  const decide = page.locator(".decide-bar");
  const at = async () => {
    const box = (await decide.boundingBox())!;
    return Math.round(box.y + box.height);
  };
  expect(await at()).toBe(900);
  await page.mouse.wheel(0, 1200);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(600);
  expect(await at()).toBe(900);
  // on the ink frame the one action is the light block
  const go = await decide.getByRole("button", { name: "감사 요청" }).evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(go).toBe("rgb(255, 255, 255)");
  // the bar's buttons are one height
  const heights = await decide.locator(".btn").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().height)));
  expect(new Set(heights).size, heights.join(" ")).toBe(1);
});
