---
version: 1
slug: "src-service-review-index-tsx"
primary_target: "src/service/review/index.tsx"
related_targets: ["src/service/review/Lanes.tsx","src/service/review/Judgment.tsx","src/service/review/Media.tsx","src/styles/service/review.css"]
---

# Surface brief: plan review (design 46, stage 3)

Mode: Operate. The visitor is a person who does not know the law and has to hand a video on to someone. On this
screen they look at what the analysis decided for each target, change what they disagree with, and request the
audit. Success is a plan sent to audit in which every legally required mosaic is either kept or knowingly released:
the reason, the ground and the control for the target in front of them are on the first screen, and what a change
means is said the moment it is made.

Direction: 나 · 근거 붙은 모자이크 (chosen 2026-12-19 by a delegated decision; a direction, not a signed-off
finish). Ink #15181d frame (header, work bar, decision bar), white working surfaces ruled with hairlines, corners
2–4 px, Pretendard only. A mosaic is a pixel-cell pattern and a kept target a hollow ink outline: the two differ by
form, never by hue. Stamp blue #2444c4 is spent on legal grounds and on nothing else. Warning red is spent on a
released required mosaic and on errors.

THESIS: wherever a mosaic is shown, the provision it rests on is written beside it. Refuses the page of every
judgment card open at once, the grey dashboard with one accent, and the black redaction bar.

STORY: sees which target is selected, in the picture and in its row; reads why; sees the law it rests on; keeps or
changes the treatment; reads what the change means; moves to the next target; requests the audit.

FIRST VIEWPORT (1280×720 to 1920×1080, with 5 targets and with 20): under the 48 px header and the 48 px work bar,
left the picture with its controls and the target timeline that is also the target list (filters, a scene row,
at least five rows; more rows scroll inside the list only); right the tabs 결정 · 사실 · 미답 질문, one line of the
case's judgment (it unfolds), then the selected target's judgment: 분석 권고 with its ground tag → 판단 이유 →
근거 → 처리 → 변경 영향 (once changed) → 확인 사항 → the folded sections. The decision bar with 감사 요청 is
always in view. Where the judgment starts does not depend on how many targets there are.

One list, one selection: a target on the picture, a row, a segment of its track and the links in the panel choose
the same target. The original recommendation never leaves the screen: a changed treatment shows the recommendation
struck beside the row's name and as its own line above the user's change, each with its own way back.

Keys, as in a tool for looking at video: Space plays and pauses, ← → move the clock (Shift for a tenth of a
second), ↑ ↓ move through the targets. A control that shows its focus keeps its keys; a control that was only
clicked keeps the focus, not the keys.

The clock is the left column's alone: the judgment does not redraw while the picture plays.

FORM: redacted public record with a reason code at each redaction, first of seven grounded candidates on the
author's list; seed:b63e732a2b8072ea (the roll assigned a different candidate, built as 다 in stage 1). Here the
form is the ground tag: a two-cell mark, the weight word filled (필요) or outlined (권고), then the provision
("필요 | 제17조①"), on the row, in the recommendation line, and on the picture beside each mosaic (illustrated
scene and real video alike; on a real video its place is the one the server gave for the frame).

Not changed by this surface: the API contract, what a treatment, a range or a ground means, the canvas that draws
the frame and the mosaics, the steps of review and audit, the sentences of the review guide.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
