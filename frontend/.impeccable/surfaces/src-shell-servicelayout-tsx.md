---
version: 1
slug: "src-shell-servicelayout-tsx"
primary_target: "src/shell/ServiceLayout.tsx"
related_targets: []
---

# Surface brief: service shell and foundations (design 46, stage 2)

Mode: Operate. The visitor is a person who does not know the law and has to hand a video on to someone. The shell
is what stays the same on every screen of a case: where they are among the seven steps, which video this is, and
what is waiting for them. Success for the shell is that it takes two rows and never more, and that the work of the
step starts right under it.

Direction: 나 · 근거 붙은 모자이크 (chosen 2026-12-19 by a delegated decision; a direction, not a signed-off
finish). Ink #15181d frame (header, work bar, decision bar), white working surfaces ruled with hairlines, corners
2–4 px, Pretendard only. A mosaic is a pixel-cell pattern and a kept target a hollow ink outline: the two differ by
form, never by hue. Stamp blue #2444c4 is spent on legal grounds and on nothing else. Warning red is spent on a
released required mosaic and on errors.

FORM: redacted public record with a reason code at each redaction, first of seven grounded candidates on the
author's list; seed:b63e732a2b8072ea (the roll assigned a different candidate, built as 다 in stage 1). On the
shell the form shows as restraint: the frame is a familiar ink app bar, and the record's marks (pixel cells, hollow
outlines, ground tags) are kept for the working surface under it.

## What is built

1. Tokens (src/styles/tokens.css). `.theme-service` takes the direction's values. New: spacing steps 4 · 8 · 12 ·
   16 · 20 · 24 · 32 · 40 · 48 (`--s-*`), type roles (`--fs-ui`, `--fs-body`, `--fs-title` …), line heights,
   layers (`--z-*`), durations, control heights, the frame's colours (`--frame-*`), the ground hue (`--ground`),
   the mosaic pattern (`--mosaic-fill`). The names the video canvas reads (`--m-keep`, `--m-mosaic`, `--err`,
   `--font-sans`) keep their names. `.theme-lab` is not changed (stage 6).
2. Header, 48 px, ink: brand, 서비스 · 실험실, mock badge, 새 작업.
3. Work bar, 48 px, ink, sticky under the header, on every screen of a case. Three parts on a grid
   (`minmax(120px, 1fr) auto minmax(max-content, 1fr)`), so the steps stand in the middle and keep their place from
   step to step. Left, two lines: the file name; under it the state (a mark and its words, never cut) and the
   video's specifications (whole items only: the ones that do not fit are not shown). Middle: the seven steps on
   one line, each with a mark and its name; what a step says (응답 필요, 멈춤, 실패, 필요 없음) hangs under its
   name without taking room. Right: 멈춤 (while a real run is going), 구간 실험 (an experiment's case), 실험실에서
   보기, the live mark (not shown once the case has ended). The thumbnail of the old header is not carried over:
   the file name identifies the case, and the picture is on the screens that need it.
4. Standard parts, one of each, CSS classes on tokens: 버튼 `.btn`, 꼬리표 `.tag`, 알림 상자 `.notice` (one
   kind × tones), 선택 카드 `.choice` (one radio), 구분 목록 `.dlist`, 키–값 목록 `.kv`, 결정 바
   `.decide-bar`, 탭 `.tabs` (keyboard), 표 `.table`. A specimen page at /design/parts shows each with its states.
   Screens move onto them in their own stages (3–5); stage 2 defines them.
5. Two leaks closed (`lab.css` rules for `.stage` / `.stage-title` reaching service screens; `.run-block` defined
   twice) and a check that fails when a class is defined unscoped in two style files.

## States

Work bar, each state told by a mark and by words: running (current step filled, spinner in the state), waiting
for the user (warning-colour alert mark, the step's mark filled in the warning colour, the step says 응답 필요),
paused (pause sign in the state and in the step's mark, 멈춤), completed (a green check, all steps checked),
a partial run (a dashed circle, steps up to the last one done, 일부 구간만 실행), failed (a red cross and red
words in the state; the step it failed in carries a red cross and 실패, and the case stands on that step),
identity step not needed (a dash in the outline, 필요 없음). A long file name is cut with an ellipsis and the
steps do not move; with every way out shown at once the steps move over and nothing is cut.
Narrow (the bar 1159 px or less inside its padding, so a 1280 px window still shows the seven steps and a 1024 px
one folds them): the steps fold to "5 / 7 계획 검토 · 응답 필요". Phone (720 px or less): the specifications, the
state's added words and the side links' words go, the mock badge says 모의, a link keeps a 32 px target; nothing
overflows sideways.
Wide: the frame runs edge to edge; the work hangs from the frame's left edge up to 1920 px (`--page-max`), and a
column to read with its side notes stops at 1392 px.
Loading and not-found: no work bar (there is no case to name), the message sits in the padded work area.

## Interaction

Nothing new. Links and buttons keep their targets and names (구간 실험, 실험실에서 보기, 새 작업, 멈춤). Focus
rings are white on the ink frame and ink on white surfaces. A link inside a sentence is underlined: with an ink
accent, colour no longer tells a link from text.

## Constraints

No change to the API contract, the steps' order, the texts of the steps and statuses, or the video's time axis and
canvas drawing. Class names the tests read (`.stepper`, `.step`, `.is-done`, `.is-current`, `.stage`) stay; the
one that names a kicker (`.case-head .eyebrow`) becomes `.workbar .case-status`, recorded in the mapping table of
the design document. Looks 가 and 다 at /design stand on a snapshot of the tokens as they were before this stage.
