import { expect, test } from "@playwright/test";

for (const route of ["/", "/lab/runs", "/lab/runs/no-such-run"]) {
  test(`the first Tab bypasses the header on ${route}`, async ({ page }) => {
    await page.goto(route);
    await page.getByRole("banner").waitFor();
    if (route.endsWith("no-such-run")) await page.getByText("이 실행을 찾을 수 없습니다").waitFor();
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "본문으로 건너뛰기" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("main")).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("main").locator(":focus")).toHaveCount(1);
  });
}

test("the icon for a new case keeps its name on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/cases/no-such-case");
  await expect(page.getByRole("banner").getByRole("link", { name: "새 작업" })).toBeVisible();
});
