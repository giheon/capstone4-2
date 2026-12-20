// Locators and paths shared by the specs: the section-experiment screens, the service flow of the example video,
// and the plan review (rows on the left, the selected target's judgment on the right).
import { readFileSync } from "node:fs";
import { type APIRequestContext, type Locator, type Page, expect } from "@playwright/test";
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

/** the answers most service tests give: published to everyone, the interviewee consented, no names in captions */
export const SAMPLE_ANSWERS: [string, string][] = [["Q1", "public"], ["Q2", "yes"], ["Q3", "no"]];

/** Start the example video and stop where it asks whether two people are the same person. */
export async function sampleToIdentity(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).click();
  await page.getByRole("button", { name: "분석 시작" }).click();
  await page.getByRole("heading", { name: /같은 사람인가요/ }).waitFor({ timeout: 60_000 });
}

/** …then to the questions the analysis asks */
export async function sampleToQuestions(page: Page): Promise<void> {
  await sampleToIdentity(page);
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await page.getByRole("heading", { name: /판단에 필요한 사실/ }).waitFor({ timeout: 60_000 });
}

/**
 * The step's screen has come in. It rises a few pixels as it appears, and Playwright takes a press made on a part
 * that still moves for one that failed: it tries again, and from the fourth try it scrolls the part to the top of the
 * window on its own (measured 2026-12-19: the page went to the end of its scroll, which a person's press never does).
 * A test that reads where the page is waits for the screen to stand still first.
 */
export async function stageIn(page: Page): Promise<void> {
  // The loading skeleton also has a .stage, but is replaced along with its animations when the case arrives.
  const stage = page.locator("main.case-page > .workbar + .stage");
  await stage.waitFor();
  // the stage's entrance and every finite animation inside it (the newest log line fades in: a contrast check read in
  // the middle of it sees a colour that never stands on the screen; measured under load 2026-12-20), and the faces
  // (the first layout under load can use a fallback face). Spinners and skeletons run without end and are not awaited.
  await stage.evaluate(async (el) => {
    await document.fonts.ready;
    await Promise.all(
      el
        .getAnimations({ subtree: true })
        .filter((a) => a.effect?.getComputedTiming().endTime !== Infinity)
        .map((a) => a.finished.catch(() => undefined)),
    );
  });
}

/** …then to the plan review */
export async function sampleToReview(page: Page): Promise<void> {
  await sampleToQuestions(page);
  for (const [question, value] of SAMPLE_ANSWERS) await page.locator(`input[name="q-${question}"][value="${value}"]`).check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await page.getByRole("button", { name: "감사 요청" }).waitFor({ timeout: 60_000 });
  await stageIn(page);
}

/** …then to the audit's findings */
export async function sampleToAudit(page: Page): Promise<void> {
  await sampleToReview(page);
  await page.getByRole("button", { name: "감사 요청" }).click();
  await page.getByRole("heading", { name: /감사에서 확인할 사항/ }).waitFor({ timeout: 60_000 });
}

/** …then to the result, with every recommendation of the audit applied */
export async function sampleToResult(page: Page): Promise<void> {
  await sampleToAudit(page);
  await applyAll(page);
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ }).waitFor({ timeout: 60_000 });
}

/* ---------- the plan review: the target timeline is the list, and one target's judgment is open at a time ---------- */

/** every target's row of the target timeline, in the order shown (the scene row is not one of them) */
export const lanes = (page: Page): Locator => page.locator(".lane[data-decision]");
/** one target's row */
export const lane = (page: Page, id: string): Locator => page.locator(`.lane[data-decision="${id}"]`);
/** the judgment of the selected target: the only one on the page, with the only treatment controls there are */
export const judgment = (page: Page): Locator => page.locator("article.judgment");
/** the bar at the bottom: what was changed, and the audit request */
export const decideBar = (page: Page): Locator => page.getByRole("region", { name: "결정 바" });
/** every mask the review took off or shortened, at the head of the decisions */
export const weakened = (page: Page): Locator => page.locator("section.weakened");
/** what a change to the selected target means, under its controls; and its title */
export const change = (page: Page): Locator => judgment(page).locator(".change");
export const changeTitle = (page: Page): Locator => change(page).locator(".change-title");
/** the judgment's first lines: what the analysis recommended and, after a change, what the user set */
export const origin = (page: Page): Locator => judgment(page).locator(".origin");
/** how necessary the analysis judged the recommended treatment: the tag in the judgment's first line (it carries the provision too, when there is one) */
export const necessityTag = (page: Page, kind: "required" | "recommended"): Locator => origin(page).locator(`.gtag.is-${kind}, .tag.nec-${kind}`);
/** the judgment's reason, its grounds and the row its treatment is set in */
export const reason = (page: Page): Locator => judgment(page).locator(".judgment-why");
export const grounds = (page: Page): Locator => judgment(page).locator(".ground-list");
export const treatmentRow = (page: Page): Locator => judgment(page).locator(".treatment");
/** what the review guide says to check about the selected target */
export const toCheck = (page: Page): Locator => judgment(page).locator(".judgment-check");
/** the titles of the judgment's sections that are open to read */
export const sectionTitles = (page: Page): Locator => judgment(page).locator(".jsec-title");
/** the judgment's folded sections, or the one with this title */
export const folded = (page: Page, title?: string | RegExp): Locator => {
  const all = judgment(page).locator("details.jmore");
  return title === undefined ? all : all.filter({ has: page.locator("summary", { hasText: title }) });
};
/** one of the two treatments the selected target can be given: its choice in the treatment row */
export const methodChoice = (page: Page, id: string, method: "keep" | "mosaic"): Locator => judgment(page).locator(`input[name="method-${id}"][value="${method}"]`);
/** the selected target's ranges, and the fields their seconds are typed in (start, end, start, end …) */
export const ranges = (page: Page): Locator => judgment(page).locator(".ranges .range");
export const rangeFields = (page: Page): Locator => judgment(page).locator("input.range-input");
/** the selected target's range editor, and under it the ranges the renderer will really use, when they differ from the typed ones */
export const rangeEditor = (page: Page): Locator => judgment(page).locator(".ranges");
export const appliedRanges = (page: Page): Locator => judgment(page).locator(".ranges-applied");
/** the decide bar's count of what the review changed ("변경 없음", "변경 1건") */
export const editSummary = (page: Page): Locator => decideBar(page).locator(".review-summary");
/** the decide bar's warning, there while a mask the analysis did not call a mere recommendation is off or shortened */
export const releaseChip = (page: Page): Locator => decideBar(page).locator(".review-weakened");
/** the judgment of the whole case: one line of counts, the guide's sentences behind it */
export const caseSummary = (page: Page): Locator => page.locator("details.case-sum");
/** its line of counts ("모자이크 3 (법적 필요 2 · 권고 1) · 유지 2") */
export const caseLine = (page: Page): Locator => caseSummary(page).locator(".case-sum-line");
/** its title, the guide's sentences about the case, and the list of what to look at first */
export const caseTitle = (page: Page): Locator => caseSummary(page).locator(".case-sum-title");
export const caseSentences = (page: Page): Locator => caseSummary(page).locator(".case-sum-text");
export const caseFirst = (page: Page): Locator => caseSummary(page).locator(".case-first");
/** the panel under the review's tabs */
export const reviewPanel = (page: Page): Locator => page.locator("#review-tabpanel");
/** a tab of the review's panel */
export const reviewTab = (page: Page, id: "decisions" | "facts" | "questions"): Locator => page.locator(`#review-tab-${id}`);

/** every row of the target timeline, the scene row included */
export const timelineRows = (page: Page): Locator => page.locator(".lanes .lane");
/** the part of a row that is pressed to choose its target: its number, its name and its marks */
export const laneHead = (page: Page, id: string): Locator => lane(page, id).locator(".lane-head");
/** the row that is chosen: there is one */
export const chosenLanes = (page: Page): Locator => page.locator('.lane-head[aria-pressed="true"]');
/** the rows drawn as a legally required mosaic taken off */
export const releasedLanes = (page: Page): Locator => page.locator(".lane.is-released");
/** the flags of the rows the review guide lists something to check about */
export const checkFlags = (page: Page): Locator => page.locator(".lane[data-decision] .lane-flag.is-check");
/** what a row's treatment was before the user changed it, struck through at the end of the row's name */
export const struck = (page: Page, id: string): Locator => lane(page, id).locator("s");
/** the treatment a row shows, a mark and a word, in the column every row keeps it in */
export const laneTreatment = (page: Page, id: string): Locator => lane(page, id).locator(".lane-marks .treat");
/** a row's stretches on the track: each is a button that chooses the target and shows where the stretch starts */
export const laneSegments = (page: Page, id: string): Locator => lane(page, id).locator(".lane-seg");
/** the mark a row carries, with a name a screen reader reads, when its legally required mosaic was taken off */
export const releaseMark = (page: Page, id: string): Locator => lane(page, id).locator('.lane-marks [aria-label="법적으로 필요한 모자이크 해제"]');
/** the flag a row carries when its shape or its ranges were edited and its treatment is the one recommended */
export const editFlag = (page: Page, id: string): Locator => lane(page, id).locator(".lane-flag.is-edited");
/** the flag a row carries when its legally required mosaic was made shorter: said in the place of the edit flag */
export const cutFlag = (page: Page, id: string): Locator => lane(page, id).locator(".lane-flag.is-cut");
/** a row's ground tag: what its treatment rests on, in the column every row keeps it in */
export const laneGround = (page: Page, id: string): Locator => lane(page, id).locator(".lane-marks .gtag");
/** the targets the picture draws as a legally required mosaic that is off (the example's illustrated scene) */
export const releasedOnPicture = (page: Page): Locator => page.locator(".review-player svg.scene g.ov.ov-released");
/** a colour of the service's own, as the page works it out ("--err" → "rgb(…)") */
export const tokenColor = (page: Page, name: string): Promise<string> =>
  page.locator(".theme-service").first().evaluate((el, token) => {
    const probe = document.createElement("i");
    probe.style.color = `var(${token})`;
    el.appendChild(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  }, name);
/** a filter over the list, by its word ("모자이크 3" is `laneFilter(page, "모자이크")`) */
export const laneFilter = (page: Page, word: string): Locator => page.getByRole("group", { name: "대상 거르기" }).getByRole("button", { name: new RegExp(`^${word} \\d+$`) });
/** the target timeline, and the part of it that scrolls when the rows are many */
export const targetTimeline = (page: Page): Locator => page.getByRole("region", { name: "대상 타임라인" });
export const laneArea = (page: Page): Locator => page.locator(".lanes-body");
/** the rows whose middle lies under the lower edge of the list's area: the ones it does not show yet */
export const rowsUnderListArea = (page: Page): Promise<number> =>
  laneArea(page).evaluate((area) => {
    const bottom = area.getBoundingClientRect().bottom;
    return [...area.querySelectorAll(".lane[data-decision]")].filter((row) => {
      const r = row.getBoundingClientRect();
      return r.top + r.height / 2 > bottom;
    }).length;
  });
/** the number the list says is below its area ("아래 12건" → 12); 0 when it says nothing */
export const saidBelow = (page: Page): Promise<number> => page.evaluate(() => Number((document.querySelector(".lanes-more button")?.textContent ?? "").replace(/\D/g, "")));
/** how to read the screen and which keys it has: the panel one button opens */
export const helpPanel = (page: Page): Locator => page.locator("#review-help");
/** the review's picture with its controls; its frame; the button under it that plays and pauses */
export const reviewPicture = (page: Page): Locator => page.locator(".review-player");
export const pictureFrame = (page: Page): Locator => page.locator(".review-player .player-frame");
export const playButton = (page: Page): Locator => page.locator(".review-player .player-controls button").first();
/** the ground tags laid on the picture, one beside each mosaic of the moment shown */
export const pictureTags = (page: Page): Locator => page.locator(".review-player .onvideo-tag");
/** a target as the example's illustrated scene draws it on the picture (it is pressed to choose the target) */
export const onPicture = (page: Page, id: string): Locator => page.locator(`.review-player svg.scene g.ov[data-decision="${id}"]`);

/** press a target where the picture draws it */
export async function pressOnPicture(page: Page, id: string): Promise<void> {
  await onPicture(page, id).locator(".ov-shape").click();
}

/**
 * Bring a row to the middle of the list's own area, as turning the wheel over a long list does (a list that fits
 * stays as it is). Nothing else moves, so a page that scrolls afterwards was scrolled by the screen and not by the
 * test reaching for the row.
 */
export async function showLane(page: Page, id: string): Promise<void> {
  await lane(page, id).evaluate((row) => {
    const area = row.closest(".lanes-body");
    if (!area || area.scrollHeight <= area.clientHeight + 1) return;
    const [a, r] = [area.getBoundingClientRect(), row.getBoundingClientRect()];
    area.scrollTop += r.top - a.top - (a.height - r.height) / 2;
  });
}

/** choose a target as a person does, by its row, and wait for its judgment */
export async function pick(page: Page, id: string): Promise<void> {
  await showLane(page, id);
  await laneHead(page, id).click();
  await page.locator(`article.judgment[data-decision="${id}"]`).waitFor();
}

/** choose a target and set its treatment */
export async function setMethod(page: Page, id: string, method: "keep" | "mosaic"): Promise<void> {
  await pick(page, id);
  await methodChoice(page, id, method).check();
}

/** the ids of the rows, top to bottom */
export const laneOrder = (page: Page): Promise<string[]> => lanes(page).evaluateAll((rows) => rows.map((row) => row.getAttribute("data-decision") ?? ""));

/**
 * Nothing the review says has these words, whichever target is open. One target's judgment is on the page at a
 * time, so each is opened in turn (the last row is the one left open).
 */
export async function reviewNeverSays(page: Page, words: RegExp): Promise<void> {
  for (const id of await laneOrder(page)) {
    await pick(page, id);
    await expect(page.locator(".review")).not.toContainText(words);
  }
}

/** the clock of the review's player, in seconds ("00:12.0 / 01:12.0" → 12) */
export async function playerClock(page: Page): Promise<number> {
  const text = await page.locator(".review-player .player-time").innerText();
  const m = /(\d+):(\d+(?:\.\d+)?)/.exec(text);
  if (!m) throw new Error(`no time in "${text}"`);
  return Number(m[1]) * 60 + Number(m[2]);
}

/** the case page with the server's answer changed on the way: for states the mock never reaches on its own */
export async function openCaseAs(page: Page, alter: (detail: Record<string, any>) => void): Promise<string> {
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  const detail = await (await page.request.get(`/api/cases/${id}`)).json();
  alter(detail);
  await page.route(`**/api/cases/${id}`, (route) => route.fulfill({ json: detail }));
  await page.reload();
  await stageIn(page);
  return id;
}

interface Extra {
  label: string;
  target: string;
  kind: string;
  scope: string;
  /** the decision of the example it copies its treatment, its grounds and its sentences from */
  like: string;
  ranges: [number, number][];
  /** the target it is listed under */
  on?: string;
}

/** fifteen more targets for the example video: a café that is busier than the example */
const EXTRA: Extra[] = [
  { label: "person-3 · 직원 전신", target: "syn-body-3", kind: "person", scope: "body", like: "D-1", ranges: [[49, 58]], on: "person-3" },
  { label: "person-3 왼팔 문신", target: "syn-tattoo-3", kind: "region", scope: "region", like: "D-1", ranges: [[51.7, 58.3]], on: "person-3" },
  { label: "person-4 · 손님 얼굴", target: "person-4", kind: "person", scope: "face", like: "D-1", ranges: [[8, 21]] },
  { label: "person-4 휴대전화 화면", target: "text-4", kind: "text", scope: "text", like: "D-2", ranges: [[12, 19.5]], on: "person-4" },
  { label: "person-5 · 손님 얼굴", target: "person-5", kind: "person", scope: "face", like: "D-1", ranges: [[14, 33]] },
  { label: "person-6 · 배달 기사 얼굴", target: "person-6", kind: "person", scope: "face", like: "D-1", ranges: [[35, 39.5]] },
  { label: "person-6 조끼 글자", target: "text-6", kind: "text", scope: "text", like: "D-2", ranges: [[35, 39.5]], on: "person-6" },
  { label: "person-7 · 창밖 보행자 얼굴", target: "person-7", kind: "person", scope: "face", like: "D-3", ranges: [[22, 26]] },
  { label: "person-8 · 창밖 보행자 얼굴", target: "person-8", kind: "person", scope: "face", like: "D-3", ranges: [[43, 47]] },
  { label: "창밖 오토바이 번호판", target: "plate-2", kind: "plate", scope: "plate", like: "D-3", ranges: [[30, 32.4]] },
  { label: "카운터 영수증 글자", target: "text-7", kind: "text", scope: "text", like: "D-2", ranges: [[60, 66]] },
  { label: "노트북 화면", target: "text-8", kind: "text", scope: "text", like: "D-3", ranges: [[0, 72]] },
  { label: "person-9 · 인터뷰 진행자 얼굴", target: "person-9", kind: "person", scope: "face", like: "D-4", ranges: [[0, 4.5], [62, 72]] },
  { label: "메뉴판", target: "text-3", kind: "text", scope: "region", like: "D-5", ranges: [[10, 30]] },
  { label: "벽면 포스터 글자", target: "text-9", kind: "text", scope: "region", like: "D-5", ranges: [[0, 72]] },
];

/**
 * The example case with twenty decisions instead of five, for `openCaseAs`: synthetic, to see whether the review
 * holds its layout with a long list. Each added decision copies one of the example's five (D-1 … D-5) with its
 * judgment card, under a number and a target of its own. The picture has no place for the added targets: they are
 * rows and judgments only.
 */
export function manyTargets(detail: Record<string, any>): void {
  const plan = detail.plan;
  const guide = plan?.guide;
  if (!plan || !guide) throw new Error("the case has no plan with a review guide to add targets to");
  const base: Record<string, any>[] = [...plan.decisions];
  const cards: Record<string, any>[] = [...guide.cards];
  EXTRA.forEach((extra, i) => {
    const n = base.length + i + 1;
    const id = `D-${n}`;
    const like = base.find((d) => d.id === extra.like);
    const card = cards.find((g) => g.decisionIds.includes(extra.like));
    if (!like || !card) throw new Error(`the example has no ${extra.like} with a judgment card`);
    const swap = (ids: string[]) => ids.map((r) => (r === like.id ? id : r));
    plan.decisions.push({ ...like, id, targetId: extra.target, targetLabel: extra.label, scope: extra.scope, ranges: extra.ranges });
    guide.cards.push({
      ...card,
      id: `G-${n}`,
      targets: [{ id: extra.target, label: extra.label }],
      decisionIds: [id],
      sections: Object.fromEntries(Object.entries(card.sections as Record<string, { text: string; refs: string[] }[]>).map(([key, lines]) => [key, lines.map((line) => ({ ...line, refs: swap(line.refs) }))])),
    });
    guide.refs[id] = { kind: "decision", label: extra.label };
    if (!detail.targets.some((t: { id: string }) => t.id === extra.target)) {
      detail.targets.push({ id: extra.target, kind: extra.kind, label: extra.label, detail: "합성 대상", ranges: extra.ranges, cues: [], attachedTo: extra.on, tracks: [], personal: true });
    }
  });
}

/** …the plan review of the example with twenty targets (synthetic) */
export async function sampleToReviewOfMany(page: Page): Promise<void> {
  await sampleToReview(page);
  await openCaseAs(page, manyTargets);
  await page.getByRole("button", { name: "감사 요청" }).waitFor();
  await lanes(page).nth(19).waitFor();
}

/** the demo run the mock records when it starts: it is over, so its record does not move */
export async function finishedDemoRun(request: APIRequestContext): Promise<string> {
  const runs = (await (await request.get("/api/lab/runs")).json()) as { id: string; status: string; live: boolean }[];
  const demos = runs.filter((r) => r.id.startsWith("demo_") && r.status === "COMPLETED" && !r.live);
  if (demos.length === 0) throw new Error("the mock backend has no finished demo run");
  return demos[demos.length - 1].id;
}

/* ---------- fork `audit` (design 46, stage 4): the audit's findings and what is decided about each ---------- */

/** every finding of the audit, in the audit's order: the rows of one ruled list */
export const findings = (page: Page): Locator => page.locator("li.finding");
/** the findings whose words include this text */
export const finding = (page: Page, text: string | RegExp): Locator => findings(page).filter({ hasText: text });
/** one finding by its number (F-1) */
export const findingOf = (page: Page, id: string): Locator => page.locator(`li.finding[data-finding="${id}"]`);
/** a finding's conclusion in one sentence, the scene beside it, and its severity (a mark and a word) */
export const findingTitle = (f: Locator): Locator => f.locator(".finding-title");
export const findingStill = (f: Locator): Locator => f.locator(".finding-still");
export const severity = (f: Locator): Locator => f.locator(".sev");
/** the target a finding is about: the plan's decision drawn with the review's marks, or the finding's own name for it */
export const findingTarget = (f: Locator): Locator => f.locator(".finding-target");
/** a finding's two choices, and the reason a refusal needs */
export const applyChoice = (f: Locator): Locator => f.getByRole("radio", { name: "권고 적용" });
export const rejectChoice = (f: Locator): Locator => f.getByRole("radio", { name: "거부하고 위험 수용" });
export const rejectReason = (f: Locator): Locator => f.locator("textarea");
/** what refusing a finding leaves in the output, said once it is refused: only a finding about a legally required mosaic says it */
export const refusalMeans = (f: Locator): Locator => f.locator(".finding-means");

/** apply the recommendation of every finding */
export async function applyAll(page: Page): Promise<void> {
  for (const f of await findings(page).all()) await applyChoice(f).check();
}

/** the decide bar's count of what is decided so far ("결정 1 / 3 · 권고 적용 1 · 위험 수용 0 · 미정 2건") */
export const auditSummary = (page: Page): Locator => decideBar(page).locator(".audit-summary");
/** the decide bar's warning while going on would leave a legally required mosaic off or shortened */
export const auditReleased = (page: Page): Locator => decideBar(page).locator(".audit-released");
/** the audit screen's one action, and the way back to the plan */
export const goOn = (page: Page): Locator => page.getByRole("button", { name: /출력 영상 만들기/ });
export const backToPlan = (page: Page): Locator => page.getByRole("button", { name: /계획으로 돌아가/ });
/** the requirements beside the findings, and one of them by its number (REQ-1) */
export const requirementRows = (page: Page): Locator => page.locator(".audit-reqs > li");
export const requirementRow = (page: Page, id: string): Locator => page.locator(`.audit-reqs > li[data-requirement="${id}"]`);

/** …the audit of the example after something was changed in the plan review */
export async function sampleToAuditAfter(page: Page, edit: (page: Page) => Promise<void>): Promise<void> {
  await sampleToReview(page);
  await edit(page);
  await page.getByRole("button", { name: "감사 요청" }).click();
  await page.getByRole("heading", { name: /감사에서 확인할 사항/ }).waitFor({ timeout: 60_000 });
  await stageIn(page);
}

/* ---------- fork answers (design 46, stage 4): the identity check and the questions ---------- */

/** the column the user answers in, and the notes beside it */
export const answerColumn = (page: Page): Locator => page.locator(".answers-main");
export const answerNotes = (page: Page): Locator => page.locator(".answers-side");
/** the two stills of the identity check, and its choices */
export const identityShots = (page: Page): Locator => page.locator(".identity-shot");
export const identityChoices = (page: Page): Locator => page.locator(".identity-choices .choice");
/** a question by its number (a question asked of several people: the number of its first row) */
export const question = (page: Page, id: string): Locator => page.locator(`#question-${id}`);
/** a question's choices, the quiet ones (모름 · 나중에 답하기 · 기타) included */
export const questionChoices = (page: Page, id: string): Locator => question(page, id).locator(".choice");
/** the reason a question is asked: always open under its choices */
export const questionReason = (page: Page, id: string): Locator => question(page, id).locator(".qcard-reason");
/** the count of answers the decision bar keeps ("답변 1 / 3") */
export const answerCount = (page: Page): Locator => decideBar(page).locator(".answers-count");
/** the action of the decision bar on a screen that is answered */
export const answerAction = (page: Page): Locator => decideBar(page).locator(".decide-bar-end .btn");
/** 답변 현황: every question with the answer it has so far; one of its rows */
export const answerStatus = (page: Page): Locator => page.locator(".answer-status");
export const statusRow = (page: Page, id: string): Locator => answerStatus(page).locator(`[data-question="${id}"]`);

const PERSON_OPTIONS = [
  { value: "self", label: "사용자 본인" },
  { value: "agreed", label: "이용에 대해 동의받음" },
  { value: "shot-only", label: "촬영만 알고 있고 이용 동의는 없음" },
  { value: "none", label: "동의 없음/모르는 사람" },
];

/** three more people for the example, as the real backend names them */
function morePeople(detail: Record<string, any>): string[] {
  for (const n of [4, 5, 6]) {
    if (!detail.targets.some((t: { id: string }) => t.id === `person-${n}`)) {
      detail.targets.push({ id: `person-${n}`, kind: "person", label: `인물 ${n}`, detail: "성인으로 보임", ranges: [[8, 21]], cues: [], tracks: [], personal: true });
    }
  }
  return ["person-2", "person-3", "person-4", "person-5", "person-6"];
}

/**
 * For `openCaseAs`: the example's questions and, after them, one question asked of each of five people (rules m1:
 * one card, one row and one answer per person, and an answer the user may type). Synthetic, in the shape the real
 * backend sends (records R01–R04): a short reason, no citations, no table of what each answer changes.
 */
export function perPersonQuestions(detail: Record<string, any>): void {
  morePeople(detail).forEach((id, i) => {
    detail.questions.push({
      id: `Q${5 + i}`,
      factKey: `${id}.person_consent`,
      round: 1,
      prompt: "이 인물에게서 위 방식의 영상 이용(공개·제공)에 대해 동의를 받으셨나요? 또는 사용자 본인인가요?",
      note: "촬영 및 이용 동의",
      options: PERSON_OPTIONS,
      basis: "대상별 동의 여부에 따라 모자이크 필요성이 달라짐",
      citations: [],
      impact: [],
      status: "pending",
      targets: [id],
      frameAt: 12 + i * 4,
      group: "ask.1.2",
      otherLimit: 200,
    });
  });
}

/** For `openCaseAs`: six questions of the analyst's own instead of three (the most one round asks) */
export function sixQuestions(detail: Record<string, any>): void {
  const base = detail.questions.filter((q: { status: string }) => q.status === "pending");
  ["촬영 장소", "촬영 고지", "영상 보관 기간"].forEach((note, i) => {
    detail.questions.push({ ...base[i % base.length], id: `Q${5 + i}`, factKey: `synthetic.fact_${i}`, note, prompt: `${note}에 대해 알려 주세요.`, frameAt: undefined, targets: [] });
  });
}

/** For `openCaseAs`: the first question with a sentence, choices and a reason far longer than the example's */
export function longQuestion(detail: Record<string, any>): void {
  const q = detail.questions.find((x: { status: string }) => x.status === "pending");
  q.prompt = "이 영상을 회사 누리집과 유튜브 채널, 사내 교육 자료, 협력사에 보내는 제안서의 첨부 영상 가운데 어디에 어느 범위까지 공개하거나 제공할 예정인지, 그리고 공개한 뒤에 다른 사람이 내려받아 다시 올리는 것을 막을 수 있는지 알려 주세요.";
  q.note = "공개 범위와 재배포 통제 가능성";
  q.options = q.options.map((o: { label: string; detail?: string }) => ({ ...o, label: `${o.label} (누리집 · 유튜브 · 사내 교육 자료 · 협력사 제안서 첨부를 모두 포함해 가장 가까운 것)`, detail: `${o.detail ?? ""} · 내려받기와 재게시를 막을 수 없는 경우를 포함합니다. 확실하지 않으면 모름을 고르세요.` }));
  q.basis = `${q.basis} ${q.basis} ${q.basis}`;
}

/**
 * For `openCaseAs`: a second round. The first three questions are answered (their answers are facts), a question
 * was left out, and one new question is asked.
 */
export function secondRound(detail: Record<string, any>): void {
  const answers: Record<string, string> = { Q1: "public", Q2: "unknown", Q3: "no" };
  detail.facts = [];
  for (const q of detail.questions) {
    const value = answers[q.id];
    if (!value) continue;
    q.status = "answered";
    q.answer = value;
    detail.facts.push({ key: q.factKey, label: q.note, value, valueLabel: value === "unknown" ? "모름" : q.options.find((o: { value: string }) => o.value === value)?.label, questionId: q.id });
  }
  detail.questions.push({
    id: "Q5",
    factKey: "edit.thumbnail",
    round: 2,
    prompt: "영상의 대표 그림(썸네일)에 직원의 얼굴이 들어가나요?",
    note: "대표 그림",
    options: [
      { value: "yes", label: "들어갑니다" },
      { value: "no", label: "들어가지 않습니다" },
    ],
    basis: "대표 그림은 영상을 열지 않은 사람에게도 보입니다.",
    citations: [],
    impact: [],
    status: "pending",
    targets: ["person-3"],
    frameAt: 12,
  });
}

/**
 * For `openCaseAs`: the people check before the analysis (ADR-0019), asked of two people and not asked of three,
 * with the reason for each of those.
 */
export function peopleCheck(detail: Record<string, any>): void {
  const people = morePeople(detail);
  const asked = people.slice(0, 2);
  detail.questions = [
    ...asked.map((id, i) => ({
      id: `Q${1 + i}`,
      factKey: `${id}.identity`,
      round: 1,
      prompt: "이 사람은 누구인가요?",
      note: "누구인지",
      options: [
        { value: "self", label: "나(영상을 올린 사람)" },
        { value: "known", label: "아는 사람" },
        { value: "stranger", label: "모르는 사람" },
      ],
      basis: "누구인지에 따라 동의를 확인할 수 있는지가 달라집니다.",
      citations: [],
      impact: [],
      status: "pending",
      targets: [id],
      frameAt: 12 + i * 8,
      group: "intake.identity",
    })),
    ...asked.map((id, i) => ({
      id: `Q${3 + i}`,
      factKey: `${id}.consent`,
      round: 1,
      prompt: "이번 이용에 동의했나요?",
      note: "이번 이용에 대한 동의",
      options: [
        { value: "yes", label: "동의함" },
        { value: "no", label: "동의하지 않음" },
      ],
      basis: "동의는 이용 목적마다 따로 확인합니다.",
      citations: [],
      impact: [],
      status: "pending",
      targets: [id],
      frameAt: 12 + i * 8,
      group: "intake.consent",
    })),
  ];
  detail.intake = { asked, how: "model", others: people.slice(2).map((target) => ({ target, reason: "화면에 잠깐 지나가 얼굴이 작게 보입니다." })) };
}

/**
 * Waits until the page's CSS transitions have run out. The decision bar's action changes its fill over a short
 * transition when a choice turns it on; a contrast check read in the middle of it sees a colour that never stands on
 * the screen (measured 2026-12-20: the whole mock run with two workers read the identity action mid-way once).
 */
export async function transitionsDone(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    await Promise.all(
      document
        .getAnimations()
        .filter((a) => a instanceof CSSTransition)
        .map((a) => a.finished.catch(() => undefined)),
    );
  });
}

/* ---------- fork home (design 46, stage 5): the home, and the screens of a case that wait ---------- */

/** the form a new case starts from: the upload area, the example video, 분석 시작 */
export const newCase = (page: Page): Locator => page.locator("form.new-case");
export const uploadArea = (page: Page): Locator => newCase(page).locator(".dropzone");
export const exampleButton = (page: Page): Locator => newCase(page).getByRole("button", { name: /예시 영상/ });
export const startButton = (page: Page): Locator => newCase(page).getByRole("button", { name: "분석 시작" });
/** the card of the video that was chosen */
export const chosenSource = (page: Page): Locator => newCase(page).locator(".source-card");
/** the home's two columns: the new case with 진행 순서 under it, and 최근 작업 */
export const homeMain = (page: Page): Locator => page.locator("main.home .home-main");
export const homeAside = (page: Page): Locator => page.locator("main.home .home-aside");
/** 진행 순서: the seven steps as the home lists them, and a row's mark */
export const sequenceRows = (page: Page): Locator => page.locator("main.home .how-list > li");
/** 최근 작업: the region, its rows, the state a row says (a mark and its words), how many cases wait for an answer */
export const recent = (page: Page): Locator => page.locator("main.home section.recent");
export const recentRows = (page: Page): Locator => recent(page).locator(".recent-item");
export const recentState = (row: Locator): Locator => row.locator(".recent-state");
export const recentWaiting = (page: Page): Locator => recent(page).locator(".recent-waiting");

/** the screen of a case that waits (analysis, legal judgment, audit, rendering, paused): its two columns */
export const progress = (page: Page): Locator => page.locator("main.case-page .progress");
export const progressMain = (page: Page): Locator => progress(page).locator(".progress-main");
export const progressSide = (page: Page): Locator => progress(page).locator(".progress-side");
/** its title: what is being done now, in a sentence */
export const progressTitle = (page: Page): Locator => progress(page).locator(".progress-title");
/** 진행 기록: every line the run has reported, newest first */
export const logLines = (page: Page): Locator => progressMain(page).locator(".feed .feed-item");
/** 다음 순서: the step that comes next, in the work bar's notation */
export const nextStep = (page: Page): Locator => progressSide(page).locator(".next-step");
/** 출력 과정: the sub-steps of rendering the backend reports */
export const renderSteps = (page: Page): Locator => progressMain(page).locator(".render-step");
/** the notice of a paused case: why it stopped */
export const pauseNotice = (page: Page): Locator => progressMain(page).locator(".notice");

export interface ListedCase {
  name: string;
  status: string;
  minutesAgo: number;
  /** a run that covered only part of the pipeline (COMPLETED, without output) */
  stoppedAfter?: string;
}

/** the home with these cases as its list instead of the server's (each a `CaseSummary`) */
export async function homeWithCases(page: Page, cases: ListedCase[]): Promise<void> {
  const video = { filename: "카페_인터뷰.mov", sizeBytes: 44_355_584, durationSec: 72, width: 1920, height: 1080, fps: "29.97", codec: "HEVC Main 10", audio: "AAC 48 kHz 2ch", frameCount: 2158, sample: true };
  const list = cases.map((c, i) => ({
    id: `case_listed_${i}`,
    title: c.name,
    createdAt: new Date(Date.now() - c.minutesAgo * 60_000).toISOString(),
    status: c.status,
    video,
    upload: { filename: c.name, sizeBytes: 1 },
    costUsd: 0,
    costCapUsd: 0,
    autopilot: false,
    ...(c.stoppedAfter ? { stoppedAfter: c.stoppedAfter } : {}),
  }));
  await page.route("**/api/cases", (route) => (route.request().method() === "GET" ? route.fulfill({ json: list }) : route.fallback()));
  await page.goto("/");
  await (cases.length ? recentRows(page).first() : uploadArea(page)).waitFor();
}

/** twelve cases, one or more in every state the list can show */
export const MANY_CASES: ListedCase[] = [
  { name: "매장 홍보 영상 2차.mp4", status: "AWAITING_REVIEW", minutesAgo: 14 },
  { name: "행사 스케치_최종.mov", status: "ANALYZING", minutesAgo: 2 },
  { name: "2026 가을 학술제 개회식 전체 녹화본_편집 전 원본_카메라 B.mp4", status: "AWAITING_ANSWERS", minutesAgo: 31 },
  { name: "카페_인터뷰.mov", status: "COMPLETED", minutesAgo: 185 },
  { name: "입학 설명회 질의응답.mp4", status: "PAUSED", minutesAgo: 260 },
  { name: "거리 인터뷰 03.mov", status: "FAILED", minutesAgo: 1500 },
  { name: "구간 실험 실행.mp4", status: "COMPLETED", minutesAgo: 2900, stoppedAfter: "legal_analyst" },
  { name: "R03.mp4", status: "COMPLETED", minutesAgo: 4400 },
  { name: "사내 교육 영상.mp4", status: "AWAITING_AUDIT_CONFIRM", minutesAgo: 5000 },
  { name: "졸업식 스케치.mp4", status: "COMPLETED", minutesAgo: 9000 },
  { name: "R03.mp4", status: "COMPLETED", minutesAgo: 9500 },
  { name: "오래된 작업.mp4", status: "RENDERING", minutesAgo: 12000 },
];

/**
 * A state a case passes through on its own, held still: for `openCaseAs`, on a case that has reached the plan
 * review (so it has what the analysis found, the answers and the plan).
 */
/** Adds a line the mock itself writes at a later step (its words, in mock/flow.ts) after the review-era log. */
function logAfter(d: Record<string, any>, text: string): void {
  const last = d.activity[d.activity.length - 1];
  d.activity = [...d.activity, { seq: (last?.seq ?? 0) + 1, t: (last?.t ?? 0) + 3000, text, tone: "info" }];
}

export const WAITING: Record<"analyzing" | "legal" | "auditing" | "rendering" | "paused", (detail: Record<string, any>) => void> = {
  analyzing: (d) => {
    Object.assign(d, { status: "ANALYZING", perception: null, facts: [], questions: [], analyses: [], requirements: [], plan: null, findings: [], renderSteps: [], report: null });
    d.activity = d.activity.slice(0, 2);
  },
  legal: (d) => {
    Object.assign(d, { status: "ANALYZING_LEGAL", plan: null, findings: [], renderSteps: [], report: null });
    // the log as it stands while the legal analysis still runs (the mock keeps it oldest first): up to the
    // citation check, before the requirements are settled and the plan is drawn
    d.activity = d.activity.slice(0, 9);
  },
  auditing: (d) => {
    Object.assign(d, { status: "AUDITING", findings: [], renderSteps: [], report: null });
    logAfter(d, "다른 모델이 수정된 계획을 다시 검증하고 있습니다.");
  },
  rendering: (d) => {
    Object.assign(d, {
      status: "RENDERING",
      report: null,
      renderSteps: [
        { label: "원본 디코드", state: "done" },
        { label: "프레임 수정 · 재인코딩", state: "running" },
        { label: "스트림 복사 · 마무리", state: "pending" },
        { label: "출력 검증", state: "pending" },
      ],
    });
    logAfter(d, "다른 모델이 수정된 계획을 다시 검증하고 있습니다.");
    logAfter(d, "원본 스트림에 처리 결과를 입히고 있습니다.");
  },
  paused: (d) => {
    Object.assign(d, { status: "PAUSED", pauseReason: "user", findings: [], renderSteps: [], report: null });
  },
};

/**
 * An upload whose answer `page.route` holds never leaves the browser, so the browser never reports its body sent
 * (the upload's `load` event): `bodySent` reports it for the page, as a browser does once the last byte is out.
 * Call `reportsBodySent` before the page is opened.
 */
export async function reportsBodySent(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (this: XMLHttpRequest, body?: Document | XMLHttpRequestBodyInit | null) {
      (window as unknown as { bodySent: () => void }).bodySent = () => {
        const size = { lengthComputable: true, loaded: 1, total: 1 };
        this.upload.dispatchEvent(new ProgressEvent("progress", size));
        this.upload.dispatchEvent(new ProgressEvent("load", size));
      };
      return send.call(this, body);
    };
  });
}
export const bodySent = (page: Page): Promise<void> => page.evaluate(() => (window as unknown as { bodySent: () => void }).bodySent());

/* ---------- fork `result` (design 46, stage 5): the result as a document, and the partial result ---------- */

/** the reason typed when an audit recommendation is refused on the way to the result */
export const KEPT_REASON = "명찰은 매장 안에서 이미 공개된 정보라 유지";

/**
 * …to the result with the name tag's legally required mosaic taken off in the review and kept against the audit's
 * recommendation (every other recommendation applied). `narrow` also ends the staff face's first range at 30 s
 * instead of 38 s: a legally required mosaic that is shorter in the output.
 */
export async function sampleToResultReleased(page: Page, { narrow = false }: { narrow?: boolean } = {}): Promise<void> {
  await sampleToReview(page);
  await setMethod(page, "D-2", "keep");
  if (narrow) {
    await pick(page, "D-1");
    await rangeFields(page).nth(1).fill("30");
    await rangeFields(page).nth(1).blur();
  }
  await page.getByRole("button", { name: "감사 요청" }).click();
  await page.getByRole("heading", { name: /감사에서 확인할 사항/ }).waitFor({ timeout: 60_000 });
  // the audit screen of stage 4: a finding is a row of one ruled list, decided with its two radios (merged 2026-12-20)
  for (const f of await findings(page).all()) {
    if ((await f.textContent())?.includes("충족되지 않습니다")) {
      await rejectChoice(f).check();
      await rejectReason(f).fill(KEPT_REASON);
    } else await applyChoice(f).check();
  }
  await goOn(page).click();
  await page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ }).waitFor({ timeout: 60_000 });
}

/** the result screen */
export const result = (page: Page): Locator => page.locator(".result");
/** its contents: every section of the document by name (a rail beside the text, a bar over it on a narrow window) */
export const resultToc = (page: Page): Locator => page.getByRole("navigation", { name: "보고서 목차" });
export const tocLink = (page: Page, name: string): Locator => resultToc(page).locator("a.rtoc-link").filter({ has: page.locator(".rtoc-name", { hasText: new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`) }) });
/** the names in the contents, top to bottom */
export const tocNames = (page: Page): Promise<string[]> => resultToc(page).locator(".rtoc-name").allTextContents();
/** the entry of the section being read: there is one */
export const tocHere = (page: Page): Locator => resultToc(page).locator('a[aria-current="location"] .rtoc-name');
/** what an entry says beside its name (a check that warned or failed) */
export const tocNote = (page: Page, name: string): Locator => tocLink(page, name).locator(".rtoc-note");
/** on a narrow window: the bar that names the section being read and opens the list */
export const tocBar = (page: Page): Locator => resultToc(page).locator("button.rtoc-bar");
/** the output picture with the downloads under it, and the document beside it */
export const resultMedia = (page: Page): Locator => page.locator("aside.result-media");
export const resultPicture = (page: Page): Locator => resultMedia(page).locator(".player-frame");
export const resultDoc = (page: Page): Locator => page.locator("article.rdoc");
/** the titles of the document's sections, top to bottom */
export const sectionNames = (page: Page): Promise<string[]> => resultDoc(page).locator("section > .section-title, section > .rsec-head > .section-title").allTextContents();
/** a section of the document, by its title */
export const resultSection = (page: Page, title: string): Locator => resultDoc(page).locator("section.result-section", { has: page.getByRole("heading", { name: title, exact: true }) });
/** the state under the title (a mark, the word, when it finished), and its word */
export const resultState = (page: Page): Locator => page.locator(".result-state");
export const resultStateWord = (page: Page): Locator => page.locator(".result-state-word");
/** the three summaries: the output's final state counted by rule, what changed since the first recommendation, the analysis' own summary */
export const finalSummary = (page: Page): Locator => page.locator("section#r-final");
export const changeLog = (page: Page): Locator => page.locator("section#r-changes");
export const firstSummary = (page: Page): Locator => page.locator("section#r-first");
/** a count of the final summary, by its label ("모자이크", "유지", "감사 권고", "출력 검증") */
export const finalCount = (page: Page, label: string): Locator => finalSummary(page).locator(`dt:text-is("${label}") + dd`);
/** the warning of the final summary: masks the analysis did not call a mere recommendation that the output lacks or has for a shorter time */
export const releaseNotice = (page: Page): Locator => finalSummary(page).locator(".notice.tone-err");
/** the quiet note of the final summary: recommended masks taken off or shortened */
export const lightNotice = (page: Page): Locator => finalSummary(page).locator(".notice.rweak-light");
/** the rows of the change log: one per decision that is not what was first recommended */
export const changeRows = (page: Page): Locator => changeLog(page).locator(".rchanges > li");
export const changeRow = (page: Page, id: string): Locator => changeLog(page).locator(`.rchanges > li[data-decision="${id}"]`);
/** the note over the analysis' summary: when it was written and what it does not know */
export const firstOrigin = (page: Page): Locator => firstSummary(page).locator(".rorigin");
/** the folds of "대상별 판단": one per judgment card */
export const resultTargets = (page: Page): Locator => page.locator("details.rtarget");
/** the line of one decision in its fold's head, and the fold it is in */
export const resultLine = (page: Page, id: string): Locator => page.locator(`details.rtarget > summary .rline[data-decision="${id}"]`);
export const resultLines = (page: Page): Locator => page.locator("details.rtarget > summary .rline");
export const targetOf = (page: Page, id: string): Locator => page.locator("details.rtarget", { has: page.locator(`.rline[data-decision="${id}"]`) });
/** the folds of "쟁점별 분석": one per legal question */
export const resultIssues = (page: Page): Locator => page.locator("details.legal-issue");
/** open a legal question's fold (it stays open when it is) */
export async function openIssue(issue: Locator): Promise<void> {
  if (!(await issue.evaluate((el) => (el as HTMLDetailsElement).open))) await issue.locator("> summary").click();
}
/** where the frame's bars end on the window: what is under them is not covered */
export const barsBottom = (page: Page): Promise<number> => page.evaluate(() => Math.round((document.querySelector(".workbar") ?? document.querySelector(".app-header"))?.getBoundingClientRect().bottom ?? 0));
/** the clock of the result's player, in seconds */
export async function resultClock(page: Page): Promise<number> {
  const text = await resultMedia(page).locator(".player-time").innerText();
  const m = /(\d+):(\d+(?:\.\d+)?)/.exec(text);
  if (!m) throw new Error(`no time in "${text}"`);
  return Number(m[1]) * 60 + Number(m[2]);
}

// ---------------------------------------------------------------------------------------------------------------------
// fork lab (design 46, stage 6): the Lab's screens, what is painted on them, and their parts
// ---------------------------------------------------------------------------------------------------------------------

/** the Lab's pages that need no run of their own; a run's page is opened with `finishedDemoRun` */
export const LAB_PAGES: [name: string, url: string][] = [
  ["runs", "/lab/runs"],
  ["experiments", "/lab/experiments"],
  ["experiment", "/lab/experiments/sx_seed_det_b71c"],
  ["builder", "/lab/experiments/new"],
  ["pipeline", "/lab/experiments/pipeline"],
  ["datasets", "/lab/datasets"],
  ["profiles", "/lab/profiles"],
  ["profile-new", "/lab/profiles/new"],
  ["catalog", "/lab/catalog"],
];

/** a Lab page has its data on screen (the event stream keeps the network busy, so "idle" never comes) */
export async function labReady(page: Page): Promise<void> {
  await page.locator(".lab table tbody tr, .lab .empty-state, .lab .run-block, .lab .sx-plan, .lab .editor").first().waitFor();
  await page.waitForTimeout(500);
}

export interface Paint {
  /** tag and classes of the element, and of its parent */
  at: string;
  prop: string;
  value: string;
}

/**
 * Every colour painted in the Lab that is not a grey: text, fills, borders, outlines, shadows, gradients, and the
 * strokes and fills of drawings. `allowed` lists the hue ranges (degrees) a colour may sit in; what is returned is
 * everything outside them. Pictures (img, video, canvas) are not paint of the sheet and are left out.
 */
export async function strayHues(page: Page, allowed: [from: number, to: number][]): Promise<Paint[]> {
  return page.evaluate((ranges) => {
    const found: { at: string; prop: string; value: string }[] = [];
    const seen = new Set<string>();
    const probe = document.createElement("span");
    document.body.append(probe);
    const rgba = (text: string): [number, number, number, number][] => {
      const list: [number, number, number, number][] = [];
      for (const m of text.matchAll(/rgba?\(([^)]+)\)|color\(srgb ([^)]+)\)/g)) {
        const parts = (m[1] ?? m[2]).split(/[\s,/]+/).filter(Boolean).map(Number);
        const scale = m[2] ? 255 : 1;
        list.push([parts[0] * scale, parts[1] * scale, parts[2] * scale, parts[3] === undefined ? 1 : parts[3]]);
      }
      return list;
    };
    const stray = ([r, g, b, a]: [number, number, number, number]): boolean => {
      if (a < 0.08) return false;
      const max = Math.max(r, g, b);
      const min = Math.min(r, g, b);
      // the greys of the ink carry a little blue: a spread of up to 26 of 255 is a grey
      if (max - min <= 26) return false;
      let hue = max === r ? ((g - b) / (max - min)) % 6 : max === g ? (b - r) / (max - min) + 2 : (r - g) / (max - min) + 4;
      hue = (hue * 60 + 360) % 360;
      return !ranges.some(([from, to]) => (from <= to ? hue >= from && hue <= to : hue >= from || hue <= to));
    };
    const name = (el: Element) => `${el.tagName.toLowerCase()}${typeof el.className === "string" && el.className ? `.${el.className.trim().split(/\s+/).join(".")}` : ""}`;
    const note = (el: Element, prop: string, value: string) => {
      for (const colour of rgba(value)) {
        if (!stray(colour)) continue;
        const at = `${el.parentElement ? `${name(el.parentElement)} > ` : ""}${name(el)}`;
        const key = `${at}|${prop}`;
        if (!seen.has(key)) found.push({ at, prop, value: `rgba(${colour.map((n) => Math.round(n * 100) / 100).join(", ")})` });
        seen.add(key);
      }
    };
    for (const el of document.querySelectorAll(".lab *")) {
      if (el.matches("img, video, canvas, script, style") || el.closest(".react-flow__minimap")) continue;
      const cs = getComputedStyle(el);
      if (cs.display === "none" || cs.visibility === "hidden") continue;
      const box = el.getBoundingClientRect();
      if (box.width === 0 && box.height === 0) continue;
      const ownText = [...el.childNodes].some((node) => node.nodeType === 3 && node.textContent?.trim());
      if (ownText) note(el, "color", cs.color);
      note(el, "background-color", cs.backgroundColor);
      if (cs.backgroundImage !== "none") note(el, "background-image", cs.backgroundImage);
      for (const side of ["top", "right", "bottom", "left"]) if (parseFloat(cs.getPropertyValue(`border-${side}-width`)) > 0 && cs.getPropertyValue(`border-${side}-style`) !== "none") note(el, `border-${side}-color`, cs.getPropertyValue(`border-${side}-color`));
      if (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) note(el, "outline-color", cs.outlineColor);
      if (cs.boxShadow !== "none") note(el, "box-shadow", cs.boxShadow);
      if (el instanceof SVGElement && !(el instanceof SVGSVGElement)) {
        if (cs.stroke !== "none") note(el, "stroke", cs.stroke);
        if (cs.fill !== "none") note(el, "fill", cs.fill);
      }
      if (el instanceof SVGSVGElement && el.matches(".lucide")) note(el, "color", cs.color);
      if (el.matches("input, select, textarea")) {
        probe.style.color = cs.accentColor === "auto" ? "rgb(0,0,0)" : cs.accentColor;
        note(el, "accent-color", getComputedStyle(probe).color);
      }
    }
    probe.remove();
    return found;
  }, allowed);
}

/** the hues the Lab may paint: red (a failure), amber (a person's turn, a thing to check), green (done), stamp blue (a legal ground) */
export const LAB_HUES: [number, number][] = [
  [350, 20],
  [28, 50],
  [135, 165],
  [222, 240],
];

/** what stands on a Lab page with a corner rounder than `max`, or with a shadow that is not an inner line; open popovers are left out */
export async function softShapes(page: Page, max = 4): Promise<string[]> {
  return page.evaluate((limit) => {
    const out = new Set<string>();
    for (const el of document.querySelectorAll<HTMLElement>(".lab *")) {
      if (el.closest(".pop-panel, [popover], .react-flow__minimap, .react-flow__attribution")) continue;
      const cs = getComputedStyle(el);
      if (cs.display === "none") continue;
      const box = el.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) continue;
      const name = `${el.tagName.toLowerCase()}.${String(el.className).trim().split(/\s+/).join(".")}`;
      const radius = Math.max(...["top-left", "top-right", "bottom-left", "bottom-right"].map((corner) => parseFloat(cs.getPropertyValue(`border-${corner}-radius`)) || 0));
      // a circle is a mark (a dot, a radio, a terminal of the graph), not a box with soft corners
      const circle = Math.abs(box.width - box.height) < 1.5 && box.width <= 26 && (cs.borderTopLeftRadius.endsWith("%") || radius >= box.width / 2 - 0.5);
      if (radius > limit && !circle) out.add(`${name}: radius ${radius}`);
      if (cs.boxShadow !== "none" && cs.boxShadow.split(/,(?![^(]*\))/).some((layer) => !/\binset\b/.test(layer))) out.add(`${name}: shadow ${cs.boxShadow}`);
    }
    return [...out];
  }, max);
}

/** the contrast of two colours (WCAG 2), each given as the browser computes it */
export function contrast(a: string, b: string): number {
  const lum = (text: string) => {
    const [r, g, bl] = (text.match(/[\d.]+/g) ?? []).slice(0, 3).map((n) => {
      const c = Number(n) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** a token of the Lab's theme as the colour the browser makes of it */
export async function labToken(page: Page, name: string): Promise<string> {
  return page.evaluate((token) => {
    const probe = document.createElement("span");
    probe.style.color = `var(${token})`;
    document.querySelector(".theme-lab")!.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  }, name);
}

/** one status as a Lab page shows it */
export interface ShownStatus {
  /** `st-<kind>` of the element that holds the status (`cached`, a node's own word for it, is `reused`) */
  kind: string;
  /** the drawing of the mark: the icon's name, or "ring" for the hollow mark of what has not run */
  mark: string;
  colour: string;
  words: string;
  /** which display it is: the unified part, a card of the graph, a row of the summary, a line of the legend */
  at: string;
}

/** every status a Lab page shows, wherever it is shown; the mark of a status is `.ti-st` */
export async function labStatuses(page: Page): Promise<ShownStatus[]> {
  return page.evaluate(() => {
    const out: { kind: string; mark: string; colour: string; words: string; at: string }[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(".lab .lab-status, .lab .react-flow__node .tn, .lab .tn-group, .lab .sec-row, .lab .legend-list > [class*='st-']")) {
      const st = [...el.classList].find((c) => c.startsWith("st-"));
      if (!st) continue;
      const kind = st === "st-cached" ? "reused" : st.slice(3);
      const mark = el.querySelector<HTMLElement | SVGElement>(".ti-st");
      const at = el.matches(".lab-status") ? `part ${[...el.classList].filter((c) => c !== "lab-status" && !c.startsWith("st-")).join(".")}` : el.matches(".sec-row") ? "summary row" : el.matches(".tn, .tn-group") ? "graph card" : "legend";
      if (!mark) {
        out.push({ kind, mark: "", colour: "", words: (el.textContent ?? "").trim(), at });
        continue;
      }
      const ring = mark.classList.contains("ti-idle");
      const name = ring ? "ring" : [...mark.classList].filter((c) => c.startsWith("lucide-") && !c.endsWith("-icon")).join(" ");
      const cs = getComputedStyle(mark);
      out.push({ kind, mark: name, colour: ring ? cs.borderTopColor : cs.color, words: (el.textContent ?? "").trim(), at });
    }
    return out;
  });
}

/** where a Lab page writes an amount of time or of money: the cells and lines that hold figures */
const LAB_FIGURES = ".lab td.num, .lab .sec-time, .lab .sec-word, .lab .sec-cost, .lab .tn-meta, .lab .stage-figure, .lab .nb-run, .lab .sum-kv dd, .lab .cell-note, .lab .run-block-note, .lab .tl-bar";

/** figures on a Lab page that are written in a form the one rule does not make: "46s", "700ms", "$0.000" */
export async function strayFigures(page: Page): Promise<string[]> {
  return page.evaluate((holders) => {
    const out = new Set<string>();
    for (const el of document.querySelectorAll<HTMLElement>(holders)) {
      const said = [el.textContent ?? "", el.getAttribute("aria-label") ?? "", el.getAttribute("title") ?? ""].join(" · ");
      for (const m of said.matchAll(/(?<![\w.$-])\d+(?:\.\d+)?(?:ms|s)(?![\w-])/g)) out.add(`${m[0]} in ${el.className}`);
      for (const m of said.matchAll(/\$0\.0+(?!\d)/g)) out.add(`${m[0]} in ${el.className}`);
    }
    return [...out];
  }, LAB_FIGURES);
}

/** an amount of time as the Lab writes it: seconds with the digits its size needs, minutes from a minute on */
export const LAB_TIME = /^(0초|0\.00\d초|\d\.\d{2}초|[1-5]\d\.\d초|\d+분 \d+초|\d+시간 \d+분)$/;
/** an amount of money as the Lab writes it */
export const LAB_MONEY = /^\$(0|\d+\.\d{2}|0\.\d{3}|0\.00\d{2})$/;

/** the marks of the graph that are not text, each with the ground it stands on, as the browser paints them */
export async function graphMarks(page: Page): Promise<{ name: string; mark: string; ground: string }[]> {
  return page.evaluate(() => {
    const out: { name: string; mark: string; ground: string }[] = [];
    const canvas = getComputedStyle(document.querySelector(".topo-canvas .react-flow")!).backgroundColor;
    const edge = (name: string, selector: string) => {
      const el = document.querySelector(selector);
      if (el) out.push({ name, mark: getComputedStyle(el).stroke, ground: canvas });
    };
    edge("an edge not yet taken", ".react-flow__edge-path.fe:not(.is-traversed):not(.is-active)");
    edge("an edge that was taken", ".react-flow__edge-path.fe.is-traversed:not(.is-active)");
    const solid = (colour: string) => colour !== "rgba(0, 0, 0, 0)" && colour !== "transparent";
    const groundOf = (el: Element): string => {
      for (let p: Element | null = el; p; p = p.parentElement) {
        const bg = getComputedStyle(p).backgroundColor;
        if (solid(bg)) return bg;
      }
      return canvas;
    };
    for (const kind of ["idle", "done", "cached", "running"]) {
      const dot = document.querySelector<HTMLElement>(`.tn-step-dot.st-${kind}`);
      if (!dot) continue;
      const cs = getComputedStyle(dot);
      const fill = solid(cs.backgroundColor) ? cs.backgroundColor : (cs.boxShadow.match(/rgba?\([^)]+\)/)?.[0] ?? "");
      out.push({ name: `a step mark, ${kind}`, mark: fill, ground: groundOf(dot.parentElement!) });
    }
    const card = document.querySelector<HTMLElement>(".react-flow__node .tn.st-idle");
    if (card) out.push({ name: "the edge of a card not yet run", mark: getComputedStyle(card).borderTopColor, ground: canvas });
    return out;
  });
}

/** what is marked by a stripe down one side on a Lab page: a thicker coloured border on the left or right alone, or an inner shadow pushed in from one side */
export async function sideStripes(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out = new Set<string>();
    for (const el of document.querySelectorAll<HTMLElement>(".lab *")) {
      const cs = getComputedStyle(el);
      if (cs.display === "none") continue;
      const name = `${el.tagName.toLowerCase()}.${String(el.className).trim().split(/\s+/).join(".")}`;
      const [l, r, t, b] = ["left", "right", "top", "bottom"].map((side) => (cs.getPropertyValue(`border-${side}-style`) === "none" ? 0 : parseFloat(cs.getPropertyValue(`border-${side}-width`)) || 0));
      if ((l >= 2 && l > r && l > t) || (r >= 2 && r > l && r > t)) out.add(`${name}: border ${l}/${r}px against ${t}/${b}px`);
      for (const layer of cs.boxShadow === "none" ? [] : cs.boxShadow.split(/,(?![^(]*\))/)) {
        if (!/\binset\b/.test(layer)) continue;
        const [x, y, blur] = (layer.replace(/rgba?\([^)]+\)/, "").match(/-?[\d.]+px/g) ?? []).map((n) => parseFloat(n));
        if (Math.abs(x) >= 2 && y === 0 && (blur ?? 0) === 0) out.add(`${name}: inner shadow ${layer.trim()}`);
      }
    }
    return [...out];
  });
}

/** one table of a Lab page, measured: its head, its rows, and the columns of amounts that are not set to the right */
export interface MeasuredTable {
  name: string;
  /** size, weight, colour and vertical padding of a head cell */
  head: string;
  /** vertical padding of a body cell */
  row: string;
  /** columns whose cells are all amounts but are not right-aligned with tabular figures */
  loose: string[];
  /** head cells that carry `aria-sort` */
  sorted: number;
}

export async function labTables(page: Page): Promise<MeasuredTable[]> {
  return page.evaluate(() => {
    const amount = /^[+−-]?\$?\d[\d,.]*\s?(%|초|개|건|회|px|MB|GB|KB)?$|^\d+분 \d+초$|^\d+시간 \d+분$/;
    const out: { name: string; head: string; row: string; loose: string[]; sorted: number }[] = [];
    for (const table of document.querySelectorAll<HTMLTableElement>(".lab table")) {
      const heads = [...table.querySelectorAll<HTMLTableCellElement>(":scope > thead > tr:last-child > *")];
      if (heads.length === 0 || table.getBoundingClientRect().width === 0) continue;
      const th = heads.find((cell) => cell.tagName === "TH" && (cell.textContent ?? "").trim() !== "");
      const td = table.querySelector<HTMLTableCellElement>(":scope > tbody > tr > td");
      if (!th || !td) continue;
      const hs = getComputedStyle(th);
      const ds = getComputedStyle(td);
      const rows = [...table.querySelectorAll<HTMLTableRowElement>(":scope > tbody > tr")].filter((tr) => tr.children.length === heads.length);
      const loose: string[] = [];
      heads.forEach((head, i) => {
        if (i === 0) return;
        const cells = rows.map((tr) => tr.children[i] as HTMLElement);
        // the first line of a cell is its value; a note under it is not
        const values = cells.map((cell) => {
          const first = [...cell.childNodes].find((node) => (node.textContent ?? "").trim() !== "");
          return (first?.textContent ?? "").trim();
        });
        const figures = values.filter((v) => v !== "" && v !== "—");
        if (figures.length < 2 || !figures.every((v) => amount.test(v))) return;
        const off = [head, ...cells].filter((cell) => {
          const cs = getComputedStyle(cell);
          return !(cs.textAlign === "right" || cs.textAlign === "end") || !cs.fontVariantNumeric.includes("tabular-nums");
        });
        if (off.length) loose.push(`${(head.textContent ?? "").trim()} (${off.length} cells)`);
      });
      out.push({
        name: String(table.className),
        head: [hs.fontSize, hs.fontWeight, hs.color, hs.paddingTop, hs.paddingBottom].join(" "),
        row: [ds.paddingTop, ds.paddingBottom].join(" "),
        loose,
        sorted: table.querySelectorAll("th[aria-sort]").length,
      });
    }
    return out;
  });
}
/** a run's page: the line under the run bar that goes to a section, a node, the task flow or the records from anywhere on the page */
export const jumpLine = (page: Page): Locator => page.getByRole("navigation", { name: "실행 안 이동" });
/** the node picker of that line */
export const jumpNode = (page: Page): Locator => jumpLine(page).getByRole("combobox", { name: "노드로 이동" });
