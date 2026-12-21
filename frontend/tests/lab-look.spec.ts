// The Lab as the dark pair of the service's look (design 46, stage 6): the same ink, the same corners, the same rules
// for colour. A hue is a state or a legal ground and nothing else; what a thing is, it says by form and words.
import { expect, test } from "@playwright/test";
import { LAB_HUES, LAB_PAGES, contrast, finishedDemoRun, labReady, labToken, softShapes, strayHues } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

test("the Lab stands on the service's ink: one header, one typeface, the same corners", async ({ page }) => {
  await page.goto("/");
  const service = await page.locator(".app-header").evaluate((el) => {
    const cs = getComputedStyle(el);
    return { bg: cs.backgroundColor, height: el.getBoundingClientRect().height, font: cs.fontFamily, brand: getComputedStyle(el.querySelector(".brand")!).fontSize };
  });
  await page.goto("/lab/runs");
  await labReady(page);
  const lab = await page.locator(".app-header").evaluate((el) => {
    const cs = getComputedStyle(el);
    const root = getComputedStyle(document.querySelector(".theme-lab")!);
    return {
      bg: cs.backgroundColor,
      height: el.getBoundingClientRect().height,
      font: cs.fontFamily,
      brand: getComputedStyle(el.querySelector(".brand")!).fontSize,
      page: getComputedStyle(document.querySelector(".lab")!).backgroundColor,
      radii: ["--r-sm", "--r-md", "--r-lg"].map((name) => root.getPropertyValue(name).trim()),
      shadow: root.getPropertyValue("--shadow-1").trim(),
    };
  });
  expect(lab.bg, "the header is the service's frame").toBe(service.bg);
  expect(lab.height).toBe(service.height);
  expect(lab.font).toBe(service.font);
  expect(lab.brand).toBe(service.brand);
  expect(lab.page, "the work surface is the same ink as the frame: hairlines divide it, not shades").toBe(service.bg);
  expect(lab.radii).toEqual(["2px", "3px", "4px"]);
  expect(lab.shadow).toBe("none");
});

test("the Lab's colours keep their contrast: text 4.5:1, the edge of a control and a mark 3:1", async ({ page }) => {
  await page.goto("/lab/runs");
  await labReady(page);
  const token = (name: string) => labToken(page, name);
  const grounds = { bg: await token("--bg"), surface: await token("--surface"), "surface-2": await token("--surface-2"), "surface-3": await token("--surface-3") };
  const low: string[] = [];
  for (const [ground, colour] of Object.entries(grounds)) {
    for (const text of ["--ink", "--ink-2", "--muted", "--ok", "--warn", "--err", "--ground"]) {
      const ratio = contrast(await token(text), colour);
      if (ratio < 4.5) low.push(`${text} on ${ground}: ${ratio.toFixed(2)}`);
    }
  }
  // a control's edge stands on the page or on a raised surface, never on the pressed one
  for (const ground of ["bg", "surface", "surface-2"] as const) {
    const ratio = contrast(await token("--line-2"), grounds[ground]);
    if (ratio < 3) low.push(`--line-2 on ${ground}: ${ratio.toFixed(2)}`);
  }
  // the filled main action: its words on its fill
  const action = contrast(await token("--accent-ink"), await token("--accent"));
  if (action < 4.5) low.push(`--accent-ink on --accent: ${action.toFixed(2)}`);
  expect(low).toEqual([]);
});

test("the main action and the selected thing are ink: the accent is not a hue", async ({ page }) => {
  await page.goto("/lab/runs");
  await labReady(page);
  for (const name of ["--accent", "--accent-hover", "--focus"]) {
    const [r, g, b] = ((await labToken(page, name)).match(/[\d.]+/g) ?? []).map(Number);
    expect(Math.max(r, g, b) - Math.min(r, g, b), `${name} is a grey`).toBeLessThanOrEqual(26);
  }
});

for (const [name, url] of LAB_PAGES) {
  test(`${name}: a hue is a state or a legal ground, corners stay at 4px, nothing at rest casts a shadow`, async ({ page }) => {
    await page.goto(url);
    await labReady(page);
    expect(await strayHues(page, LAB_HUES), "painted in a hue that is neither a state nor a legal ground").toEqual([]);
    expect(await softShapes(page)).toEqual([]);
  });
}

test("one run: the graph, the task flow, the document and the records keep to the same colours and corners", async ({ page, request }) => {
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator('.react-flow__node[data-id="report"] .st-done').waitFor();
  await labReady(page);
  expect(await strayHues(page, LAB_HUES)).toEqual([]);
  expect(await softShapes(page)).toEqual([]);
  // the three record lists
  for (const tab of ["상태", "체크포인트"]) {
    await page.getByRole("tab", { name: new RegExp(`^${tab}`) }).click();
    expect(await strayHues(page, LAB_HUES), tab).toEqual([]);
  }
});

test("a run in progress: running, waiting and not yet run keep to the same colours", async ({ page, request }) => {
  await request.post("/api/lab/settings", { data: { speed: 1 } });
  await page.goto("/lab/runs");
  await page.getByRole("button", { name: "데모 실행 시작" }).click();
  await page.getByRole("link", { name: "전체 기록", exact:true }).click();
  await page.waitForURL(/\/lab\/runs\/demo_/);
  await page.locator(".react-flow__node .st-running").first().waitFor({ timeout: 30_000 });
  expect(await strayHues(page, LAB_HUES)).toEqual([]);
  expect(await softShapes(page)).toEqual([]);
});

for (const width of [320, 390]) {
  test(`run list fits a ${width}px screen after the profile choices load`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/lab/runs");
    const profile = page.getByRole("combobox", { name: "프로필" });
    await expect.poll(() => profile.locator("option").count()).toBeGreaterThan(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    const bounds = await profile.boundingBox();
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  });
}
