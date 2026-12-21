---
version: 1
slug: "src-service-homepage-tsx"
primary_target: "src/service/HomePage.tsx"
related_targets: ["src/service/stages/Analyzing.tsx","src/service/stages/Rendering.tsx","src/service/stages/Paused.tsx","src/service/parts.tsx","src/shell/NotFound.tsx","src/styles/service/home.css","src/styles/service/progress.css"]
---

# Surface brief: home and the screens that wait (design 46, stage 5)

Mode: Operate. The visitor is a person who does not know the law and has to hand a video on to someone. Two moments
are covered. On the home they give the video (or take the example), or come back to a case that waits for them. On
the progress screens (영상 분석 · 법적 판단 · 감사 중 · 출력 영상 만드는 중 · 멈춤) they wait: they need to see that the run
is alive, what it has found, what this step does and what they will be asked next. Success: the upload area is the
first thing read and one action away; a case that waits for an answer is found in the list by its mark and words;
nothing on a waiting screen claims a progress it does not know.

Direction: 나 · 근거 붙은 모자이크 (delegated decision of 2026-12-19, stages 2–3 as built; `DESIGN.md` v2). Ink frame,
white ruled surfaces, corners 2–4 px, Pretendard, ink for the one primary action and for what is selected, warn
orange for what waits for the user, red for errors only. The signature (the treatment marks and the ground tags)
is for places where a treatment is shown: here that is the plan's count on the audit and render screens (the pixel
pattern and the hollow outline), and nowhere else. No picture, tag or number is invented to decorate the home.

## Home (`/`)

1. One grid, hung from the frame's left edge like every step screen (24 px, a reading column of at most 860 px and
   a 340 px column beside it, 40 px apart). Pressing 분석 시작 lands on a screen with the same two columns: nothing
   jumps sideways (the old home was a centred 1240 px column, the case screens start at 24 px).
2. Reading column, top to bottom: the title 새 작업 with one or two sentences of what the product does with the
   video; the upload area (the main thing: the largest target of the screen); the example video as a visible
   secondary button under it (only where the backend has one); the one filled action 분석 시작; then 진행 순서.
3. 진행 순서 is the work bar's seven steps in the work bar's notation (the same mark, the same names, the same
   numbers), one line of what happens in each, and the word 응답 on the four steps that can wait for the user.
   Step 1 carries the mark of the step a case stands on: the home is the upload step.
4. Side column: 최근 작업, a divided list (`.dlist`). A row: the file's name in full (it wraps, it is not cut), the
   state said with the work bar's own mark and words (회전 표시 · 주황 느낌표 원 · 멈춤 표시 · 초록 체크 · 점선 원 ·
   빨강 ×), when it was started. The title carries the number of cases that wait for an answer. No cases: one plain
   sentence, no dashed box (the dashed edge belongs to the upload area). More than eight: the rest opens in place.
5. States: nothing chosen (분석 시작 off, a note says why) · a file chosen (its card, ink-edged as a chosen thing,
   바꾸기) · the example chosen · not a video file (error, by the upload area) · uploading (real backend: the
   percentage is the browser's own count; once sent, an indeterminate bar and words) · upload refused (the server's
   words in an error box, the choice kept) · backend not answering · list loading · list failed · no example.

## The screens that wait (a case in QUEUED, ANALYZING, ANALYZING_LEGAL, PLANNING, AUDITING, RENDERING, PAUSED)

One frame for all of them, on the same two columns as the home.

1. Reading column: a title that says in a sentence what is being done now (the existing sentences; the work bar
   already names the step and the state, so no step name, no number and no state tag is repeated here), a lead of
   what this step does, then 진행 기록: every line the run has reported, newest first, each with how long after
   the start it came. Rendering adds 출력 과정 above the log: the four sub-steps the backend reports, each with a
   mark and its state in words.
2. Side column: 다음 순서 (the next step in the work bar's notation, what will be asked there, and that the window
   can be closed); 영상 분석 결과 (the four counts, on one ruled line; a sentence while there is none); from the
   audit on, 처리 계획 (how many targets get a mosaic and how many are kept, with the treatment marks); 사용자 답변;
   on rendering 출력 검증 항목.
3. Alive, not measured: the spinner beside the title, the lines arriving in the log (announced politely), the
   work bar's live mark. No percentage, no bar, no estimate of time left: the backend reports none. With reduced
   motion the spinner stands still and the words still say the run is working.
4. Paused: a 주의 notice says why it stopped and where; the one action (계속, or 상한 올리고 계속 with the cap field
   for a run that has a cost cap) is in a decision bar at the bottom, as on every screen that waits for the user.

## Not found

A page that does not exist: the frame's header, and the message with its two ways on in the padded work area,
where a missing case's message stands too.

## Constraints

No change to the API contract, the statuses, the steps, what an action sends, or when a button is enabled. The
service shows no cost (a cost-capped run of the Lab keeps its cap field: it is the only way to continue it).
`CasePage.tsx` and `ServiceLayout.tsx` are not edited: what they would need is listed in the record. Shared parts
(`ActivityFeed`, `FoundSummary`, `FactsList`) keep their props. Class names the tests read stay (`form.new-case`,
`.source-name`, `.recent-item .recent-meta`); the example button's name still contains 예시 영상; the audit's line
of 진행 순서 keeps its sentence on the real backend. Copy that is new or changed is listed in the record as a
table (now → new): a delegated decision, not the user's approval.
