---
version: 1
slug: "src-design-reviewscreen-tsx"
primary_target: "src/design/ReviewScreen.tsx"
related_targets: ["src/design/ResultScreen.tsx","src/design/HomeScreen.tsx"]
---

# Surface brief: plan review, result, home (design 46, stage 1 mock-ups at /design)

Mode: Operate. The visitor is a person who does not know the law and has to hand a video on to someone; success is a
reviewed plan sent to audit with every legally required mosaic either kept or knowingly released.

Three candidate looks share one layout (design 46 §5.1): a 48 px header and a 48 px work bar; left, the video and
the target timeline that is also the target list; right, the selected target's judgment in the order analysis
recommendation → reason → grounds → treatment control → what a change means (shown once a treatment is changed) →
what to check; a decision bar below.
A look changes type, colour, density and one signature move. The user chooses one at gate 1; the other two are
deleted after the user confirms.

## Direction contract

### 가 · 근거 장부 (incumbent, tidied)

THESIS: every judgment carries a serial number, and the number joins video, judgment and ground. Refuses the
all-cards-open page of today, not today's colours.
OWN-WORLD: grey ground #f2f4f5, white cards with 6–8 px corners, teal #0b5e74 for the main action, the selected
row and "legally required" (a selected control stays ink, as in today's screens), green outline keep, blue fill mosaic, amber "check", red only for a released required mosaic. Pretendard
14 px, weights 600/400.
STORY: sees which target is selected, reads why, sees the law it rests on, changes or keeps it, requests the audit.
FIRST VIEWPORT: video at the top left on the list's left edge (as wide as the window's height allows, 57% at 1440×900), five list rows under it, the judgment card on the right from
y 210, the audit button bottom right.
FORM: evidence ledger, the incumbent, kept as the control of the comparison; seed: none (unavailable) for this
candidate (not rolled).

### 나 · 근거 붙은 모자이크 (the author's first choice)

THESIS: wherever a mosaic is shown, the provision it rests on is written beside it. Refuses the grey dashboard with
one accent, and the black redaction bar.
OWN-WORLD: ink #15181d shell (header, work bar, decision bar), white working surfaces ruled with hairlines, corners
2–4 px. A mosaic is a pixel-cell pattern, a kept target a hollow ink outline; stamp blue #2444c4 is spent on legal
grounds only. The mark: a two-cell tag, weight word filled or outlined, then the provision ("필요 | 제17조①"). Pretendard
15 px, weights 800/600/400.
STORY: sees at a glance that each mosaic has a named ground, opens one, reads the reason, decides.
FIRST VIEWPORT: as 가; the tag sits on each list row, on the picture beside each mosaic, and in the judgment's
recommendation line.
FORM: redacted public record with a reason code at each redaction, first of seven grounded candidates on the
author's list; seed:b63e732a2b8072ea (the roll assigned a different candidate, built as 다).

### 다 · 밀착 인화지 (assigned by the roll)

THESIS: each target is a strip of its own stills in time order, treated as it will be in the output; what is done
is seen before it is read. Refuses the abstract bar on a track.
OWN-WORLD: the whole left column is a film-black sheet #101011, the judgment a white page, corners 2 px. Marker
yellow #f5c518 marks the selection and nothing else. Pretendard 14 px, tabular numerals on the sheet's edges.
STORY: scans the strips, spots the frame that looks wrong, selects it, reads the judgment on the white page.
FIRST VIEWPORT: as 가, with rows 40 px high (32 px in a short window) of 8–17 cells each: a cell
holds a still where the target is on screen for at least half of it, and stays empty elsewhere; a thin line under the
stills gives the exact range, and every still of a released required mosaic is framed in red.
FORM: photographic contact sheet, sixth of the seven grounded candidates, assigned index 6 by concept-seed;
seed:b63e732a2b8072ea.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
