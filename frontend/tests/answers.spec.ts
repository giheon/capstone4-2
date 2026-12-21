// The two screens where the user answers, on the mock backend (design 46, stage 4): the identity check (대상 확인)
// and the questions (질문). Where things are on the first screen, what the decision bar says and does, the copy
// (no internal name is read), and the states the example never reaches on its own (asked of several people, six
// questions, a second round, the people check, a long question, an error, sending).
import { type Locator, type Page, expect, test } from "@playwright/test";
import {
  answerAction,
  answerColumn,
  answerCount,
  answerNotes,
  answerStatus,
  decideBar,
  identityChoices,
  identityShots,
  longQuestion,
  openCaseAs,
  peopleCheck,
  perPersonQuestions,
  question,
  questionChoices,
  questionReason,
  sampleToIdentity,
  sampleToQuestions,
  secondRound,
  sixQuestions,
  stageIn,
  statusRow,
} from "./helpers";

const DESKTOP = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];
/** the header and the work bar: a step's work starts under them */
const FRAME = 96;
/** names and terms of the pipeline that a person answering must not have to read */
const INTERNAL = /person-\d|text-\d|plate-\d|[a-z]{3,}\.[a-z_]{3,}|트랙|신뢰도|라운드|게이트|\bT\d\b|OCR/;

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

const measured = (name: string, value: number | string) => {
  test.info().annotations.push({ type: "measured", description: `${name} = ${value}` });
  console.log(`MEASURED|${test.info().title}|${name}|${value}`);
};

interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
  width: number;
  height: number;
}

async function box(locator: Locator): Promise<Box> {
  const b = await locator.first().boundingBox();
  if (!b) throw new Error("not on the page");
  return { left: Math.round(b.x), right: Math.round(b.x + b.width), top: Math.round(b.y), bottom: Math.round(b.y + b.height), width: Math.round(b.width), height: Math.round(b.height) };
}

const boxes = async (locator: Locator): Promise<Box[]> => Promise.all((await locator.all()).map((one) => box(one)));
const sidewaysOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

/** the decision bar as a bar: at the bottom of the window, edge to edge, and nothing shows through it */
async function barStands(page: Page, size: { width: number; height: number }): Promise<Box> {
  const bar = await box(decideBar(page));
  expect(bar.bottom, "the decision bar ends at the bottom of the window").toBe(size.height);
  expect([bar.left, bar.width], "the decision bar runs from edge to edge").toEqual([0, Math.min(size.width, 1920)]);
  const ground = await decideBar(page).evaluate((el) => {
    const style = getComputedStyle(el);
    return { colour: style.backgroundColor, image: style.backgroundImage };
  });
  expect(ground.image, "the bar has a ground of one colour: nothing of the page shows through it").toBe("none");
  expect(ground.colour).toMatch(/^rgb\(/);
  return bar;
}

/** a filled action on the ink bar is white with ink words; an outlined one has no fill. The fill changes with a short
    transition, so it is read with `expect.poll` until it stands. */
const fillOf = (locator: Locator) => locator.evaluate((el) => getComputedStyle(el).backgroundColor);
const FILLED = "rgb(255, 255, 255)";

/** the text of a part as a person reads it (no hidden words) */
const read = (locator: Locator) => locator.evaluate((el) => (el as HTMLElement).innerText);

/* ---------- 대상 확인 ---------- */

for (const size of DESKTOP) {
  test.describe(`identity at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("the question, both stills, every choice and the action are on the first screen", async ({ page }) => {
      await sampleToIdentity(page);
      await stageIn(page);
      const bar = await barStands(page, size);
      const title = await box(page.getByRole("heading", { name: /같은 사람인가요/ }));
      expect(title.top).toBeGreaterThanOrEqual(FRAME);

      // the two appearances are compared side by side, at one size
      const shots = await boxes(identityShots(page));
      expect(shots).toHaveLength(2);
      expect(Math.abs(shots[0].top - shots[1].top)).toBeLessThanOrEqual(1);
      expect(Math.abs(shots[0].width - shots[1].width)).toBeLessThanOrEqual(1);
      expect(shots[0].right).toBeLessThan(shots[1].left);
      measured("a still (width × height)", `${shots[0].width}×${shots[0].height}`);

      // the choices stand in one row under them, and all of them are above the bar
      const choices = await boxes(identityChoices(page));
      expect(choices).toHaveLength(3);
      expect(new Set(choices.map((c) => c.top)).size, "the three choices share one row").toBe(1);
      expect(choices[0].top).toBeGreaterThanOrEqual(Math.max(shots[0].bottom, shots[1].bottom));
      for (const choice of choices) expect(choice.bottom, "a choice is above the decision bar").toBeLessThanOrEqual(bar.top);
      measured("choices end at / decision bar starts at", `${Math.max(...choices.map((c) => c.bottom))} / ${bar.top}`);

      // the one action is in the bar, and it is off until something is chosen
      const action = answerAction(page);
      await expect(action).toHaveCount(1);
      await expect(action).toHaveText("확인하고 계속");
      await expect(action).toBeDisabled();
      expect(await page.evaluate(() => window.scrollY)).toBe(0);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });
  });
}

test.describe("identity", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("each choice says what choosing it does, the bar says what is chosen, and no internal name is read", async ({ page }) => {
    await sampleToIdentity(page);
    await stageIn(page);
    // what the answer leads to stands in the choice itself
    for (const choice of await identityChoices(page).all()) await expect(choice.locator(".choice-detail")).not.toBeEmpty();
    await expect(identityChoices(page).locator(".choice-title")).toHaveText(["같은 사람", "다른 사람", "모르겠음"]);
    expect(await read(answerColumn(page))).not.toMatch(INTERNAL);
    expect(await read(decideBar(page))).not.toMatch(INTERNAL);
    // the stills say which appearance each is and when
    await expect(identityShots(page).nth(0)).toContainText("00:12");
    await expect(identityShots(page).nth(1)).toContainText("00:54");

    await expect(decideBar(page)).toContainText("선택 없음");
    await page.getByLabel("같은 사람", { exact: true }).check();
    await expect(decideBar(page)).toContainText("선택: 같은 사람");
    await expect(answerAction(page)).toBeEnabled();
    await expect.poll(() => fillOf(answerAction(page)), { message: "with a choice made the action is the filled one" }).toBe(FILLED);
    // what is not a personal target is not greyed out without a word: every row of the list reads at full strength
    const faded = await answerNotes(page).locator("li").evaluateAll((rows) => rows.filter((row) => Number(getComputedStyle(row).opacity) < 1).length);
    expect(faded).toBe(0);
  });

  test("with nothing to confirm the screen says so", async ({ page }) => {
    await sampleToIdentity(page);
    await openCaseAs(page, (detail) => {
      detail.identity = null;
    });
    await expect(page.getByText("확인할 장면이 없습니다")).toBeVisible();
    await expect(page.locator('input[type="radio"]')).toHaveCount(0);
  });

  test("an error from the server is said in the bar, and the choice stays", async ({ page }) => {
    await sampleToIdentity(page);
    await stageIn(page);
    await page.route("**/api/cases/*/identity", (route) => route.fulfill({ status: 500, json: { detail: "답을 저장하지 못했습니다. 잠시 뒤 다시 시도하세요." } }));
    await page.getByLabel("다른 사람", { exact: true }).check();
    await answerAction(page).click();
    const alert = decideBar(page).getByRole("alert");
    await expect(alert).toContainText("답을 저장하지 못했습니다");
    await expect(alert).toBeInViewport({ ratio: 1 });
    await expect(page.getByLabel("다른 사람", { exact: true })).toBeChecked();
    await expect(answerAction(page)).toBeEnabled();
  });

  test("while the answer is sent the action is off", async ({ page }) => {
    await sampleToIdentity(page);
    await stageIn(page);
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/cases/*/identity", async (route) => {
      await held;
      await route.continue();
    });
    await page.getByLabel("같은 사람", { exact: true }).check();
    await answerAction(page).click();
    await expect(answerAction(page)).toBeDisabled();
    await expect(answerAction(page)).toHaveAttribute("aria-busy", "true");
    release();
    await expect(page.getByRole("heading", { name: /판단에 필요한 사실/ })).toBeVisible({ timeout: 60_000 });
  });
});

/* ---------- 질문 ---------- */

for (const size of DESKTOP) {
  test.describe(`questions at ${size.width}×${size.height}`, () => {
    test.use({ viewport: size });

    test("the first question whole, the answers so far and the action are on the first screen", async ({ page }) => {
      await sampleToQuestions(page);
      await stageIn(page);
      const bar = await barStands(page, size);
      const title = await box(page.getByRole("heading", { name: /판단에 필요한 사실/ }));
      expect(title.top).toBeGreaterThanOrEqual(FRAME);

      // every choice of the first question, the quiet ones included, is above the bar
      const choices = await boxes(questionChoices(page, "Q1"));
      expect(choices.length).toBe(5);
      for (const choice of choices) expect(choice.bottom, "a choice of the first question is above the decision bar").toBeLessThanOrEqual(bar.top);
      measured("Q1's choices end at / decision bar starts at", `${Math.max(...choices.map((c) => c.bottom))} / ${bar.top}`);
      // why it is asked is open (not behind a press); on a window 900 px tall or more it is on the first screen too
      const reason = await box(questionReason(page, "Q1"));
      measured("Q1's reason (top–bottom)", `${reason.top}–${reason.bottom}`);
      if (size.height >= 900) expect(reason.bottom, "the reason the first question is asked is on the first screen").toBeLessThanOrEqual(bar.top);

      // the answers so far stand beside the questions, whole
      const status = await box(answerStatus(page));
      expect(status.bottom).toBeLessThanOrEqual(bar.top);
      expect(status.left).toBeGreaterThan((await box(question(page, "Q1"))).right);

      await expect(answerCount(page)).toHaveText("답변 0 / 3");
      await expect(answerAction(page)).toHaveCount(1);
      expect(await page.evaluate(() => window.scrollY)).toBe(0);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    });

    test("at the end of the page the last question is whole above the bar, and the answers so far are still in view", async ({ page }) => {
      await sampleToQuestions(page);
      await stageIn(page);
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      const bar = await barStands(page, size);
      const last = await box(question(page, "Q3"));
      expect(last.bottom, "the last question ends above the decision bar").toBeLessThanOrEqual(bar.top);
      await expect(answerStatus(page)).toBeInViewport({ ratio: 1 });
      expect((await box(answerStatus(page))).bottom).toBeLessThanOrEqual(bar.top);
    });
  });
}

test.describe("questions", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("the count and the action follow the answers: nothing answered is not sent as the filled action", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    const action = answerAction(page);
    await expect(answerCount(page)).toHaveText("답변 0 / 3");
    await expect(action).toHaveText("모두 나중에 답하기");
    await expect.poll(() => fillOf(action), { message: "with no answer the action is outlined, not the filled one" }).not.toBe(FILLED);
    await expect(action).toBeEnabled(); // putting every question off is still allowed: the procedure is unchanged

    await page.locator('input[name="q-Q1"][value="public"]').check();
    await expect(answerCount(page)).toHaveText("답변 1 / 3");
    await expect(action).toHaveText("답변 보내기 · 2개는 나중에");
    await expect.poll(() => fillOf(action)).toBe(FILLED);

    // "나중에 답하기" is chosen, and is still a question put off: it is not counted as an answer
    await page.locator('input[name="q-Q2"][value="later"]').check();
    await expect(answerCount(page)).toHaveText("답변 1 / 3");
    await expect(action).toHaveText("답변 보내기 · 2개는 나중에");
    // "모름" is an answer
    await page.locator('input[name="q-Q2"][value="unknown"]').check();
    await expect(answerCount(page)).toHaveText("답변 2 / 3");
    await page.locator('input[name="q-Q3"][value="no"]').check();
    await expect(answerCount(page)).toHaveText("답변 3 / 3");
    await expect(action).toHaveText("답변 보내기");
    // what is sent is what it was: every pending question, with the value chosen
    const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith("/answers")), action.click()]);
    expect(sent.postDataJSON()).toEqual({ answers: [{ questionId: "Q1", value: "public" }, { questionId: "Q2", value: "unknown" }, { questionId: "Q3", value: "no" }] });
  });

  test("a question never answered is sent as put off", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    await page.locator('input[name="q-Q3"][value="no"]').check();
    const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith("/answers")), answerAction(page).click()]);
    expect(sent.postDataJSON()).toEqual({ answers: [{ questionId: "Q1", value: "later" }, { questionId: "Q2", value: "later" }, { questionId: "Q3", value: "no" }] });
  });

  test("the answers so far: one row a question, saying its answer, and a press goes to the question", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    await expect(answerStatus(page).locator("[data-question]")).toHaveCount(3);
    await expect(statusRow(page, "Q1")).toContainText("공개 범위");
    await expect(statusRow(page, "Q1")).toContainText("답 없음");
    await page.locator('input[name="q-Q1"][value="limited"]').check();
    await expect(statusRow(page, "Q1")).toContainText("제한된 사람에게 공개");
    await page.locator('input[name="q-Q2"][value="later"]').check();
    await expect(statusRow(page, "Q2")).toContainText("나중에 답하기");
    await page.locator('input[name="q-Q2"][value="unknown"]').check();
    await expect(statusRow(page, "Q2")).toContainText("모름");
    // the state is said by a mark and by words: no row tells it by colour alone
    for (const id of ["Q1", "Q2", "Q3"]) await expect(statusRow(page, id).locator("svg")).toHaveCount(1);

    await statusRow(page, "Q3").getByRole("button").click();
    await expect(question(page, "Q3")).toBeFocused();
    const bar = await box(decideBar(page));
    await expect.poll(async () => (await box(question(page, "Q3"))).top, { message: "the question comes under the frame" }).toBeGreaterThanOrEqual(FRAME);
    expect((await box(question(page, "Q3").getByRole("heading"))).bottom).toBeLessThanOrEqual(bar.top);
  });

  test("no internal name is read, and the parts are named by nouns", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    for (const part of [answerColumn(page), answerNotes(page), decideBar(page)]) expect(await read(part)).not.toMatch(INTERNAL);
    await expect(answerNotes(page).getByRole("heading", { name: /묻지 않은 질문/ })).toBeVisible();
    await expect(page.locator(".answers")).not.toContainText(/왜 묻나요|가릴|가려/);
    // the head of a question: its number and the short name its answer is filed under
    await expect(question(page, "Q1").locator(".qcard-head")).toHaveText(/Q1\s*공개 범위/);
    // the reason is open, what each answer changes is open, the list of grounds is one press away
    await expect(questionReason(page, "Q1")).toContainText("묻는 이유");
    await expect(questionReason(page, "Q1")).toContainText("식별 가능성은 공개 범위에 따라 달라집니다");
    await expect(question(page, "Q1").getByRole("table", { name: "답변별 처리" })).toBeVisible();
    const grounds = question(page, "Q1").locator("details");
    await expect(grounds.locator("summary")).toHaveText("근거 3건");
    await expect(grounds.locator(".citation").first()).toBeHidden();
    await grounds.locator("summary").click();
    await expect(grounds.locator(".citation")).toHaveCount(3);
    // 모름 and 나중에 답하기 say what they lead to in the choice itself
    await expect(question(page, "Q1").locator(".choice-quiet", { hasText: "모름" })).toContainText("안전한 쪽으로 가정합니다");
    await expect(question(page, "Q1").locator(".choice-quiet", { hasText: "나중에 답하기" })).toContainText("검토 화면에서 답할 수 있습니다");
  });

  test("a question asked of several people: one row and one answer each, on the standard choice", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, perPersonQuestions);
    const card = question(page, "Q5");
    await expect(card.locator(".pcard-row")).toHaveCount(5);
    await expect(card.locator(".pcard-thumb")).toHaveCount(5);
    // four choices and the three quiet ones a row, all of them the standard choice card
    await expect(card.locator(".pcard-row").first().locator(".choice")).toHaveCount(7);
    await expect(page.locator(".pill")).toHaveCount(0);
    // what the quiet answers lead to is said once, next to the rows
    await expect(card.locator(".pcard-legend")).toContainText("모름: 확인되지 않은 사실로 분석에 전달됩니다.");
    await expect(card.locator(".pcard-legend")).toContainText("나중에: 검토 화면에서 답할 수 있습니다.");
    await expect(card.locator(".pcard-legend")).toContainText("기타: 맞는 답이 없으면 직접 적습니다.");
    await expect(questionReason(page, "Q5")).toContainText("대상별 동의 여부에 따라 모자이크 필요성이 달라짐");

    await expect(answerCount(page)).toHaveText("답변 0 / 8");
    await expect(statusRow(page, "Q5")).toContainText("촬영 및 이용 동의");
    await expect(statusRow(page, "Q5")).toContainText("0 / 5명");
    await card.locator(".pcard-choices label", { hasText: "이용에 대해 동의받음" }).first().click();
    await expect(answerCount(page)).toHaveText("답변 1 / 8");
    await expect(statusRow(page, "Q5")).toContainText("1 / 5명");
    // "기타" is an answer once something is typed
    const second = card.locator(".pcard-row").nth(1);
    await second.locator(".pcard-choices label", { hasText: "기타" }).click();
    await expect(answerCount(page)).toHaveText("답변 1 / 8");
    const typed = second.getByRole("textbox");
    await expect(typed).toHaveAttribute("maxlength", "200");
    await typed.fill("촬영한 날 구두로 동의받음");
    await expect(answerCount(page)).toHaveText("답변 2 / 8");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("six questions: the list of answers shows them all and stays in view down the page", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, sixQuestions);
    await expect(page.getByRole("heading", { name: "판단에 필요한 사실 6가지를 여쭙니다" })).toBeVisible();
    await expect(answerStatus(page).locator("[data-question]")).toHaveCount(6);
    await expect(answerCount(page)).toHaveText("답변 0 / 6");
    const before = await box(answerStatus(page));
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const bar = await box(decideBar(page));
    await expect(answerStatus(page)).toBeInViewport({ ratio: 1 });
    expect((await box(answerStatus(page))).height).toBe(before.height);
    expect((await box(question(page, "Q7"))).bottom).toBeLessThanOrEqual(bar.top);
  });

  test("a long question is read whole: nothing is cut and nothing spills", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, longQuestion);
    const cut = await question(page, "Q1").evaluate((card) =>
      [...card.querySelectorAll("h3, .choice-title, .choice-detail, .qcard-reason p")].filter((el) => {
        const style = getComputedStyle(el);
        return el.scrollWidth > el.clientWidth + 1 || style.textOverflow === "ellipsis" || style.webkitLineClamp !== "none";
      }).length,
    );
    expect(cut).toBe(0);
    await expect(question(page, "Q1").getByRole("heading")).toContainText("다시 올리는 것을 막을 수 있는지 알려 주세요.");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("a second round says it follows the answers given, with those answers beside it", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, secondRound);
    await expect(page.getByRole("heading", { name: "판단에 필요한 사실 1가지를 여쭙니다" })).toBeVisible();
    await expect(answerColumn(page)).toContainText("앞서 답하신 내용에 이어 더 여쭙니다.");
    await expect(page.locator(".answers")).not.toContainText("라운드");
    await expect(answerNotes(page).locator(".facts .fact")).toHaveCount(3);
    await expect(answerNotes(page)).toContainText("앞서 답한 사실");
    await expect(answerCount(page)).toHaveText("답변 0 / 1");
    await expect(answerStatus(page).locator("[data-question]")).toHaveCount(1);
  });

  test("the people check: who is asked, who is not and why", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, peopleCheck);
    await expect(page.getByRole("heading", { name: "분석 전에 화면 속 사람 2명에 대해 여쭙니다" })).toBeVisible();
    await expect(page.locator(".qcard")).toHaveCount(2);
    await expect(question(page, "Q1").locator(".pcard-row")).toHaveCount(2);
    await expect(answerColumn(page)).toContainText("무엇을 모자이크할지는 분석에서 법령과 판례를 찾아 정합니다.");
    await expect(page.locator(".answers")).not.toContainText(/가릴|가려/);
    const others = page.locator("details.pcard-others");
    await expect(others.locator("summary")).toContainText("묻지 않은 사람 3명");
    await others.locator("summary").click();
    await expect(others.locator("li")).toHaveCount(3);
    await expect(answerCount(page)).toHaveText("답변 0 / 4");
  });

  test("an error from the server is said in the bar, and the answers stay", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    await page.route("**/api/cases/*/answers", (route) => route.fulfill({ status: 500, json: { detail: "답을 저장하지 못했습니다. 잠시 뒤 다시 시도하세요." } }));
    await page.locator('input[name="q-Q1"][value="public"]').check();
    await answerAction(page).click();
    const alert = decideBar(page).getByRole("alert");
    await expect(alert).toContainText("답을 저장하지 못했습니다");
    await expect(alert).toBeInViewport({ ratio: 1 });
    await expect(page.locator('input[name="q-Q1"][value="public"]')).toBeChecked();
    await expect(answerCount(page)).toHaveText("답변 1 / 3");
    await expect(answerAction(page)).toBeEnabled();
  });

  test("while the answers are sent the action is off", async ({ page }) => {
    await sampleToQuestions(page);
    await stageIn(page);
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/cases/*/answers", async (route) => {
      await held;
      await route.continue();
    });
    for (const [id, value] of [["Q1", "public"], ["Q2", "yes"], ["Q3", "no"]]) await page.locator(`input[name="q-${id}"][value="${value}"]`).check();
    await answerAction(page).click();
    await expect(answerAction(page)).toBeDisabled();
    await expect(answerAction(page)).toHaveAttribute("aria-busy", "true");
    release();
    await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
  });

  test("the keyboard's place is never under the bar", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 });
    await sampleToQuestions(page);
    await stageIn(page);
    // Tab from the top through every control of the page: wherever the focus is, it is above the decision bar
    const bar = await box(decideBar(page));
    let under = 0;
    let steps = 0;
    for (; steps < 60; steps += 1) {
      await page.keyboard.press("Tab");
      const place = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        // a radio is drawn by its card: the card is what has to be seen
        const shown = el.closest(".choice") ?? el;
        const r = shown.getBoundingClientRect();
        return { top: r.top, bottom: r.bottom, inBar: !!el.closest(".decide-bar"), inPage: !!el.closest(".answers") };
      });
      if (!place) break;
      if (place.inBar) break;
      if (place.inPage && place.bottom > bar.top + 1) under += 1;
    }
    expect(steps).toBeGreaterThan(5);
    expect(under, "controls that took the focus under the decision bar").toBe(0);
  });
});

test.describe("at 390 px the answer screens hold", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("identity", async ({ page }) => {
    await sampleToIdentity(page);
    await stageIn(page);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    const bar = await box(decideBar(page));
    expect(bar.bottom).toBe(844);
    expect((await box(answerAction(page))).right).toBeLessThanOrEqual(390);
  });

  test("a question's label, its choices and its scene are one column, each as wide as the question", async ({ page }) => {
    // found by looking (2026-12-20): with the row turned into a column the parts kept the width of their words, so the
    // cards of each question ended at a different place and the scene was narrower than the text above it. The scene
    // stood first, which put the first question's choices under the first screen (measured: the last at 1377 px, the
    // bar at 787 px); in the order of the page they are on it, as they were before stage 4.
    await sampleToQuestions(page);
    await stageIn(page);
    for (const id of ["Q1", "Q2", "Q3"]) {
      const card = await box(question(page, id));
      const choices = await boxes(questionChoices(page, id));
      const scene = await box(question(page, id).locator(".qcard-frame"));
      for (const part of [...choices, scene]) {
        expect(Math.abs(part.left - card.left), `${id}: a part starts where the question starts`).toBeLessThanOrEqual(1);
        expect(Math.abs(part.right - card.right), `${id}: a part ends where the question ends`).toBeLessThanOrEqual(1);
      }
      // the label "답" right above the choices, and the scene under the last of them
      const label = await box(question(page, id).locator(".qcard-row:has(> .qcard-body) > .qcard-label"));
      expect(label.bottom).toBeLessThanOrEqual(choices[0].top);
      expect(Math.max(...choices.map((c) => c.bottom))).toBeLessThanOrEqual(scene.top);
    }
    const bar = await box(decideBar(page));
    for (const choice of await boxes(questionChoices(page, "Q1"))) expect(choice.bottom, "a choice of the first question is on the first screen").toBeLessThanOrEqual(bar.top);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("questions asked of several people", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, perPersonQuestions);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    expect((await box(answerAction(page))).right).toBeLessThanOrEqual(390);
  });

  test("a long question", async ({ page }) => {
    await sampleToQuestions(page);
    await openCaseAs(page, longQuestion);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });
});

test("a grouped license-plate answer counts responses without calling the plate a person", async ({ page }) => {
  await sampleToQuestions(page);
  await openCaseAs(page, (detail) => {
    const question = detail.questions.find((q: { status: string }) => q.status === "pending");
    detail.questions = [{ ...question, id: "Q1", targets: ["plate-1"], group: "ask.1.1" }];
  });
  await expect(statusRow(page, "Q1")).toContainText("0 / 1건");
});
