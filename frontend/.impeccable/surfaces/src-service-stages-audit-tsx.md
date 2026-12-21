---
version: 1
slug: "src-service-stages-audit-tsx"
primary_target: "src/service/stages/Audit.tsx"
related_targets: ["src/styles/service/audit.css"]
---

# Surface brief: audit confirmation (design 46, stage 4)

Mode: Operate. The visitor is the same person as on the plan review: someone who does not know the law and has to
hand a video on. They have just asked for the audit. On this screen they read what the audit found in the plan
they sent, decide for each finding whether its recommendation is applied or refused (a refusal needs a reason and
is recorded as a risk taken), and go on to the output video. Success is a set of decisions made knowingly: for
each finding the conclusion, the target it is about, the ground and the recommendation are read before the choice,
and what goes on with the one action (how many applied, how many refused, whether a legally required mosaic is
still off) is said beside that action.

Direction: 나 · 근거 붙은 모자이크, as built in stages 2–3 (DESIGN.md v2). The audit reads as the step after the
plan review of the same product: the same frame, the same marks for a treatment (픽셀 무늬 · 빈 테두리 · 빨강 방패),
the same ground tag and ground stamps, the same decision bar.

What stays (familiar layout, plan §2.3 "구조 적절. 부품만 표준으로"): a column to read with the findings in the
audit's order, each finding with the scene beside it; a side list of the requirements and whether each is met.
The order inside a finding stays: severity → the conclusion in one sentence → the ground → the recommendation →
the choice.

What changes:
- Findings are rows of one ruled list (구분 목록), not boxed cards. A finding's labelled lines (대상 · 근거 · 권고 ·
  결정) share one label column, as the judgment's lines do on the review.
- Severity is a word with a mark that counts (three bars · two · one) and a weight (filled · outlined · quiet),
  all ink. Red is not spent on severity.
- The target line is new: the decision the finding is about, drawn with the review's own marks (id, name,
  treatment mark, what the analysis recommended struck through when the review changed it, ground tag). A legally
  required mosaic the review took off is the red shield here too: the one red a finding can carry.
- The decision bar is the standard part, edge to edge at the bottom: what was chosen so far and what is still
  open, the red chip while a legally required mosaic would still be off when going on, the way back to the plan,
  and the one filled action.
- A requirement that a finding is about links to that finding.

States: one finding (the real backend's usual case), three to five (the example), twelve (synthetic), none
(defensive: both backends skip the screen then), a long finding text, a refusal without its reason yet, a failed
submission, the request being sent, the second audit after going back to the plan (no way back offered), a
legally required mosaic released / shortened in the review.

Not changed by this surface: the procedure (choose for every finding → one submission; back to the plan when
offered), the API calls and their payloads, what a finding, a severity or a requirement means, the sentences the
audit wrote, the still that shows the scene.

Sizes: 1280×720 to 1920×1080 are the measure; at 390 px nothing spills and nothing is cut.

FINISH: unreviewed and undocumented is unfinished; this build ends with the tests, the looks at every state, the
record (46-records/stage4-audit.md) and the items for DESIGN.md.
