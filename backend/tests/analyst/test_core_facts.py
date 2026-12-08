"""A fact is what the user answered to a question of the Legal Analyst, and nothing else (core/contracts/analysis.py
`Question.fact`, core/analyst/agents/analyst.py `apply_answers` · `gate_questions`). What the video shows is read from
the VideoUnderstanding; it never becomes a fact."""
import inspect
from types import SimpleNamespace

from privframe.core.analyst import knowledge
from privframe.core.video.observations import understanding as views
from privframe.core.analyst.agents import analyst
from privframe.core.analyst.agents.analyst import ImpactIn, OptionIn, QuestionIn, apply_answers, gate_questions
from privframe.core.contracts import PersonGroup, Question, QuestionOption, VideoUnderstanding, facts_of


def question(identifier: str, key: str, status: str = "pending", answer: str | None = None, note: str | None = "공개 범위") -> Question:
    options = [QuestionOption(value="public", label="불특정 다수에게 공개"), QuestionOption(value="private", label="공개하지 않고 보관")]
    return Question(id=identifier, fact_key=key, round=1, prompt="어디까지 공개하나요?", note=note, options=options, basis="근거", status=status, answer=answer)


def test_only_an_answered_question_is_a_fact_and_the_fact_points_at_it():
    assert [question("Q1", "purpose.publication_scope", status).fact() for status in ("pending", "deferred", "removed")] == [None, None, None]
    fact = question("Q1", "purpose.publication_scope", "answered", "private").fact()
    assert fact.wire() == {"key": "purpose.publication_scope", "label": "공개 범위", "value": "private", "valueLabel": "공개하지 않고 보관", "questionId": "Q1"}
    # "모름" is an answer: the case knows that the user does not know. A value outside the options is kept as written.
    assert question("Q2", "person-1.publication_consent", "answered", "unknown").fact().value_label == "모름"
    assert question("Q3", "x.y", "answered", "elsewhere", note=None).fact().wire() == {"key": "x.y", "label": "x.y", "value": "elsewhere", "valueLabel": "elsewhere", "questionId": "Q3"}
    asked = [question("Q1", "a", "answered", "public"), question("Q2", "b", "deferred"), question("Q3", "c", "answered", "unknown"), question("Q4", "d", "removed")]
    assert [(f.key, f.question_id) for f in facts_of(asked)] == [("a", "Q1"), ("c", "Q3")]


def test_answers_are_written_on_the_questions_and_the_facts_are_read_back_from_them():
    first, second = question("Q1", "a"), question("Q2", "b")
    asked, facts = apply_answers([first, second], {"Q1": "public"})  # Q2 not answered: put off
    assert [(q.status, q.answer) for q in asked] == [("answered", "public"), ("deferred", None)]
    assert [(f.key, f.value, f.question_id) for f in facts] == [("a", "public", "Q1")]
    # an answer corrected later replaces the fact; "later" does not take an answer back
    _, facts = apply_answers([first, second], {"Q1": "private", "Q2": "unknown"})
    assert [(f.key, f.value) for f in facts] == [("a", "private"), ("b", "unknown")]
    _, facts = apply_answers([first, second], {"Q1": "later"})
    assert [(q.status, q.answer) for q in (first, second)] == [("answered", "private"), ("answered", "unknown")] and len(facts) == 2


def ask(key: str, effects=("가립니다", "가리지 않습니다")) -> QuestionIn:
    options = [OptionIn(value="yes", label="예"), OptionIn(value="no", label="아니오")]
    return QuestionIn(fact_key=key, fact_label_ko=key, prompt_ko=f"{key}?", options=options, why_ko="근거", impact=[ImpactIn(option=o.value, effect_ko=e) for o, e in zip(options, effects)])


def deps(**limits) -> SimpleNamespace:
    part = SimpleNamespace(candidate=SimpleNamespace(id="dynamic"))
    return SimpleNamespace(services=SimpleNamespace(part=lambda slot: part), targets=[], allow_questions=True, limit=lambda name, default: limits.get(name, default))


def test_the_gate_removes_what_was_asked_before_and_what_changes_nothing_and_knows_nothing_of_the_video():
    earlier = question("Q1", "purpose.publication_scope", "answered", "public").wire()
    state = {"questions": [earlier], "facts": [f.wire() for f in facts_of([Question.model_validate(earlier)])], "evidence": {}}
    keep, removed = gate_questions([ask("purpose.publication_scope"), ask("person-1.publication_consent"), ask("recording.device", effects=("같음", "같음"))], state, deps())
    assert [(q.id, q.fact_key, q.round) for q in keep] == [("Q3", "person-1.publication_consent", 2)]
    assert [(q.fact_key, q.removed_reason) for q in removed] == [("purpose.publication_scope", "이미 물은 질문입니다."), ("recording.device", "어느 답이든 처리가 달라지지 않습니다.")]
    # The gate has no list of what a video can show: whether something needs asking is the analyst's judgment
    # (its instructions and inspect_visual), so a question about the scene is not removed by a rule here.
    keep, removed = gate_questions([ask("scene.minors_present")], {"questions": [], "facts": [], "evidence": {}}, deps())
    assert [q.fact_key for q in keep] == ["scene.minors_present"] and removed == []


def test_nothing_turns_what_was_observed_into_facts():
    assert not hasattr(views, "inferred_facts")
    assert "known" not in analyst.gate_questions.__code__.co_varnames  # no "already known" rule beside "already asked"
    told = analyst.SYSTEM_PROMPT
    assert "사용자가 답한 사실" in told and "알려진 사실" not in told and "이미 아는 사실" not in told


def test_pattern_hints_are_read_off_the_video_alone_never_off_an_answer():
    # the three hint functions take what was observed (and the analyses to compare with): no facts go in
    assert list(inspect.signature(knowledge.observation_signals).parameters) == ["understanding"]
    assert list(inspect.signature(knowledge.checklist_text).parameters) == ["understanding"]
    assert list(inspect.signature(knowledge.uncovered_patterns).parameters) == ["understanding", "analyses"]
    # a person on screen is a signal whoever they are: whether they are the uploader is the analyst's to weigh
    assert knowledge.observation_signals(VideoUnderstanding()) == {"always"}
    assert knowledge.observation_signals(VideoUnderstanding(persons=[PersonGroup(id="person-1")])) == {"always", "person"}
    # every trigger the pattern file uses is a signal this function can give
    triggers = {p["trigger"] for p in knowledge.load_patterns()["patterns"]}
    assert triggers <= {"always", "person", "many_people", "text", "plate", "minor", "sensitive", "private_space"} and "third_party" not in triggers
    assert "is_uploader" not in inspect.getsource(knowledge)
    hinted = knowledge.checklist_text(VideoUnderstanding(persons=[PersonGroup(id="person-1")]))
    assert "P15 촬영자 본인" in hinted.split("맞닿는 패턴: ")[1]
