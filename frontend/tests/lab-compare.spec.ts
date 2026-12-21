// Design 46, stage 6, part 4: comparing in the Lab (section experiments, evaluation experiments, profiles) and the
// two long lists of the profile and catalog pages, on the M2 mock. A difference from the base says which way it
// went three times over; "differences only" is one switch wherever two things are compared; a long id breaks only
// where it is joined; a list of 27 profiles is a count until it is asked for.
import { type Locator, type Page, expect, test } from "@playwright/test";
import { labReady, labToken } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

/** the evaluation experiment the mock measures when it starts (its id carries the day it started) */
async function measured(page: Page): Promise<string> {
  const list = (await (await page.request.get("/api/lab/experiments")).json()) as { id: string; kind: string }[];
  const found = list.find((x) => x.kind === "computed");
  expect(found, "the mock's measured experiment").toBeTruthy();
  return `/lab/experiments/pipeline/${found!.id}`;
}

/** every difference shown on the page: its words and its colour */
const changes = (page: Page, scope: string) =>
  page.locator(`${scope} .delta`).evaluateAll((els) =>
    els.map((el) => ({
      text: (el as HTMLElement).innerText.replace(/\s+/g, " ").trim(),
      cls: el.className,
      color: getComputedStyle(el).color,
      mark: el.querySelectorAll("svg").length,
    })),
  );

async function expectDirections(page: Page, scope: string, least: number): Promise<void> {
  const shown = await changes(page, scope);
  expect(shown.length, `${scope}: differences shown`).toBeGreaterThanOrEqual(least);
  const ok = await labToken(page, "--ok");
  const warn = await labToken(page, "--warn");
  const err = await labToken(page, "--err");
  for (const c of shown) {
    if (/같음$/.test(c.text)) {
      expect(c.cls, c.text).not.toMatch(/is-good|is-bad/);
      continue;
    }
    // the sign, the word, the colour, and a mark that points the way the value went
    expect(c.text, `${scope}: ${c.text}`).toMatch(/^[+−]\S+ (좋아짐|나빠짐)$/);
    expect(c.mark, `${scope}: ${c.text} has a mark`).toBe(1);
    if (c.text.endsWith("좋아짐")) {
      expect(c.cls).toMatch(/is-good/);
      expect(c.color).toBe(ok);
    } else {
      expect(c.cls).toMatch(/is-bad/);
      // worse is not a failure: red stays for what failed
      expect(c.color).toBe(warn);
      expect(c.color).not.toBe(err);
    }
  }
}

test("a difference from the base says which way it went: a sign, a word and a colour", async ({ page }) => {
  // a section experiment: every row is read against the base combination, which says it is the base
  await page.goto("/lab/experiments/sx_seed_vlm_3a9f");
  await labReady(page);
  const base = page.locator(".sx-compare tbody tr.is-base").first();
  await expect(base).toContainText("기준");
  await expect(base.locator(".delta")).toHaveCount(0);
  await expectDirections(page, ".sx-compare", 4);
  // lower time is better: the combination that is faster than the base reads 좋아짐
  const cloud = page.locator(".sx-compare tbody tr", { hasText: "장면 설명 Gemini 3.8 Flash" }).first();
  await expect(cloud.locator('[data-column="full-sec"] .delta')).toContainText("좋아짐");

  // an evaluation experiment, measured
  await page.goto(await measured(page));
  await page.locator(".measure-table tbody tr").first().waitFor();
  await expectDirections(page, ".measure-table", 0);
  // and the example of the later format: an equal value says so, in no colour
  await page.goto("/lab/experiments/pipeline/exp-1105-baseline");
  await page.locator(".lab-table tbody tr").first().waitFor();
  await expectDirections(page, "main", 3);
});

/** the one switch, wherever it is */
const onlyDiff = (scope: Locator) => scope.getByRole("checkbox", { name: "차이 나는 항목만" });

test("differences only is one switch with one name wherever two things are compared", async ({ page }) => {
  // two profiles side by side: on at first, every row shown differs, and a row is not painted for what all rows are
  await page.goto("/lab/profiles");
  await labReady(page);
  const compare = page.locator("section", { has: page.locator("#diff-title") });
  await expect(onlyDiff(compare)).toBeChecked();
  const rows = compare.locator("table.diff tbody tr");
  const shown = await rows.count();
  expect(shown).toBeGreaterThan(0);
  await expect(compare.locator(".only-diff-note")).toContainText(new RegExp(`차이 ${shown} · 같음 \\d+`));
  await expect(compare.locator("table.diff tbody tr.is-diff")).toHaveCount(0);
  await onlyDiff(compare).uncheck();
  expect(await rows.count()).toBeGreaterThan(shown);
  await expect(compare.locator("table.diff tbody tr.is-diff")).toHaveCount(shown);

  // a profile against the profile it was made from: off at first, the parts that differ marked
  await page.goto("/lab/profiles/service-yolo-plate-fusion-v10");
  await labReady(page);
  const parts = page.locator(".profile-block", { has: page.locator("#parts-title") });
  await expect(onlyDiff(parts)).not.toBeChecked();
  const changed = await parts.locator(".parts-table tbody tr.is-diff").count();
  expect(changed).toBeGreaterThan(0);
  await onlyDiff(parts).check();
  await expect(parts.locator(".parts-table tbody tr:not(.stage-row)")).toHaveCount(changed);
  // a group with no difference left keeps no empty head
  for (const body of await parts.locator(".parts-table tbody").all()) expect(await body.locator("tr:not(.stage-row)").count()).toBeGreaterThan(0);

  // one run of a section experiment against the base combination's run of the same video
  await page.goto("/lab/experiments/sx_seed_vlm_3a9f");
  await labReady(page);
  await page.locator(".sx-runs tbody tr", { hasText: "Qwen3-VL-8B" }).getByRole("button", { name: /자세히$/ }).click();
  const detail = page.locator(".run-detail");
  await expect(onlyDiff(detail)).not.toBeChecked();
  const all = await detail.locator(".result-rows:not(.sx-steps):not(.sx-score-rows) tbody tr").count();
  const differ = await detail.locator(".result-rows:not(.sx-steps):not(.sx-score-rows) tbody tr.is-diff").count();
  expect(differ).toBeGreaterThan(0);
  expect(all).toBeGreaterThan(differ);
  await onlyDiff(detail).check();
  await expect(detail.locator(".result-rows:not(.sx-steps):not(.sx-score-rows) tbody tr")).toHaveCount(differ);
  // every switch is the same part
  await page.goto("/lab/profiles/service-yolo-plate-fusion-v10");
  await labReady(page);
  expect(await page.locator(".only-diff").count()).toBe(2);
});

/** the places a line of an id broke: the character before each break */
const breaks = (scope: Locator) =>
  scope.evaluateAll((els) =>
    els.flatMap((el) => {
      const out: string[] = [];
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let prev: { top: number; ch: string } | null = null;
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const text = node.textContent ?? "";
        for (let i = 0; i < text.length; i += 1) {
          const range = document.createRange();
          range.setStart(node, i);
          range.setEnd(node, i + 1);
          const rect = range.getClientRects()[0];
          if (!rect) continue;
          // a space is a place to break, as a join is
          if (!text[i].trim()) {
            if (prev) prev.ch = " ";
            continue;
          }
          if (prev && rect.top > prev.top + 2) out.push(`${prev.ch}|${text[i]} in ${el.textContent}`);
          prev = { top: rect.top, ch: text[i] };
        }
      }
      return out;
    }),
  );

test("a long id breaks only where it is joined, and its column keeps a width to break in", async ({ page }) => {
  for (const width of [1440, 1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const url of ["/lab/profiles/service-yolo-plate-fusion-v10", "/lab/catalog", await measured(page)]) {
      await page.goto(url);
      await labReady(page);
      // the lists of profiles that use a candidate are opened, so their ids are laid out too
      for (const button of await page.locator(".used-by-toggle").all()) if ((await button.getAttribute("aria-expanded")) === "false") await button.click();
      const ids = page.locator(".lab-id:visible");
      expect(await ids.count(), `${width} ${url}: ids`).toBeGreaterThan(0);
      const wrong = (await breaks(ids)).filter((b) => !/^[-_/.·, ]\|/.test(b));
      expect(wrong, `${width} ${url}: broken inside a word`).toEqual([]);
      // an id's column is never narrower than 12 characters of its type
      const narrow = await page.locator(".id-cell:visible").evaluateAll((cells) =>
        cells.filter((cell) => cell.getBoundingClientRect().width < 12 * 0.6 * parseFloat(getComputedStyle(cell).fontSize)).map((cell) => cell.textContent),
      );
      expect(narrow, `${width} ${url}: id columns too narrow`).toEqual([]);
    }
  }
});

test("the profiles that use a candidate are a count that opens", async ({ page }) => {
  await page.goto("/lab/catalog");
  await labReady(page);
  const card = page.locator(".slot-card", { has: page.getByRole("heading", { name: "장면 경계", exact: true }) });
  const row = card.locator("tbody tr").first();
  const toggle = row.getByRole("button", { name: /^프로필 \d+개$/ });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  const count = Number((await toggle.innerText()).match(/\d+/)![0]);
  expect(count).toBeGreaterThan(2);
  await expect(row.locator(".used-by-list")).toHaveCount(0);
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(row.locator(".used-by-list li")).toHaveCount(count);
  // a candidate used by one or two profiles names them: nothing to open
  const few = page.locator(".cand-table td.used-by").filter({ hasNot: page.locator(".used-by-toggle") }).filter({ has: page.locator(".lab-id") });
  expect(await few.count()).toBeGreaterThan(0);
  await toggle.click();
  // closed, the row is as tall as its candidate's own words, not as the list of names (over 200px before)
  expect((await row.boundingBox())!.height).toBeLessThan(80);
  // every cell of a candidate's row starts at the top
  const tops = await row.locator(":scope > th, :scope > td").evaluateAll((cells) => cells.map((cell) => getComputedStyle(cell).verticalAlign));
  expect(new Set(tops)).toEqual(new Set(["top"]));
});

test("the profile list finds a profile by its name, starts with the ones the service uses, and stays out of the way on a phone", async ({ page }) => {
  await page.goto("/lab/profiles");
  await labReady(page);
  // the chosen profile (the service's) is in sight in the list on the first screen
  const chosen = page.locator(".profile-row.is-selected");
  await expect(chosen).toBeInViewport();
  // only a state worth saying is marked: no "not evaluated" on every row
  await expect(page.locator(".profile-nav")).not.toContainText("평가 전");
  // a name is found by any part of it
  const find = page.getByRole("searchbox", { name: "프로필 찾기" });
  await find.fill("rag-off");
  const rows = page.locator(".profile-nav .profile-row");
  expect(await rows.count()).toBeGreaterThan(0);
  for (const name of await rows.locator(".profile-name").allInnerTexts()) expect(name.replace(/\s+/g, "")).toContain("rag-off");
  await find.fill("없는-이름");
  await expect(rows).toHaveCount(0);
  await expect(page.locator(".profile-nav")).toContainText("맞는 프로필이 없습니다");
  await find.fill("");
  // the list never stands still while the page moves under it: it is not pinned when it is taller than the window
  const nav = page.locator(".profile-nav");
  const tall = await nav.evaluate((el) => el.getBoundingClientRect().height > window.innerHeight);
  if (tall) expect(await nav.evaluate((el) => getComputedStyle(el).position)).not.toBe("sticky");
  // one filled action on the page
  await expect(page.locator(".lab-page .btn-primary:visible")).toHaveCount(1);

  // on a phone the chosen profile comes first; the list opens from a button above it
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/lab/profiles/budget-saver");
  await labReady(page);
  const open = page.getByRole("button", { name: /^프로필 목록 · \d+개$/ });
  await expect(open).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".profile-nav .profile-row:visible")).toHaveCount(0);
  expect((await page.locator(".profile-detail").boundingBox())!.y).toBeLessThan(844);
  await open.click();
  await expect(open).toHaveAttribute("aria-expanded", "true");
  expect(await page.locator(".profile-nav .profile-row").count()).toBeGreaterThan(10);
  await page.getByRole("searchbox", { name: "프로필 찾기" }).fill("research");
  await page.locator(".profile-nav .profile-row", { hasText: "research-max" }).click();
  await expect(page).toHaveURL(/\/lab\/profiles\/research-max$/);
  await expect(page.getByRole("heading", { name: "research-max" })).toBeInViewport();
});
