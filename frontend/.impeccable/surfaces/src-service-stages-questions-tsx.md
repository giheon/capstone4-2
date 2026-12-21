---
version: 1
slug: "src-service-stages-questions-tsx"
primary_target: "src/service/stages/Questions.tsx"
related_targets: ["src/service/stages/Identity.tsx","src/styles/service/answers.css"]
---

# Surface brief: the two screens where the user answers (design 46, stage 4)

Mode: Operate. The visitor is a person who does not know the law and has to hand a video on to someone. The
analysis has stopped because the video cannot tell it something: whether two appearances are one person (대상 확인),
and the facts a judgment turns on, such as where the video will be shown and who agreed to it (질문). Success is an
answer the person understands the weight of: what is asked, why, what each answer leads to, and that "모름" and
"나중에 답하기" are honest answers with a stated consequence. Nothing is confirmed by mistake: the one filled action
appears only when there is an answer to send.

Direction: 나 · 근거 붙은 모자이크 (delegated decision of 2026-12-19; a direction, not a signed-off finish). The
frame, the tokens and the nine standard parts are given (DESIGN.md v2). These two screens add no colour, no
typeface and no new part: they are built from 선택 카드, 구분 목록, 꼬리표, 알림 상자(오류) and 결정 바, and read as the
same product as the plan review (ink frame, white ruled surface, a head with its number, labels as nouns in one
column, the ink decision bar with the one white action).

Assumptions (the user is away; marked as assumptions, listed in the stage record as delegated decisions):
- The layout stays the familiar one: a column to answer in, side notes beside it, the decision bar under both.
- The procedure does not change: one identity question at a time; every question of a round on one screen, sent
  together; an unanswered question is sent as "나중에".
- Copy changes follow docs/history/design/46-records/stage4-copy.md. No new legal content is written.

FIRST VIEWPORT (1280×720 to 1920×1080):
- 대상 확인: the question as the title, one paragraph of what is uncertain, the two stills side by side with what
  each is, the three choices in one row under them (each says what choosing it does), the decision bar with what is
  chosen and 확인하고 계속 (off until a choice is made). All of it without scrolling at 1280×720. Side notes: what
  was found in the video, the progress record.
- 질문: the title with the number of facts asked, the lead, the first question whole (its number and short name,
  the sentence, the choices beside the related still, the quiet choices 모름 · 나중에 답하기 with what each leads to,
  and the reason it is asked). Side notes that stay in view: 답변 현황 (every question with its answer so far; a
  press goes to it), 앞서 답한 사실, 묻지 않은 질문. The decision bar: 답변 N / M and the action.

STATES: nothing to confirm; one question; six questions; a question asked of several people (one row and one
answer each, with the person in the frame); a question with no related still; a very long sentence and long
choices; "기타" with a typed answer; the people check with the people not asked; a second round with the facts
answered before; questions not asked and why; nothing answered (the action is the outlined 모두 나중에 답하기); some
answered; all answered; sending; an error from the server.

Not changed by this surface: the API contract, what an answer means, what is sent (every pending question, the
unanswered ones as "later"), the stills and how targets are outlined on them, the steps of the service.

FORM: the ground-annotated public record of the direction. Here its trace is small on purpose: the citations of a
question's reason carry the stamp-blue authority tags, and nothing else on these screens is blue.

FINISH: unreviewed and undocumented is unfinished; the main session runs the isolated finish review after the
merge and DESIGN.md is updated there.
