---
version: 1
slug: "src-lab-lablayout-tsx"
primary_target: "src/lab/LabLayout.tsx"
related_targets: ["src/lab/TopologyPage.tsx","src/lab/RunsPage.tsx","src/lab/ExperimentsPage.tsx","src/lab/StageExperimentView.tsx","src/lab/ProfilesPage.tsx","src/lab/CatalogPage.tsx","src/lab/DatasetsPage.tsx","src/lab/status.tsx","src/styles/lab.css"]
---

# Surface brief: the Lab (design 46, stage 6)

Mode: Operate. The visitor is the developer or evaluator of the pipeline. They follow what happened in one run
(graph, task flow, each node's input and output, the records), put combinations side by side, and edit profiles
and model candidates. Success is finding the thing in question and reading its exact value: where a run stands,
what a node was given and what it returned, which combination did better and by how much.

Direction: the dark pair of 나 · 근거 붙은 모자이크 (a delegated decision, not a signed-off finish). The service
is an ink frame around white work surfaces; the Lab is that same ink (#15181d) as the whole work surface, ruled
with hairlines. One typeface (Pretendard; monospace for ids, code and measured values only), corners 2–4 px,
nothing resting casts a shadow.

Colour follows the service's rules, not its values. The main action and the selected thing are ink (light on this
ground): no hue is spent on them. A hue means a state and nothing else: green done, amber a person's turn or a
thing to check, red a failure. Stamp blue is a legal ground wherever the Lab shows one (a node's citations) and
nothing else. What a thing is (model turn, tool call, a person's wait, a step taken from the store) is told by
form and words: icon, fill or outline or hatch, and its name.

THESIS: a state says itself the same way everywhere: one mark and one word, on the graph, in the summary, in every
table. Refuses the teal-and-violet observability dashboard, the glowing control room, cards on cards.

SIGNATURE (shared with the service): form before hue. The service tells mosaic from keep by pattern and outline;
the Lab tells computed (filled), taken from the step store (dashed outline) and not run (hollow) the same way, on
graph cards, task bars, the section rail and the five-cell range mark.

FIRST VIEWPORT: unchanged in arrangement on every page (familiar tool layout). Run list: filters, then the table.
One run: run bar, [graph | six-block summary], task flow; below, the one-page document (user instruction
2026-11-18: one page that scrolls, no fixed panes, no inner scroll, no ellipsis). Added only: a jump line under the
run bar once the graph has left the screen.

Comparisons (part 4): a base that stays one row and says it is the base; every difference from it said three times
(sign and arrow, the word 좋아짐 / 나빠짐, green / amber; red stays for failures); one "차이 나는 항목만" switch
wherever two things are compared; ids that break only at their joins; a list of more than two names is a count
that opens.

States that must exist: empty lists, a failed run, a run waiting for a person, a replay, reused and carried-over
steps, a comparison with missing cells, long ids.

Not changed: what the Lab can do, the API contract, every parameter of every model and operation shown in native
form, the mock-data badge, no auto-answers in experiments, the topology's approved structure, class names the
tests bind to (unless a rename is necessary and listed).

FINISH: unreviewed and undocumented is unfinished; the fork hands its record to the main session, which runs the
finish review and updates DESIGN.md.
