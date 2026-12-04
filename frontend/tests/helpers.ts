// Locators of the section-experiment screens shared by the mock and the real-backend specs.
import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import { parse } from "yaml";

export const serviceDefault: string = parse(
  readFileSync(new URL("../../configs/pipeline/service.yaml", import.meta.url), "utf8"),
).default;

export const plan = (page: Page) => page.locator(".sx-plan");
export const runCount = (page: Page) => page.getByTestId("sx-run-count");
export const part = (page: Page, name: RegExp) => page.locator(".pick", { has: page.getByRole("button", { name }) });
export const idle = (page: Page) => page.locator(".sx-facts .sx-status.is-idle");
export const runRows = (page: Page) => page.locator(".sx-runs tbody tr[data-run]");
export const compared = (page: Page) => page.locator("#sx-compare-title ~ .table-wrap").first().locator("tbody tr");

/**
 * Click a node of the topology. Picking a node scrolls the page down to the node's block, so the graph (at the top
 * of the page) is brought back first.
 */
export async function clickNode(page: Page, id: string, position?: { x: number; y: number }): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator(`.react-flow__node[data-id="${id}"]`).click(position ? { position } : undefined);
}
