// What every Lab screen shares (design 46, stage 6): one way to show a status, one way to write an amount of time or
// of money, marks that stand off their ground, forms that say what colour would, tables to one measure.
import { expect, test } from "@playwright/test";
import { duration, money } from "../src/lib/format";
import { LAB_MONEY, LAB_TIME, contrast, finishedDemoRun, graphMarks, labReady, labStatuses, labTables, labToken, sideStripes, strayFigures, type ShownStatus } from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

test("a status is one mark and one word, and the same status is the same mark on every screen", async ({ page, request }) => {
  test.slow(); // five screens, one after another
  const seen: ShownStatus[] = [];
  const gather = async () => seen.push(...(await labStatuses(page)));

  await page.goto("/lab/runs");
  await labReady(page);
  // every run of the list says its status with the part, not with bare words
  const rows = page.locator(".runs-table tbody tr.run-row");
  expect(await rows.count()).toBeGreaterThan(3);
  expect(await rows.evaluateAll((trs) => trs.filter((tr) => tr.querySelectorAll(".lab-status").length !== 1).length)).toBe(0);
  await gather();

  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".stage").first().waitFor();
  await page.getByRole("button", { name: "범례" }).click();
  await page.locator(".legend").waitFor();
  for (const part of [".run-status", ".stage-status", ".nb-status"]) {
    expect(await page.locator(part).count(), part).toBeGreaterThan(0);
    expect(await page.locator(`${part}:not(.lab-status)`).count(), `${part} is the one status part`).toBe(0);
  }
  await gather();

  for (const url of ["/lab/experiments", "/lab/experiments/sx_seed_ask_e452", "/lab/experiments/sx_seed_det_b71c"]) {
    await page.goto(url);
    await labReady(page);
    expect(await page.locator(".sx-status:not(.lab-status), .sx-run-status:not(.lab-status)").count(), url).toBe(0);
    await gather();
  }

  expect(seen.filter((s) => s.mark === "").map((s) => `${s.at} ${s.kind}: "${s.words.slice(0, 30)}"`), "a status without its mark").toEqual([]);
  expect(seen.filter((s) => s.at.startsWith("part") && s.words === "").map((s) => `${s.at} ${s.kind}`), "a status without its word").toEqual([]);

  const kinds = new Map<string, ShownStatus[]>();
  for (const s of seen) kinds.set(s.kind, [...(kinds.get(s.kind) ?? []), s]);
  for (const kind of ["idle", "running", "waiting", "done", "reused", "resumed", "error"]) expect([...kinds.keys()], `${kind} is shown somewhere on these screens`).toContain(kind);
  const split: string[] = [];
  for (const [kind, shown] of kinds) {
    const marks = [...new Set(shown.map((s) => s.mark))];
    const colours = [...new Set(shown.map((s) => s.colour))];
    if (marks.length > 1) split.push(`${kind} is drawn ${marks.length} ways: ${marks.map((m) => `${m} (${shown.find((s) => s.mark === m)!.at})`).join(" | ")}`);
    if (colours.length > 1) split.push(`${kind} is coloured ${colours.length} ways: ${colours.map((c) => `${c} (${shown.find((s) => s.colour === c)!.at})`).join(" | ")}`);
  }
  expect(split).toEqual([]);

  // the hue of a mark is its state: done is green, a person's turn amber, a failure red, running ink, the rest quiet
  const token = (name: string) => labToken(page, name);
  const colourOf = (kind: string) => kinds.get(kind)![0].colour;
  expect(colourOf("done")).toBe(await token("--ok"));
  expect(colourOf("waiting")).toBe(await token("--warn"));
  expect(colourOf("error")).toBe(await token("--err"));
  expect(colourOf("running")).toBe(await token("--ink"));
  for (const kind of ["reused", "resumed"]) expect(colourOf(kind), kind).toBe(await token("--muted"));
});

test("a status the screens seldom reach has its look too: paused, taken from the store, queued, skipped", async ({ page }) => {
  await page.goto("/lab/runs");
  await labReady(page);
  const looks = await page.evaluate(() => {
    const host = document.querySelector(".lab main")!;
    const out: Record<string, { mark: string; word: string; weight: string }> = {};
    for (const kind of ["paused", "reused", "queued", "skipped", "waiting", "error", "done"]) {
      const part = document.createElement("span");
      part.className = `lab-status st-${kind}`;
      part.innerHTML = `<span class="ti ti-st"></span>낱말`;
      host.append(part);
      out[kind] = { mark: getComputedStyle(part.firstElementChild!).color, word: getComputedStyle(part).color, weight: getComputedStyle(part).fontWeight };
      part.remove();
    }
    return out;
  });
  const token = (name: string) => labToken(page, name);
  // paused is a person's turn like waiting: someone has to act before the run goes on
  expect(looks.paused).toEqual(looks.waiting);
  expect(looks.paused.mark).toBe(await token("--warn"));
  expect(looks.reused.mark).toBe(await token("--muted"));
  expect(looks.queued.word).toBe(await token("--muted"));
  expect(looks.skipped.word).toBe(await token("--muted"));
  // a finished thing is read, not announced: its mark is green and its word stays ink
  expect(looks.done.word).toBe(await token("--ink"));
  expect(looks.error.word).toBe(await token("--err"));
});

test("an amount of time and an amount of money are each written by one rule", () => {
  const times: [number, string][] = [
    [0, "0초"],
    [2, "0.002초"],
    [60, "0.06초"],
    [380, "0.38초"],
    [999.6, "1.00초"],
    [3420, "3.42초"],
    [9996, "10.0초"],
    [12_300, "12.3초"],
    [46_000, "46.0초"],
    [59_960, "1분 0초"],
    [107_000, "1분 47초"],
    [1_192_000, "19분 52초"],
    [3_700_000, "1시간 1분"],
  ];
  expect(times.map(([ms]) => duration(ms))).toEqual(times.map(([, text]) => text));
  for (const [, text] of times) expect(text).toMatch(LAB_TIME);
  const sums: [number, string][] = [
    [0, "$0"],
    [0.0012, "$0.0012"],
    [0.0085, "$0.0085"],
    [0.167, "$0.167"],
    [0.3, "$0.300"],
    [1, "$1.00"],
    [3.456, "$3.46"],
  ];
  expect(sums.map(([n]) => money(n))).toEqual(sums.map(([, text]) => text));
  for (const [, text] of sums) expect(text).toMatch(LAB_MONEY);
});

test("the same amount reads the same in the run list, a run's summary, its document and an experiment", async ({ page, request }) => {
  test.slow(); // six screens
  await page.goto("/lab/runs");
  await labReady(page);
  const column = async (name: string) => {
    const index = await page.locator(".runs-table").first().locator("thead th").evaluateAll((ths, wanted) => ths.findIndex((th) => (th.textContent ?? "").trim() === wanted), name);
    return page.locator(".runs-table").first().locator(`tbody tr.run-row > :nth-child(${index + 1})`).allInnerTexts();
  };
  for (const text of await column("경과")) expect(text.trim(), "경과").toMatch(LAB_TIME);
  for (const text of await column("비용")) expect(text.trim(), "비용").toMatch(LAB_MONEY);
  expect(await strayFigures(page), "run list").toEqual([]);

  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".stage").first().waitFor();
  expect(await strayFigures(page), "one run").toEqual([]);
  // a section's time is the same words in the summary and at the head of its part of the document
  const summary = await page.locator(".sec-row").evaluateAll((rows) => rows.map((row) => [(row as HTMLElement).dataset.section, (row.querySelector(".sec-time")?.textContent ?? "").replace(/^(완료|재사용)\s*/, "").trim()]));
  for (const [section, time] of summary) {
    if (!time) continue;
    expect(time, `${section} in the summary`).toMatch(LAB_TIME);
    await expect(page.locator(`.stage[data-section="${section}"] .stage-figure`).first(), `${section} in the document`).toContainText(time as string);
  }
  // the whole run: its total is an amount of time, not a point on its clock
  await expect(page.getByTestId("run-now")).toContainText(/\d+분 \d+초|\d+\.\d+초/);

  for (const url of ["/lab/experiments", "/lab/experiments/sx_seed_det_b71c", "/lab/profiles", "/lab/datasets"]) {
    await page.goto(url);
    await labReady(page);
    expect(await strayFigures(page), url).toEqual([]);
  }
});

test("the lines and marks of the graph stand 3:1 off their ground, run or not", async ({ page }) => {
  await request_speed(page, 1);
  await page.goto("/lab/runs");
  await page.getByRole("button", { name: "데모 실행 시작" }).click();
  await page.getByRole("link", { name: "전체 기록", exact:true }).click();
  await page.locator(".react-flow__node .st-running").first().waitFor();
  const low = (await graphMarks(page)).map((m) => ({ ...m, ratio: contrast(m.mark, m.ground) })).filter((m) => m.ratio < 3);
  expect(low.map((m) => `${m.name}: ${m.mark} on ${m.ground} = ${m.ratio.toFixed(2)}`)).toEqual([]);
  expect((await graphMarks(page)).map((m) => m.name)).toEqual(expect.arrayContaining(["an edge not yet taken", "a step mark, idle", "the edge of a card not yet run"]));
  // the arrow head of an edge has the colour of its line
  const heads = await page.evaluate(() =>
    [...document.querySelectorAll<SVGPathElement>(".react-flow__edge-path.fe")].slice(0, 12).map((path) => {
      const id = /url\(["']?#?([^"')]+)/.exec(path.getAttribute("marker-end") ?? getComputedStyle(path).markerEnd)?.[1];
      const head = id ? document.getElementById(decodeURIComponent(id))?.querySelector("polyline, path") : null;
      const probe = document.createElement("span");
      probe.style.color = head ? getComputedStyle(head).stroke : "";
      document.body.append(probe);
      const colour = getComputedStyle(probe).color;
      probe.remove();
      return { line: getComputedStyle(path).stroke, head: head ? colour : null };
    }),
  );
  expect(heads.filter((h) => h.head !== null).length).toBeGreaterThan(0);
  expect(heads.filter((h) => h.head !== null && h.head !== h.line)).toEqual([]);
});

async function request_speed(page: import("@playwright/test").Page, speed: number) {
  await page.request.post("/api/lab/settings", { data: { speed } });
}

test("a bar of the task flow says what it is and what became of it by form and words, not by colour", async ({ page, request }) => {
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".tl-bar").first().waitFor();
  // the key above the lanes names every form
  const key = page.locator(".tl-key");
  for (const word of ["모델 호출", "도구 호출", "단계", "검증", "사람 응답", "저장된 결과 재사용", "실패"]) await expect(key).toContainText(word);
  const bars = await page.locator(".tl-bar").evaluateAll((els) =>
    els.map((el) => {
      const cs = getComputedStyle(el);
      return { classes: String(el.className), said: el.getAttribute("aria-label") ?? "", image: cs.backgroundImage, border: cs.borderTopStyle, fill: cs.backgroundColor };
    }),
  );
  const words: Record<string, string> = { "bar-human": "사람 응답", "bar-model": "모델 호출", "bar-tool": "도구 호출", "bar-validator": "검증", "bar-step": "단계" };
  const unsaid = bars.filter((bar) => {
    const kind = Object.keys(words).find((name) => bar.classes.split(" ").includes(name));
    if (!kind || !bar.said.includes(words[kind])) return true;
    if (bar.classes.includes("is-reused") && !bar.said.includes("저장된 결과 재사용")) return true;
    return bar.classes.includes("is-error") && !bar.said.includes("실패");
  });
  expect(unsaid.map((bar) => `${bar.classes}: ${bar.said}`)).toEqual([]);
  // forms: a person's wait and a check are drawn with a pattern, a failure too, what came from the store is an outline
  const of = (name: string) => bars.filter((bar) => bar.classes.split(" ").includes(name));
  expect(of("bar-human").length).toBeGreaterThan(0);
  expect(of("bar-human").every((bar) => bar.image.includes("gradient"))).toBe(true);
  expect(of("is-error").length).toBeGreaterThan(0);
  expect(of("is-error").every((bar) => bar.image.includes("gradient"))).toBe(true);
  for (const bar of of("is-reused")) expect(bar.border).toBe("dashed");
  // a model's call and a tool's call are two steps of ink apart, so they differ without a hue
  const plain = (name: string) => of(name).find((bar) => !bar.classes.includes("is-error") && !bar.classes.includes("is-reused"))!.fill;
  expect(contrast(plain("bar-model"), plain("bar-tool"))).toBeGreaterThan(1.8);
  // the key's samples are drawn with the bars' own forms
  expect(await key.locator(".tl-bar-sample").count()).toBeGreaterThanOrEqual(7);
});

test("nothing in the Lab is marked by a stripe down one side", async ({ page, request }) => {
  test.slow(); // seven screens
  const found: string[] = [];
  const look = async (name: string) => found.push(...(await sideStripes(page)).map((s) => `${name}: ${s}`));
  await page.goto("/lab/runs");
  await labReady(page);
  // the mock starts with one run that waits for a person; tests run before this one may have added more
  await expect(page.locator("tr.run-row.is-waiting").first()).toBeVisible();
  await look("runs");
  await page.goto("/lab/profiles");
  await labReady(page);
  await expect(page.locator(".profile-row.is-selected")).toHaveCount(1);
  await look("profiles");
  await page.goto("/lab/experiments/new");
  await labReady(page);
  await look("builder");
  await page.goto("/lab/experiments/sx_seed_ask_e452");
  await labReady(page);
  await look("experiment that waits");
  await page.goto("/lab/experiments/sx_seed_det_b71c");
  await labReady(page);
  await look("experiment");
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".stage").first().waitFor();
  await look("one run");
  expect(found).toEqual([]);
  // what the stripes said is still said: the waiting run by its mark, its words and its ground
  await page.goto("/lab/runs");
  await labReady(page);
  // the mock's own waiting run; runs other tests added may wait too, for other reasons
  const waiting = page.locator("tr.run-row.is-waiting").filter({ hasText: "대상 확인 필요" }).first();
  await expect(waiting.locator(".lab-status.st-waiting")).toHaveText("대상 확인 필요");
  expect(await waiting.locator("th").first().evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe(await page.locator("tr.run-row:not(.is-waiting) th").first().evaluate((el) => getComputedStyle(el).backgroundColor));
});

test("tables are one measure: the same head, dense rows, amounts set right in tabular figures", async ({ page, request }) => {
  test.slow(); // every screen that has a table
  const tables: (Awaited<ReturnType<typeof labTables>>[number] & { page: string })[] = [];
  const gather = async (name: string) => tables.push(...(await labTables(page)).map((t) => ({ ...t, page: name })));
  for (const [name, url] of [
    ["runs", "/lab/runs"],
    ["experiments", "/lab/experiments"],
    ["experiment", "/lab/experiments/sx_seed_det_b71c"],
    ["profiles", "/lab/profiles"],
    ["catalog", "/lab/catalog"],
    ["datasets", "/lab/datasets"],
    ["pipeline", "/lab/experiments/pipeline"],
  ] as const) {
    await page.goto(url);
    await labReady(page);
    await gather(name);
  }
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".stage").first().waitFor();
  await gather("one run: document");
  for (const tab of ["상태", "체크포인트"]) {
    await page.getByRole("tab", { name: new RegExp(tab) }).click();
    await page.locator(".rec-table").first().waitFor();
    await gather(`one run: ${tab}`);
  }
  expect(tables.length).toBeGreaterThan(12);
  const families = new Set(tables.map((t) => t.name.split(" ").find((c) => ["lab-table", "doc-table", "rec-table", "sx-plan-table"].includes(c)) ?? t.name));
  expect([...families]).toEqual(expect.arrayContaining(["lab-table", "doc-table", "rec-table"]));
  expect([...new Set(tables.map((t) => t.head))], "one head for every table").toHaveLength(1);
  expect([...new Set(tables.map((t) => t.row))], "one row height for every table").toHaveLength(1);
  expect(Number.parseFloat(tables[0].row), "dense: 6px above and below a line").toBeLessThanOrEqual(6);
  expect(tables.filter((t) => t.loose.length).map((t) => `${t.page} · ${t.name}: ${t.loose.join(", ")}`), "a column of amounts that is not set right").toEqual([]);
  // sorting is offered where there are many rows to look through, and nowhere else
  expect(tables.filter((t) => t.sorted > 0).map((t) => t.page)).toEqual(["runs"]);
});

test("a row that opens is one part in every table: its name is the button, what opens is the next row", async ({ page, request }) => {
  const opened = async (name: string) => {
    const toggles = page.locator(".lab table [aria-expanded]");
    expect(await toggles.count(), `${name}: rows that open`).toBeGreaterThan(0);
    expect(await page.locator(".lab table [aria-expanded]:not(.row-toggle)").count(), `${name}: every one is the part`).toBe(0);
    const toggle = toggles.first();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect((await toggle.boundingBox())!.height, `${name}: tall enough to press`).toBeGreaterThanOrEqual(24);
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    const detail = toggle.locator("xpath=ancestor::tr[1]/following-sibling::tr[1]");
    await expect(detail).toHaveClass(/row-detail/);
    const grounds = await detail.locator("> td").first().evaluate((td) => [getComputedStyle(td).backgroundColor, getComputedStyle(td.closest("table")!.querySelector("tbody > tr:not(.row-detail) > td")!).backgroundColor]);
    expect(grounds[0], `${name}: what opened stands on its own ground`).not.toBe(grounds[1]);
    return grounds[0];
  };
  await page.goto("/lab/experiments/sx_seed_det_b71c");
  await labReady(page);
  const experiment = await opened("an experiment's runs");
  await page.goto(`/lab/runs/${await finishedDemoRun(request)}?view=records`);
  await page.locator(".stage").first().waitFor();
  await page.getByRole("tab", { name: /^상태/ }).click();
  await page.locator(".rec-table").first().waitFor();
  expect(await opened("a run's state")).toBe(experiment);
});

test("the run list sorts by a column, and says which way", async ({ page }) => {
  await page.goto("/lab/runs");
  await labReady(page);
  const table = page.locator(".runs-table").first();
  const costs = async () => (await table.locator("tbody tr.run-row > td:nth-child(6)").allInnerTexts()).map((text) => Number(text.replace("$", "")));
  // as it opens: newest first, and the head of that column says so
  await expect(table.locator("th[aria-sort]")).toHaveCount(1);
  await expect(table.locator('th[aria-sort="descending"]')).toContainText("시작");
  await table.getByRole("button", { name: "비용" }).click();
  await expect(table.locator('th[aria-sort="descending"]')).toContainText("비용");
  await expect(table.locator("th[aria-sort]")).toHaveCount(1);
  const down = await costs();
  expect(down.length).toBeGreaterThan(3);
  expect(down).toEqual([...down].sort((a, b) => b - a));
  await table.getByRole("button", { name: "비용" }).click();
  await expect(table.locator('th[aria-sort="ascending"]')).toContainText("비용");
  const up = await costs();
  expect(up).toEqual([...up].sort((a, b) => a - b));
  // a waiting run stays findable whatever the order: its row keeps its mark and its ground
  await expect(table.locator("tr.run-row.is-waiting .lab-status.st-waiting").first()).toBeVisible();
});

test("a wide table keeps its first column in sight while it is scrolled sideways", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/lab/experiments/sx_seed_det_b71c");
  await labReady(page);
  const wrap = page.locator("#sx-compare-title ~ .table-wrap").first();
  const scrolls = await wrap.evaluate((el) => el.scrollWidth - el.clientWidth);
  const first = wrap.locator("tbody tr").first().locator("th, td").first();
  expect(await first.evaluate((el) => getComputedStyle(el).position)).toBe("sticky");
  if (scrolls > 0) {
    const before = (await first.boundingBox())!.x;
    await wrap.evaluate((el) => el.scrollTo({ left: el.scrollWidth }));
    expect(Math.abs((await first.boundingBox())!.x - before)).toBeLessThanOrEqual(1);
  }
  // the cell that stays covers what scrolls under it
  expect(await first.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toMatch(/rgba\(.*, 0(\.\d+)?\)$/);
});
