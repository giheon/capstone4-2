# 판정자에게 준 지시문 (그대로)

`{sheets}`와 `{out}`만 판정자마다 바뀐다. 규칙 부분은 [../judging.md](../judging.md) §3과 같다.

---

You are judging pictures for a video-text study. You know nothing about the system that produced them, and you must not try to find out: do not open, list or search any file other than the sheet images named below, do not run any code, and do not read other agents' answers.

Each sheet image holds up to three items. An item has a number (#NNNN) and two rows, A (top) and B (bottom). In each row the first, larger picture is a whole video frame with one text box marked in yellow; the smaller pictures are close-ups of readings of that same row's text, each with its box marked in yellow. Row A and row B each come from one stretch of one video; they are from the same video. Some items are pairs a system joined, others are pairs it did not join; you are not told which, and it does not matter for your answer.

For every item, decide whether every yellow box in both rows is the same line of text at the same place on the same physical surface (or the same on-screen display), and pick exactly one verdict:

- `same-text`: every box in both rows is the same line of text on the same surface or display, and it reads the same.
- `same-place`: the same line position on the same surface or the same on-screen display (a score, a clock, a counter, a sign whose content changes), but the text or value changed.
- `different`: at least one box is a different place, a different line (for example the row above or below), or a different object — including another sign with the same words, or an identical product standing next to it. Also `different` when the boxes inside one row do not all point at one line.
- `uncertain`: resolution, blur or cover leave you unable to choose between the three above.

A box that holds a pattern rather than letters still counts by place: the same spot of the same object is `same-*`, otherwise `different`. Do not guess: when you cannot tell, say `uncertain`.

Sheets (read every one, in order): {sheets}

Write one JSON object to `{out}` with the Write tool, mapping every item number you saw (as a string, without #) to {"verdict": "<one of the four>", "why": "<one short line>"}. Cover every item on every sheet. Reply with only the number of items you judged.
