import { expect, test, type Page } from "@playwright/test";

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

async function startSample(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).click();
  await page.getByRole("button", { name: "분석 시작" }).click();
  await expect(page).toHaveURL(/\/cases\//);
  await expect(page.getByRole("heading", { name: /같은 사람인가요/ })).toBeVisible({ timeout: 60_000 });
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await expect(page.getByRole("heading", { name: /판단에 필요한 사실/ })).toBeVisible({ timeout: 60_000 });
}

test("the upload screen takes the video and nothing else", async ({ page }) => {
  await page.goto("/");
  const form = page.locator("form.new-case");
  // no memo to write and no way of analysing to choose: a video (or the example video) and the notice to confirm
  await expect(form.locator("textarea")).toHaveCount(0);
  await expect(form.locator('input[type="radio"]')).toHaveCount(0);
  await expect(form.locator('input[type="text"], select')).toHaveCount(0);
  await expect(form).not.toContainText(/메모|익명|장면 분석 방식|이 서버에서만/);
  await expect(form.locator('input[type="file"]')).toHaveCount(1);
  await expect(form.getByRole("button", { name: /예시 영상/ })).toBeVisible();
  await expect(form.getByRole("button", { name: "분석 시작" })).toBeDisabled();

  // the video alone starts a case, and what is sent describes the file only
  await form.locator('input[type="file"]').setInputFiles({ name: "clip.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") });
  await expect(form.locator(".source-name")).toHaveText("clip.mp4");
  await expect(form.getByRole("checkbox")).toHaveCount(0); // nothing to tick: the video is the whole input
  const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/cases"), form.getByRole("button", { name: "분석 시작" }).click()]);
  const body = sent.postDataJSON() as Record<string, unknown>;
  expect(body).toMatchObject({ filename: "clip.mp4", sample: false });
  expect(Object.keys(body).filter((key) => !["filename", "sizeBytes", "durationSec", "width", "height", "sample"].includes(key))).toEqual([]);
  await expect(page).toHaveURL(/\/cases\//);

  // the case knows nothing the user did not give or answer: no memo, no mode, and nothing read off the video is a fact
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  await expect(page.getByRole("heading", { name: /같은 사람인가요/ })).toBeVisible({ timeout: 60_000 });
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await expect(page.getByRole("heading", { name: /판단에 필요한 사실/ })).toBeVisible({ timeout: 60_000 });
  const detail = (await (await page.request.get(`/api/cases/${id}`)).json()) as { facts: unknown[]; targets: { kind: string }[] } & Record<string, unknown>;
  expect(detail).not.toHaveProperty("memo");
  expect(detail).not.toHaveProperty("mode");
  expect(detail.facts).toEqual([]); // a fact is an answer, and nothing has been answered yet
  expect(detail.targets.map((t) => t.kind)).not.toContain("metadata");
  // nothing stated the purpose, so the run still asks where the video will be published
  await expect(page.locator(".qcard", { hasText: "어디에 공개할 예정인가요" })).toBeVisible();
  await expect(page.locator(".stage-side .facts")).toHaveCount(0);
});

test("uploader goes from the sample video to a verified output", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();

  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
  // redaction strength is not a user control
  await expect(page.getByLabel(/강도/)).toHaveCount(0);

  // something on screen is kept or covered with a mosaic: there is no other treatment to choose, anywhere on the screen
  const methods = (id: string) => page.locator(`input[name="method-${id}"]`).evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value));
  for (const id of ["D-1", "D-2", "D-3", "D-4", "D-5"]) expect(await methods(id)).toEqual(["keep", "mosaic"]);
  await expect(page.getByRole("radiogroup", { name: "D-1 처리 방식" }).locator("label")).toHaveText(["유지", "모자이크"]);
  await expect(page.locator(".review")).not.toContainText(/흐림|가림|대안/);

  // only what is on screen is decided: the file's own tags are not a target, so nothing is "removed" from the file
  await expect(page.locator(".dcard")).toHaveCount(5);
  await expect(page.locator('.dcard input[type="radio"][value="remove"]')).toHaveCount(0);
  await expect(page.locator(".review")).not.toContainText(/촬영 위치|파일 정보|삭제/);
  // every decision has its row on the timeline (the scene row comes first)
  await expect(page.locator(".dtl .dtl-row")).toHaveCount(6);
  await page.getByRole("button", { name: "감사 요청" }).click();

  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  const cards = await page.locator(".fcard").all();
  expect(cards.length).toBeGreaterThan(0);
  for (const card of cards) await card.getByText("권고 적용").click();
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();

  await expect(page.getByRole("heading", { name: /원본과 같은 영상/ })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("table").first()).toContainText("프레임 수");
  // the checks are listed as the report has them, all passed; none is about tags taken out of the file
  const verification = page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) });
  await expect(verification.locator("tbody tr")).toHaveCount(9);
  await expect(verification.locator(".verdict-fail")).toHaveCount(0);
  await expect(verification).not.toContainText("위치 메타데이터");
  // every row of the script is a moment of the video that can be jumped to
  const script = page.locator("table.script tbody tr");
  await expect(script.first()).toBeVisible();
  expect(await script.locator("td:first-child button").count()).toBe(await script.count());
  await expect(page.locator(".result")).not.toContainText(/흐림|가림|촬영 위치|파일 전체|삭제/);
  await expect(page.getByRole("link", { name: /보고서 JSON/ })).toBeVisible();

  // the legal analysis reaches the user, one question at a time, with its answer and what rests on it
  const issues = page.locator("section", { has: page.getByRole("heading", { name: "쟁점별 분석" }) });
  await expect(issues.locator(".legal-issue")).toHaveCount(5);
  const portrait = issues.locator(".legal-issue", { hasText: "인터뷰 대상의 얼굴을 그대로 둘 근거가 있는가" });
  await expect(portrait.locator(".legal-issue-answer")).toHaveText("아니다");
  // laid out as a line of text, not squeezed into a narrow column by a same-named rule elsewhere (the Lab's .issue did
  // that: one character a line, the question hundreds of pixels tall)
  expect((await portrait.locator(".legal-issue-question").boundingBox())?.height ?? Infinity).toBeLessThan(60);
  await expect(portrait.locator(".legal-issue-meta")).toContainText("공개까지 동의"); // the answered fact it rests on
  // a precedent the analysis set apart is marked so, not shown as if it supported the conclusion
  const precedent = portrait.locator(".citation", { hasText: "대법원 2021다219116" });
  await expect(precedent.locator(".use-tag")).toHaveText("구별");
  await expect(portrait.locator(".citation", { hasText: "제15조제1항제1호" }).locator(".use-tag")).toHaveText("뒷받침");
  // and the merged list says, per document, where and how it was used
  const merged = page.locator(".result-col", { has: page.getByRole("heading", { name: "인용한 근거" }) });
  await expect(merged.locator(".citation", { hasText: "대법원 2021다219116" })).toContainText("쓰인 곳 A-4 구별");
});

test("keeping a target against its requirement is caught by the audit", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  const nameTag = page.locator(".dcard", { has: page.locator('input[name="method-D-2"]') });
  await page.locator('input[name="method-D-2"][value="keep"]').check();
  await expect(nameTag.locator(".dcard-warning")).toBeVisible();
  await page.getByRole("button", { name: "감사 요청" }).click();

  // the finding names the requirement and shows the scene; applying it covers the name tag again
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  const finding = page.locator(".fcard", { hasText: "REQ-2가 충족되지 않습니다" });
  await expect(finding).toHaveCount(1);
  await expect(finding.locator(".fcard-frame")).toHaveCount(1);
  for (const card of await page.locator(".fcard").all()) await card.getByText("권고 적용").click();
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await expect(page.getByRole("heading", { name: /원본과 같은 영상/ })).toBeVisible({ timeout: 60_000 });
  const row = page.locator("table.script tbody tr", { hasText: "명찰" });
  await expect(row.locator("td").nth(3)).toHaveText("모자이크 (사각형)");
  await expect(page.locator(".history")).toContainText("감사 F-REQ-2 적용");
});

test("a text read in more than one way shows every value and when, under its decision", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  // the name tag (text-1, decision D-2) was read two ways: one target, one decision, every stretch listed in time
  // order; two distinct values, the first read again later in a stretch of its own
  const nameTag = page.locator(".dcard", { has: page.locator('input[name="method-D-2"]') });
  await expect(nameTag).toContainText("읽힌 값 2개");
  await expect(nameTag.locator(".value-list li")).toHaveText([
    "“김○○ 바리스타” 00:05.0–00:30.5 · 18번 읽음",
    "“김○○ 바리스다” 00:31.0–00:38.0 · 4번 읽음",
    "“김○○ 바리스타” 00:52.0–00:55.0 · 5번 읽음",
  ]);
  // a text read one way has no list
  const sign = page.locator(".dcard", { has: page.locator('input[name="method-D-5"]') });
  await expect(sign.locator(".value-list")).toHaveCount(0);
});

test("a late answer in review re-evaluates only the dependent decision", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="later"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  // without the consent answer the interviewee's face is covered conservatively
  await expect(page.locator('input[name="method-D-4"][value="mosaic"]')).toBeChecked();
  await page.getByRole("tab", { name: /미답 질문/ }).click();
  await page.locator('input[name="deferred-Q2"][value="yes"]').check();
  await page.getByRole("button", { name: "답하고 다시 평가" }).click();
  await expect(page.getByRole("status")).toContainText("D-4", { timeout: 30_000 });
  await page.getByRole("tab", { name: /결정/ }).click();
  await expect(page.locator('input[name="method-D-4"][value="keep"]')).toBeChecked();
});

test("the facts in review are the answers, and correcting one is answering its question again", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="unknown"]').check();
  await page.locator('input[name="q-Q3"][value="later"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  const stored = async () => (await (await page.request.get(`/api/cases/${id}`)).json()) as { facts: Record<string, string>[]; questions: { id: string; status: string; answer?: string }[] };

  // one fact for each answered question ("모름" is an answer, a question put off is not), each naming its question
  expect((await stored()).facts).toEqual([
    { key: "purpose.publication_scope", label: "공개 범위", value: "public", valueLabel: "불특정 다수에게 공개", questionId: "Q1" },
    { key: "person-2.publication_consent", label: "person-2 공개 동의", value: "unknown", valueLabel: "모름", questionId: "Q2" },
  ]);
  // consent is not known ("모름"), so the interviewee's face is covered conservatively
  await expect(page.locator('input[name="method-D-4"][value="mosaic"]')).toBeChecked();
  await page.getByRole("tab", { name: /사실/ }).click();
  const facts = page.locator(".facts-editor .fact");
  await expect(facts).toHaveCount(2);
  await expect(facts.locator(".fact-label")).toHaveText(["공개 범위", "person-2 공개 동의"]);
  await expect(facts.locator(".tag")).toHaveText(["Q1 답변", "Q2 답변"]);
  await expect(page.locator(".facts-editor")).not.toContainText(/추론|장면 설명|촬영 장소|아동/); // nothing read off the video
  // the choices are the question's own, with "모름"
  expect(await facts.nth(1).locator("option").allTextContents()).toEqual([...(await page.request.get(`/api/cases/${id}`).then((r) => r.json())).questions[1].options.map((o: { label: string }) => o.label), "모름"]);

  // the interviewee did consent after all: the answer is corrected on Q2, and only what depends on it changes
  const [sent] = await Promise.all([
    page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === `/api/cases/${id}/answers`),
    facts.nth(1).locator("select").selectOption("yes"),
  ]);
  expect(sent.postDataJSON()).toEqual({ answers: [{ questionId: "Q2", value: "yes" }] });
  await expect(page.getByRole("status")).toContainText("D-4", { timeout: 30_000 });
  const after = await stored();
  expect(after.questions.find((q) => q.id === "Q2")).toMatchObject({ status: "answered", answer: "yes" });
  expect(after.facts.map((f) => [f.key, f.value, f.questionId])).toEqual([
    ["purpose.publication_scope", "public", "Q1"],
    ["person-2.publication_consent", "yes", "Q2"],
  ]);
  await page.getByRole("tab", { name: /결정/ }).click();
  await expect(page.locator('input[name="method-D-4"][value="keep"]')).toBeChecked();

  // the same answer again changes nothing and is refused; there is no other way to write a fact
  expect((await page.request.post(`/api/cases/${id}/answers`, { data: { answers: [{ questionId: "Q2", value: "yes" }] } })).status()).toBe(409);
  expect((await page.request.post(`/api/cases/${id}/facts`, { data: { key: "person-2.publication_consent", value: "no" } })).ok()).toBe(false);
});

/** the case page with the server's answer changed on the way: for states the mock never reaches on its own */
async function openCaseAs(page: Page, change: (detail: Record<string, any>) => void): Promise<string> {
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  const detail = await (await page.request.get(`/api/cases/${id}`)).json();
  change(detail);
  await page.route(`**/api/cases/${id}`, (route) => route.fulfill({ json: detail }));
  await page.reload();
  return id;
}

test("a run that covered only part of the pipeline says so and points to the Lab", async ({ page }) => {
  await startSample(page);
  const id = await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "legal_analyst", report: null }));
  await expect(page.getByRole("heading", { name: "요청한 구간까지만 실행한 실험용 실행입니다" })).toBeVisible();
  await expect(page.locator(".stage-lead")).toContainText("법적 판단까지 실행하고 마쳤습니다");
  await expect(page.getByRole("link", { name: "실험실에서 이 실행 보기" })).toHaveAttribute("href", `/lab/runs/${id}`);
  // the steps it ran are done, the rest were never reached, and nothing claims a result
  await expect(page.locator(".step.is-done")).toHaveText([/업로드/, /영상 분석/, /대상 확인/, /법적 판단/]);
  await expect(page.locator(".step.is-current")).toHaveCount(0);
  await expect(page.locator(".case-head .eyebrow")).toHaveText("일부 구간만 실행");
  await expect(page.locator(".result")).toHaveCount(0);
});

test("a case stored with values that no longer exist is shown as stored, without them as a choice", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="later"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // a case stored when the file's own tags were a target and a memo came with the upload: a target of a kind,
  // a decision of a scope and a method, and a fact that is not the answer to a question
  const asStoredThen = (detail: Record<string, any>) => {
    Object.assign(detail, { memo: "예전 메모", mode: "anonymized_upload" });
    detail.targets.push({ id: "meta-location", kind: "metadata", label: "촬영 위치 정보", detail: "파일에 좌표가 기록되어 있음", ranges: [], cues: [], tracks: [], personal: true });
    detail.facts.push({ key: "purpose.goal.old", label: "예전 사실", value: "x", valueLabel: "메모에 적힌 값", provenance: "declared", source: "상황 메모", editable: false });
    detail.plan.decisions.push({ ...detail.plan.decisions[0], id: "D-9", targetId: "meta-location", targetLabel: "촬영 위치 정보", scope: "metadata", method: "remove", shape: undefined, ranges: [], satisfies: [] });
  };
  await openCaseAs(page, (detail) => {
    detail.plan.decisions.find((d: { id: string }) => d.id === "D-1").method = "blur";
    asStoredThen(detail);
  });
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible();
  const card = page.locator(".dcard", { has: page.locator('input[name="method-D-1"]') });
  await expect(card.locator('input[name="method-D-1"]')).toHaveCount(2);
  await expect(card.locator('input[name="method-D-1"]:checked')).toHaveCount(0);
  await expect(card).toContainText("저장된 처리 방식 ‘blur’");
  // the stored decision is still drawn as covered: the preview never shows it as the bare picture
  await expect(page.locator(".player-frame .scene .ov-mosaic")).not.toHaveCount(0);

  // the old decision is listed like any other, with the choices there are now and its stored word as it is
  const old = page.locator(".dcard", { has: page.locator('input[name="method-D-9"]') });
  await expect(old).toContainText("촬영 위치 정보");
  expect(await old.locator('input[name="method-D-9"]').evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value))).toEqual(["keep", "mosaic"]);
  await expect(old.locator('input[name="method-D-9"]:checked')).toHaveCount(0);
  await expect(old).toContainText("저장된 처리 방식 ‘remove’");
  await expect(page.locator(".dtl .dtl-row", { hasText: "D-9" })).toHaveCount(1);
  await page.getByRole("tab", { name: /사실/ }).click();
  // an old fact that answers no question is shown with the note it was stored with, and cannot be changed here
  const oldFact = page.locator(".facts-editor .fact", { hasText: "예전 사실" });
  await expect(oldFact.locator(".tag")).toHaveText("상황 메모");
  await expect(oldFact).toContainText("메모에 적힌 값");
  await expect(oldFact.locator("select")).toHaveCount(0);

  // the same case as a finished one: its report reads as it was written, the row about the file among the others
  await openCaseAs(page, (detail) => {
    asStoredThen(detail);
    Object.assign(detail, {
      status: "COMPLETED",
      report: {
        finishedAt: new Date().toISOString(),
        elapsedSec: 61,
        costUsd: 0.21,
        output: { filename: "카페_인터뷰.privframe.mov", sizeBytes: 43_934_720, codec: "HEVC Main 10", droppedTags: ["com.apple.quicktime.location.ISO6709"] },
        verification: [{ check: "위치 메타데이터 삭제", original: "태그 1개", output: "남은 태그 없음", verdict: "pass" }],
        script: [
          { start: 5, end: 38, scene: "인터뷰", target: "person-3 얼굴", treatment: "모자이크 (타원)", basis: "REQ-1" },
          { start: 0, end: 72, scene: "파일 전체", target: "촬영 위치 정보", treatment: "삭제", basis: "REQ-5" },
        ],
        history: [],
        notices: ["원본 파일의 촬영 위치 메타데이터는 계획에 따라 출력 파일에서 삭제했습니다."],
        citations: [],
      },
    });
  });
  await expect(page.getByRole("heading", { name: /원본과 같은 영상/ })).toBeVisible();
  await expect(page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) }).locator("tbody tr")).toHaveText([/위치 메타데이터 삭제.*통과/]);
  const fileRow = page.locator("table.script tbody tr", { hasText: "촬영 위치 정보" });
  await expect(fileRow.locator("td")).toHaveText([/00:00\.0–01:12\.0/, "파일 전체", "촬영 위치 정보", "삭제", "REQ-5"]);
  await expect(page.locator(".notices")).toContainText("출력 파일에서 삭제했습니다");
  expect(errors).toEqual([]);
});

test("a verification warning completes the case in amber, and a check the profile turned off is said above the table", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await page.getByRole("button", { name: "감사 요청" }).click({ timeout: 60_000 });
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  for (const card of await page.locator(".fcard").all()) await card.getByText("권고 적용").click();
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await expect(page.getByRole("heading", { name: /원본과 같은 영상/ })).toBeVisible({ timeout: 60_000 });

  // design 41: a local defect left after one more render is a warning, and the exposure check is off in the demo profile
  await openCaseAs(page, (detail) => {
    Object.assign(detail, { status: "COMPLETED", warnings: ["처리 영역 밖 PSNR-Y / SSIM"] });
    for (const row of detail.report.verification) {
      if (row.check === "처리 영역 밖 PSNR-Y / SSIM") Object.assign(row, { verdict: "warn", note: "기준 미달 1프레임 (346) · 훼손 면적 최대 0.18%" });
      if (row.check.startsWith("모자이크한 대상의 노출")) Object.assign(row, { verdict: "info", output: "실시 안 함 (이 설정에서 끔)", note: undefined });
    }
  });
  const summary = page.locator(".result-summary");
  await expect(summary.locator(".eyebrow")).toHaveText("완료 · 검증 경고 1");
  await expect(summary.locator(".eyebrow")).toHaveClass(/is-warned/);
  await expect(page.getByRole("heading", { name: /원본과 같은 영상/ })).toBeVisible();
  await expect(page.locator(".result .error-state")).toHaveCount(0); // no failure banner
  const verification = page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) });
  const quality = verification.locator("tbody tr", { hasText: "처리 영역 밖 PSNR-Y / SSIM" });
  await expect(quality).toHaveClass(/is-warned/);
  await expect(quality.locator(".verdict-warn")).toHaveText("경고");
  await expect(verification.locator(".verdict-fail")).toHaveCount(0);
  await expect(verification).toContainText("가린 대상을 다시 찾는 검사를 하지 않았습니다");
  await expect(verification.locator("tbody tr", { hasText: "모자이크한 대상의 노출" }).locator(".verdict-info")).toHaveText("참고");
});
