import { expect, test } from "@playwright/test";
import review from "../src/design/fixtures/review.json" with { type: "json" };
import result from "../src/design/fixtures/result.json" with { type: "json" };
import { sampleToIdentity, stageIn } from "./helpers";

test.use({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });

test("opening home from a report starts at the upload, and Back returns to the report section", async ({ page }) => {
  await page.route("**/api/cases/report", (route) => route.fulfill({ json: { ...result, id: "report" } }));
  await page.goto("/cases/report#r-verify");
  const section = page.getByRole("heading", { name: "출력 검증", exact: true });
  await expect(section).toBeInViewport();
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(1000);
  await page.getByRole("link", { name: "PrivFrame 홈" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "영상 분석" })).toBeInViewport();
  expect(await page.evaluate(() => scrollY)).toBe(0);
  await page.goBack();
  await expect(section).toBeInViewport();
});

test("a new case screen starts above the decisions even when the previous one was read to its end", async ({ page, request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
  await sampleToIdentity(page);
  await stageIn(page);
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(100);
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await page.getByRole("heading", { name: /판단에 필요한 사실/ }).waitFor();
  expect(await page.evaluate(() => scrollY)).toBe(0);
});

test("opening a Lab page starts at its heading and Back preserves the old reading position", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/lab/catalog");
  const catalog = page.getByRole("heading", { name: "모델 후보", exact: true });
  await catalog.waitFor();
  await page.evaluate(() => window.scrollTo(0, 2500));
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(2500);
  await page.getByRole("navigation", { name: "실험실 메뉴" }).getByRole("link", { name: "프로필" }).click();
  await expect(page).toHaveURL(/\/lab\/profiles$/);
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(0);
  await page.goBack();
  await catalog.waitFor();
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(2500);
});

test("a phone can open the full file name and specifications from the work bar", async ({ page }) => {
  const name = "방송_제출용_" + "2026_서울지점_회의장_".repeat(8) + "최종.mov";
  await page.route("**/api/cases/video", (route) => route.fulfill({ json: { ...review, id: "video", upload: { filename: name, sizeBytes: 128 } } }));
  await page.goto("/cases/video");
  const info = page.getByRole("button", { name: "영상 파일 정보" });
  await info.click({ timeout: 3000 });
  const panel = page.getByRole("group", { name: "영상 파일 정보" });
  await expect(panel).toContainText(name);
  await expect(panel).toContainText("1920×1080");
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(info).toBeFocused();
});

test("the first specification also disappears whole when the status leaves it too little room", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.route("**/api/cases/review", (route) => route.fulfill({ json: { ...review, id: "review", status: "AWAITING_AUDIT_CONFIRM" } }));
  await page.goto("/cases/review");
  await stageIn(page);
  const sizes = await page.locator(".case-specs").evaluate((el) => {
    const area = el.getBoundingClientRect();
    const duration = el.firstElementChild!.getBoundingClientRect();
    return { room: area.width, needed: duration.width, inRow: duration.top < area.bottom - 1 };
  });
  expect(sizes.room).toBeGreaterThan(0);
  expect(sizes.room).toBeLessThan(sizes.needed);
  expect(sizes.inRow).toBe(false);
});
