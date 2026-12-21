---
version: 1
slug: "src-service-stages-result-tsx"
primary_target: "src/service/stages/Result.tsx"
related_targets: ["src/service/result/model.ts","src/service/result/Toc.tsx","src/service/result/Summary.tsx","src/service/result/Targets.tsx","src/service/result/Media.tsx","src/service/stages/Partial.tsx","src/styles/service/result.css"]
---

# Surface brief: result (design 46, stage 5)

Mode: Read. The visitor is a person who does not know the law and has to hand a video on to someone. They arrive
when the output is made. They want three things in this order: the video and the report to take away; what the
output has in the end (above all a mosaic the analysis called legally required that is not there); and, for a
target they are asked about, why. Success is a reader who can say what was done to each target and on what
ground, who knows what changed after the first analysis and by whom, and who finds any section of the record in
one press.

Direction: 나 · 근거 붙은 모자이크 (the direction of stages 2–3, a delegated choice). Ink frame, white ruled
surfaces, corners 2–4 px, Pretendard only. A mosaic is the pixel-cell pattern and a kept target a hollow ink
outline. Stamp blue is spent on legal grounds only. Warning red is spent on a released legally required mosaic and
on errors only.

THESIS: the record of a redaction, read as a document: every target is one line (what it was first recommended →
what it is in the output, with the ground tag beside it), and the line opens to the whole judgment. Refuses the
8,000 px sheet with everything open, the stat-tile dashboard, and a summary that speaks for a plan that no longer
exists.

SHELL (1280×720 to 1920×1080): under the 48 px header and the 48 px work bar, three columns hung from the frame's
left edge and no wider than 1392 px (the width the frame gives a column to read with its side notes).
- left, a rail: the contents of the report, every section by its name, the reader's place marked (a 2 px ink rule
  and weight, `aria-current`), always in view;
- middle, the reading column: the conclusion as the title, the state as a mark with words (완료 · 검증 경고 n ·
  검증 실패) and when it finished, then the sections in the report's order;
- right, the evidence: the output picture (출력 · 원본), and under it the downloads. It stays in view while the
  column is read, so a time pressed in the script, or a target's "장면 보기", moves a picture the reader can see.
Below 1100 px one column: the picture and the downloads first, the contents as a bar that stays under the work
bar (a button that opens the list, and the name of the section being read), then the column.

THE SUMMARY IS THREE THINGS, APART (the guide's summary is written once, before the review; edits and applied
audit recommendations do not rewrite it):
1. 최종 처리 요약: counted on the screen, by rule, from the final decisions. Mosaics by where they come from
   (법적으로 필요 · 권고 · 사용자가 더함 · 감사에서 더함), kept targets, a legally required mosaic taken off or
   shortened (red: the one place on this screen that is, with the row of that target), audit recommendations
   applied and declined, the output checks.
2. 변경 내역: every decision whose final treatment is not the first recommendation, with what changed and who
   changed it (사용자 변경, the audit), and the audit findings that touched it.
3. 최초 분석 요약: the guide's sentences as written, under a line that says when they were written and that what
   changed afterwards is not in them. Its "우선 확인 사항" stays with it.
The screen never shows the first summary as the state of the output.

대상별 판단: one fold per judgment card, one line per decision inside its head, in the marks of the plan review
(the treatment mark and word, the ground tag, the recommendation struck at the end of the name when the final
treatment differs, the red shield when a legally required mosaic was taken off). Under a changed decision, one
small line: what changed and by whom. Opened: the record of the decision (최초 권고 · 최종 · 변경 · 감사), then
the judgment in full (판단 이유 · 반대 · 예외 사정 · 남는 식별 위험 · 변경 영향 · 확인 사항 · 다른 해석), the
facts it rests on, the cues, the grounds. 모두 펼치기 / 모두 접기. Two levels of disclosure at most: the fold,
then a sentence's reference marks.

쟁점별 분석 is the analyst's own record the judgments were written from: one fold per question, the question and
its answer in the head. A table longer than eight rows shows its head and "전체 보기 (n행)". 출력 검증 is never
folded.

Ranges: 1–20 decisions, 1–12 cards, 2–8 issues, 9 checks, 3–40 script rows, 1–20 grounds; names up to about 30
characters; judgment sentences 40–200 characters. States: complete, complete with a check warned, failed
verification (the report is still read; the download is not the filled action), a report stored before the guide
(no summary sections: counts only), no output file, the mock (no file to download).

Not changed: the order of the sections (the report's), any sentence of the report or the guide, the API contract,
the player and its drawing, the report HTML and PDF (backend), what a treatment, a necessity or a ground means.

FINISH: unreviewed and undocumented is unfinished; this build is handed to the main session for the finish review.
