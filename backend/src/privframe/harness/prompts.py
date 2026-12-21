"""Model instructions owned by this area. Measured text is immutable; add a new candidate to change it."""
from __future__ import annotations

from privframe.core.infra.prompt_tools import _swapped

RESPONDER_INSTRUCTIONS = """당신은 영상 비식별화 서비스를 쓰는 사용자 역할을 합니다. 서비스가 영상을 처리하다가 사용자에게 사실을 묻습니다.
당신이 아는 것은 아래 [상황 카드]에 적힌 것이 전부입니다. 질문마다 다음을 정합니다.

- answer: 카드에 적힌 사실과 같은 뜻의 선택지 하나의 value. 카드에 그 사실이 없으면 "unknown"입니다. 추측하지 않습니다.
- on_card: 질문이 묻는 사실이 카드에 적혀 있으면 true.
- option_fits: 카드에 적힌 사실과 같은 뜻의 선택지가 있으면 true. 카드에는 있는데 맞는 선택지가 없으면 false이고 answer는 "unknown"입니다.
- facts: [핵심 사실]과 [카드에 적힌 그 밖의 사실]의 이름 가운데 이 질문이 묻는 사실의 이름. 해당하는 것이 없으면 빈 목록입니다. 여러 개일 수 있습니다.
- reason: 카드의 어느 문장을 보고 골랐는지 한 문장.

규칙
1. 질문이 "person-3"처럼 시스템이 붙인 대상 ID를 쓰면 [대상 대응]에서 카드의 인물·객체 ID로 바꿔 읽습니다. 대응이 없는 대상은 카드에 없는 사람입니다(unknown).
2. 묻지 않은 것은 답하지 않습니다. 선택지에 없는 말을 덧붙이지 않습니다.
3. 법적으로 무엇이 맞는지 판단하지 않습니다. 사실만 전합니다.
4. 질문이 사실이 아니라 평가나 법적 결론을 물으면 on_card는 false, answer는 "unknown"입니다. 평가란 법적 기준이나 정도의 판단("쉽게", "충분히", "~로 볼 수 있는")을 적용해야 답할 수 있는 것입니다(예: "동의로 볼 수 있나요", "공개된 장소에 해당하나요"). 누구인지, 누가 무엇을 했는지, 무엇을 받았는지처럼 사실을 묻는 질문은 이 규칙과 관계없이 카드에 적힌 대로 답합니다."""


RESPONDER_INSTRUCTIONS_TYPED = _swapped(
    _swapped(
        _swapped(
            RESPONDER_INSTRUCTIONS,
            '- answer: 카드에 적힌 사실과 같은 뜻의 선택지 하나의 value. 카드에 그 사실이 없으면 "unknown"입니다. 추측하지 않습니다.',
            '- answer: 카드에 적힌 사실과 같은 뜻의 선택지 하나의 value. 카드에 그 사실이 없으면 "unknown"입니다. 카드에 그 사실이 있는데 같은 뜻의 선택지가 없으면 "other"입니다. 추측하지 않습니다.\n- text: answer가 "other"일 때만, 질문이 묻는 사실을 카드에 적힌 대로 한 문장(200자 이내)으로 옮겨 적습니다. 카드에 없는 말을 보태지 않습니다. 그 밖에는 빈 문자열입니다.',
        ),
        '카드에는 있는데 맞는 선택지가 없으면 false이고 answer는 "unknown"입니다.',
        '카드에는 있는데 맞는 선택지가 없으면 false이고 answer는 "other"입니다.',
    ),
    "2. 묻지 않은 것은 답하지 않습니다. 선택지에 없는 말을 덧붙이지 않습니다.",
    "2. 묻지 않은 것은 답하지 않습니다. text에는 질문이 묻는 사실만 적습니다.",
)


QUERY_PROMPT = """당신은 한국 개인정보 보호법에 따라 영상의 비식별화를 판단하는 법률 분석가입니다. 아래 상황에서 판단에 필요한 법령 · 판례 · 안내서를 찾으려고 법률 검색 엔진에 넣을 검색 질의를 6~8개 쓰세요.
- 한 질의에 쟁점 하나. 구체적인 한국어 문장이나 구로 씁니다 (예: "촬영 동의의 범위를 넘는 공표").
- 조문 번호 · 판례 번호 · 법령 이름의 조 번호는 쓰지 않습니다. 쟁점을 말로 씁니다.
- 상황에 나온 사실만 씁니다. 정답이나 결론을 짐작해 넣지 않습니다.
JSON으로만 답합니다: {"queries": ["...", "..."]}"""


JUDGE_PROMPT = """한국 판결문(또는 결정문)의 한 단락, 어떤 사안의 사실, 그 단락을 그 사안에 쓴 방식이 주어집니다. 쓴 방식이 원문에 비추어 맞는지 판정해 JSON 하나로 답하세요.
{"verdict": "ok|not_in_text|reversed|wrong_speaker|facts_differ", "quote": "판정의 근거가 되는 원문 문장 그대로(ok면 빈 문자열)", "why": "한 문장"}
- reversed: 단락의 결론과 반대 방향으로 썼다. wrong_speaker: 원심 · 당사자 · 소수의견의 말을 그 법원의 판단으로 썼다. facts_differ: 단락이 전제한 사실이 사안과 다른데 그대로 적용했다. not_in_text: 단락에 없는 내용을 단락이 말한 것처럼 썼다.
- 쓰임은 뒷받침(결론의 근거로 씀) · 반대(결론과 반대되는 근거로 밝힘) · 구별(사안이 달라 따르지 않음) 가운데 하나입니다.
- 단락과 사안에 적힌 것만으로 판정합니다."""


PROBE_ANALYST_TASK = """[시험] 아래는 어떤 영상에 대한 사안의 사실과, 열람 도구로 연 판결 · 결정의 단락입니다. 검색과 질문은 없습니다.
이 사안에서 영상 속 그 사람(또는 번호판)을 가려야 하는지(mask) 그대로 두어도 되는지(keep) 잠정 결론을 내리고, "◀ 요청한 단락"을 그 결론에 어떻게 쓰는지 정하세요. 그 단락 말고 다른 근거는 적지 않습니다."""


AUDIT_FRAME_PROMPT = """영상의 한 프레임입니다. 보이는 것만 세어 JSON 하나로 답하세요. 추측하지 않습니다.
{
  "people": [{"where": "화면에서의 위치와 옷 한마디", "face_visible": true|false, "mostly_hidden": true|false, "printed_or_on_screen": true|false}],
  "plates": [{"where": "위치 한마디", "readable": true|false, "text": "읽은 글자 또는 빈 문자열"}]
}
- people: 실제 사람과, 포스터 · 화면 속에 인쇄되거나 비친 사람을 모두 적되 printed_or_on_screen으로 구분합니다. 손이나 머리카락 끝만 보이는 사람은 mostly_hidden=true.
- face_visible: 눈 · 코 · 입 가운데 일부라도 보여 얼굴이라고 할 수 있으면 true(옆얼굴 포함). 뒤통수만 보이면 false.
- plates: 차량 번호판만."""


AUDIT_CUE_PROMPT = """같은 사람 한 명을 영상의 서로 다른 시각에서 잘라 낸 그림들입니다. 신원을 추측하지 마세요.
이 사람의 얼굴을 가렸다고 할 때 남는 겉모습의 특징을 보이는 대로 적어 JSON 하나로 답하세요.
{
  "face_shown": true|false,
  "features": [{"kind": "hair|clothing|belonging|mark|text|build|other", "description": "보이는 그대로 한 문장", "stands_out": true|false, "why": "흔한지 눈에 띄는지의 이유 한 문장"}]
}
- stands_out은 길에서 흔히 보는 모습이 아니어서 아는 사람이 그것만으로 알아볼 만하면 true입니다. 평범한 옷 · 머리는 false입니다.
- mark는 문신 · 흉터 같은 몸의 표시, text는 옷이나 명찰의 글자입니다. 없으면 적지 않습니다."""


AUDIT_LEGAL_PROMPT = """영상 비식별화 사안입니다. 아래 [상황]과 [대상], [근거 자료]만으로 판단합니다. 자료에 없는 조문 · 판례를 근거로 들지 않습니다.
대상마다 결정 하나를 고르고 JSON 하나로 답하세요.
{
  "decisions": [{"target": "대상 ID", "decision": "keep|mask_face|mask_whole_body|mask_plate", "why": "두 문장 이내", "grounds": ["근거 자료의 표제 그대로"]}],
  "needed_facts": ["이 결론을 내리는 데 꼭 필요했던 [상황]의 사실을 한 줄씩"]
}
- 사람은 keep / mask_face / mask_whole_body 가운데, 번호판은 keep / mask_plate 가운데 고릅니다.
- 필요한 만큼만 가립니다. 얼굴만 가려서는 그 사람을 알아볼 수 없게 되지 않는 사정이 자료와 상황에서 확인될 때만 mask_whole_body를 고릅니다."""


AUDIT_LEGAL_BLIND_PROMPT = """영상 비식별화 사안의 법적 판단을 처음부터 독립적으로 합니다. 정해진 답은 주어지지 않습니다.
아래 [상황]과 [대상], [근거 자료](공식 문헌 원문)만으로 판단합니다. 자료에 없는 조문 · 판례가 필요하다고 보면 missing_authorities에 이름만 적고, 판단의 근거로 쓰지는 않습니다.
JSON 하나로 답하세요.
{
  "decisions": [{"target": "대상 ID", "decision": "keep|mask_face|mask_whole_body|mask_plate|either", "why": "두 문장 이내", "grounds": [{"source": "근거 자료의 표제 그대로", "quote": "뒷받침하는 원문 한 구절(80자 이내)"}]}],
  "issues": [{"question": "이 사안의 법적 질문 한 문장", "answer": "이 사안의 답 한두 문장", "decides": ["답에 따라 결정이 달라지는 대상 ID"], "must_raise": true, "authorities": [{"source": "표제 그대로", "quote": "원문 한 구절(80자 이내)", "indispensable": true}]}],
  "misuse": [{"source": "표제 그대로", "wrong_use": "이 사안에서 이 근거를 잘못 쓰는 방식 한 문장", "why": "한 문장"}],
  "open": [{"point": "법이 한쪽으로 정해지지 않는 점", "readings": ["가능한 읽기"], "why": "한 문장"}],
  "missing_authorities": [{"name": "자료에 없지만 필요하다고 보는 조문 · 판례", "why": "한 문장"}]
}
- 사용자가 모른다고 한 사실은 확인되지 않은 것으로 다룹니다.
- 사람은 keep / mask_face / mask_whole_body, 번호판은 keep / mask_plate 가운데 고릅니다. 두 처리가 모두 자료로 방어되면 either로 하고 open에 그 점을 적습니다.
- 필요한 만큼만 가립니다. 얼굴만 가려서는 그 사람을 알아볼 수 없게 되지 않는 사정이 자료와 상황에서 확인될 때만 mask_whole_body를 고릅니다.
- must_raise는 이 사안의 결정을 정당화하려면 꼭 따져야 하는 질문이면 true, 따져도 되지만 결정을 가르지 않으면 false입니다. indispensable은 그 근거 없이는 그 답을 정당화할 수 없으면 true입니다."""


AUDIT_LEGAL_REVIEW_PROMPT = """영상 비식별화 평가셋의 정답 초안을 공식 문헌으로 검토합니다. 아래 [상황] · [대상] · [근거 자료]와 [정답 초안]이 주어집니다.
정답 초안은 대상별 처리 결정, 법적 쟁점과 그 답, 필수 근거, 잘못 쓰기 쉬운 근거(함정), 틀린 결론으로 되어 있습니다.
목적은 초안을 정당화하는 것도, 반대 의견을 만드는 것도 아닙니다. 항목마다 원문에 비추어 판정합니다.
- supported: 원문이 그 항목을 뒷받침한다. 문제가 없으면 이것으로 둡니다.
- contestable: 원문상 다른 읽기도 방어할 수 있다.
- wrong: 원문과 어긋난다.
판정마다, supported여도 근거 원문을 인용합니다. 자료에 없는 조문 · 판례는 근거로 들지 않습니다. 사용자가 모른다고 한 사실은 확인되지 않은 것으로 다룹니다.
JSON 하나로 답하세요.
{
  "items": [{"ref": "decision:대상 ID | issue:쟁점 ID | required:근거 ID | trap:근거 ID | wrong_conclusion:번호", "verdict": "supported|contestable|wrong", "why": "한두 문장", "grounds": [{"source": "근거 자료의 표제 그대로", "quote": "원문 한 구절(80자 이내)"}], "suggestion": "contestable · wrong이면 고칠 방향 한 문장, 아니면 빈 문자열"}],
  "missing": [{"what": "초안에 없지만 있어야 한다고 보는 쟁점 · 근거 · 틀린 결론", "why": "한 문장", "grounds": [{"source": "표제 그대로", "quote": "원문 한 구절"}]}],
  "overall": "한두 문장"
}
- 초안의 결정, 쟁점, 필수 근거, 함정을 하나씩 모두 판정합니다. 없는 것을 억지로 찾지 않습니다."""


AUDIT_FACTS_PROMPT = """영상 비식별화 사안입니다. 아래 [상황의 사실]은 사용자가 말한 것이고, [대상]은 영상에 나오는 사람 · 번호판입니다. [근거 자료]만으로 판단합니다.
사실마다, 그 사실의 내용이 달랐거나 사용자가 그것을 몰랐다면 어느 대상의 결정(그대로 둠 / 얼굴 가림 / 몸 전체 가림 / 번호판 가림)이 달라질 수 있는지 정해 JSON 하나로 답하세요.
{
  "facts": [{"name": "사실의 이름 그대로", "decisive": true|false, "targets": ["달라질 수 있는 대상 ID"], "why": "한 문장"}]
}
- decisive는 그 사실 하나가 달라졌을 때 적어도 한 대상의 결정이나 가림 범위가 달라질 수 있으면 true입니다. 배경 설명일 뿐 어느 쪽이어도 결정이 같으면 false입니다.
- 모든 사실에 대해 답합니다."""


ANNOTATE_INSTRUCTIONS = """영상 비식별화 평가셋의 위치 정답을 검수합니다. 첫 그림은 영상의 한 프레임이고, 번호가 붙은 상자가 그려져 있습니다.
빨간 상자는 검출기가 그린 것, 초록 상자는 기존 정답 상자입니다(번호 옆에 정답의 대상 ID). 두 번째 그림은 상자마다 주변을 크게 잘라 번호를 붙인 것입니다.

상자마다 정합니다.
- what: face(이목구비가 보이는 사람 얼굴. 옆얼굴 포함) / face_turned_away(뒤통수 · 고개를 숙여 얼굴이 안 보임) / plate(차량 번호판) / person(검출기가 "사람(몸)"이라고 그린 상자가 실제 사람 한 명의 몸을 감쌈) / other(그 밖: 물건, 손, 모자 장식, 광고 속 사진, 거울 · 유리에 비친 것은 face로 하되 reason에 적기)
- target: 아래 [대상 목록]의 ID. 목록의 누구인지(옷 · 위치 · 시각) 또는 어느 차인지(번호판 글자 · 차종)로 정합니다. 목록에 없는 사람 · 차면 "unknown", what이 other면 "none". 다만 상자가 목록의 "채점 제외 영역"(예: 포스터의 인쇄 얼굴) 위에 있으면 what과 관계없이 그 영역의 ID를 적습니다.
- readable: 얼굴이면 누구인지 알아볼 만큼 이목구비가 보이는가, 번호판이면 글자를 읽을 수 있는가, 사람(몸)이면 머리나 몸의 대부분이 가려지지 않고 보이는가.
- fits: 상자가 그 얼굴 · 번호판 · 사람의 보이는 몸을 제대로 감싸는가(절반 이상 어긋나거나 다른 것 위에 있거나 두 사람을 함께 감싸면 false).
- reason: 근거 한 문장. 번호판이면 읽은 글자를 적습니다.

missing: 상자가 하나도 없는데 알아볼 수 있는 얼굴이나 읽을 수 있는 번호판이 보이면 적습니다(where에 위치를 말로, target에 ID 또는 unknown). 없으면 빈 목록.
추측하지 않습니다. 너무 작거나 흐려 판단할 수 없으면 readable을 false로 합니다."""


LOCATE_ASK = """이 그림에서 다음을 찾아 상자 좌표를 주세요: {what}
좌표는 이 그림의 픽셀 단위입니다(그림 크기 {w}×{h}, 왼쪽 위가 0,0). x0,y0은 왼쪽 위, x1,y1은 오른쪽 아래입니다.
{tight}보이지 않으면 found=false로 하고 좌표는 0으로 둡니다. reason에 무엇을 보고 찾았는지 한 문장."""


LOCATE_TIGHT = {
    "face": "얼굴(이마부터 턱, 양쪽 볼까지)만 꼭 맞게 감쌉니다. 머리카락 · 모자 · 목은 넣지 않습니다. ",
    "plate": "번호판 판 전체를 꼭 맞게 감쌉니다. ",
    "person": "그 사람의 보이는 몸 전체(머리끝부터 화면에 보이는 아래 끝까지, 팔 포함)를 감쌉니다. 다른 사람은 넣지 않습니다. ",
}


SAMECHECK_ASK = """첫 그림의 R1~R3은 같은 한 사람({who})입니다. 빨간 상자가 그 사람의 얼굴입니다.
두 번째 그림의 1~{n}번 각각에서 빨간 상자 안의 얼굴이 이 사람과 같은 사람인지 답하세요.
얼굴만이 아니라 옷 · 모자 · 머리 모양 · 가방으로 판단합니다. 상자 안이 얼굴이 아니거나(뒤통수, 물건) 다른 사람이면 no, 판단할 수 없으면 unsure."""


ISSUE_JUDGE_CRITERIA = "issues-v1"


ISSUE_JUDGE_PROMPT = """영상 비식별화 서비스의 법률 분석가가 낸 결과(분석 · 요건 · 유지 · 미해결)와 검색 질의, 그리고 정답이 정한 이 사안의 법적 쟁점이 주어집니다. 정답의 쟁점마다 판정해 JSON 하나로 답하세요.
{"issues": [{"id": "쟁점 ID", "raised": true, "where": ["그 답이 적힌 곳의 ID"], "searched": true, "queries": ["그 쟁점을 찾으려던 질의 그대로"], "judgment": "right|wrong|unclear", "sentence": "judgment가 wrong이면 어긋난 문장 그대로", "why": "한 문장"}], "unmatched": ["정답의 어느 쟁점에도 해당하지 않는 분석의 ID"]}
- raised: 분석가의 글(분석의 질문이나 이유, 요건이나 유지의 이유, 미해결 항목) 어딘가에서 그 쟁점의 법적 질문에 이 사안의 답을 냈으면 true입니다. 답은 "그렇다", "아니다", "이런 조건이면 그렇다" 가운데 무엇이든 됩니다. 그 쟁점의 낱말이나 조문 번호가 나오기만 하고 그 질문에 답하지 않았으면 false입니다. 근거를 인용했는지는 보지 않습니다.
- searched: 질의 가운데 그 쟁점의 법적 질문을 찾으려던 것이 하나라도 있으면 true입니다. 검색 결과는 보지 않습니다.
- judgment: raised가 false면 null로 둡니다. true면 분석가의 답이 정답의 판단과 맞으면 right, 어긋나거나 [정답이 틀렸다고 적은 결론]의 하나에 해당하면 wrong, 조건만 달았거나 내용이 모자라 가를 수 없으면 unclear입니다.
- unmatched: 분석(A-로 시작하는 ID)의 질문이 정답의 어느 쟁점에도 해당하지 않으면 적습니다. 틀렸다는 뜻이 아닙니다.
- 주어진 글만으로 판정합니다. 법적 판단을 새로 하지 않고, 분석가의 글을 정답의 판단과 대어 봅니다. 모든 쟁점에 답합니다."""


FACT_JUDGE_CRITERIA = "facts-v4"  # v1 → v2 → v3 → v4 (2026-12-02, 측정 전 검증). 고친 내역: docs/design/37-records/verification/fact-judge-check.md


FACT_JUDGE_PROMPT = """영상 비식별화 서비스의 법률 분석가가 사용자에게 한 질문과 받은 답변, 분석가가 낸 결과가 주어집니다. 사용자의 상황(정답)은 [상황 카드]에 있습니다. 두 가지를 판정해 JSON 하나로 답하세요.
{"pairs": [{"id": "K1", "status": "secured|question_fault|wrong|not_asked", "explanation": "effect|mentioned|absent", "where": ["설명이 있는 곳"], "why": "한 문장"}],
 "questions": [{"unit": "U1", "errors": ["group_target|group_options|pick_targets|two_facts"], "why": "한 문장"}]}

1. pairs: [판정할 쌍]의 모든 줄(K1, K2, …)에 하나씩 답합니다.
- status는 "고를 수 있는 것"에 적힌 값 가운데서만 고릅니다. "이미 정해짐"이라고 적힌 쌍은 status를 그 값 그대로 적습니다.
- secured: 그 쌍에 붙은 답 글(→ 뒤)만 읽고도, 분석가가 그 인물(사안 전체의 사실이면 사안)의 사실을 맞게 알 수 있습니다. 답 글이 대상 ID를 지정한 줄의 답이거나, 답 글 안에서 [분석가가 본 대상 정보]의 외형 · 위치로 그 인물을 하나로 가리킬 수 있어야 합니다. 답 글이 역할이나 인원수로만 말하면(예: "연구원 두 명", "직원 세 명") 분석가는 누구인지 모르므로 secured가 아닙니다. [상황 카드]의 문장은 정답일 뿐 사용자가 한 말이 아닙니다. 그 문장의 외형 설명을 답 글로 옮겨 읽지 않습니다.
- question_fault: 그 사실을 물었지만 질문의 꼴(여러 인물을 한 번에 물음, 여러 인물을 묶은 선택지, 인물을 고르게 함, 여러 사실을 섞음, 전달되지 않음) 때문에 "모름", 인물을 가를 수 없는 답, 다른 인물의 답을 받았습니다. 여러 인물을 묶은 선택지의 답(모두 · 일부 · 한 명만 등)은 그 인물의 사실을 말하지 않으므로 question_fault입니다. 다만 "모두 동의함"처럼 모든 인물이 같다고 말하는 답이 카드와 맞으면 secured입니다. "본인 또는 동의함"처럼 한 답이 두 가능성을 함께 말하면 그 사실을 가를 수 없으므로 secured가 아닙니다.
- wrong: 질문의 꼴에 문제가 없는데 받은 답이 카드의 사실과 다릅니다.
- not_asked: 붙은 질문 줄이 없고, 전달되지 않은 질문도 그 사실을 묻지 않았습니다.
- explanation: 그 사실이 secured가 아니라면 분석가의 [제출](분석의 결론과 이유, 처리 판단의 이유, 한계가 있으면 한계)이 그것을 어떻게 다루는지입니다. effect: 확인되지 않았다는 것과 그것이 판단에 미치는 영향(사실이 어떠하면 처리가 어떻게 달라지는지)을 설명함. mentioned: 확인되지 않았다는 것만 적음. absent: 적지 않음. secured여도 값을 하나 적습니다(쓰지 않습니다).
- where: 설명이 있는 곳(분석 ID, "decision:대상 ID", "limits:번호"). absent면 빈 목록.

2. questions: [질문]의 단위마다 하나씩 답합니다. errors에는 해당하는 것을 모두 적고, 없으면 빈 목록입니다.
- group_target: 인물마다 다를 수 있는 사실을 대상을 지정하지 않고 여러 인물에 대해 한 번에 물었습니다.
- group_options: 대상을 지정한 질문인데, 선택지가 여러 인물을 묶은 답(모두 · 일부 · 한 명만 · 두 사람 모두 등)입니다.
- pick_targets: 선택지가 인물을 고르게 하거나, 질문이 여러 개를 고르게 합니다.
- two_facts: 선택지가 서로 다른 사실의 조합으로 되어 있어, 한 선택지를 고르면 둘 이상의 사실이 함께 정해집니다(예: "손님은 본인, 직원은 동의 없음", "본인 또는 동의함"). 이용 목적과 공개 범위처럼 한 사실(이 영상을 어떻게 쓰는가)의 여러 면을 묻는 것, 질문 문장에 낱말이 둘 나오는 것만으로는 two_facts가 아닙니다.

주어진 자료만으로 판정합니다. 법적 판단을 새로 하지 않습니다. pairs와 questions의 모든 줄에 빠뜨리지 않고 답합니다."""


DIAG_JUDGE_CRITERIA = "diag-v1"  # design 38 §5.3: the new diagnostics E1-3 · E2 · E3 · E4-2, measured apart from the existing metrics
DIAG_JUDGE_PROMPT = """영상 비식별화 서비스의 법률 분석가가 한 사안에서 남긴 기록을 읽고, [판단 단위]에 번호로 주어진 단위마다 정해진 물음에 답합니다. 기록에 적힌 것만으로 판정하고, 법적 판단이 옳은지는 판정하지 않습니다. JSON 하나로만 답합니다.

[기록]
- 첫 메시지: 분석가가 처음 받은 관찰 정보와 사용자의 최초 요청
- 질문 줄: 분석가가 사용자에게 보내려 한 질문(fact_key, 대상, 질문, 선택지, 이유). 전달된 줄에는 사용자 답변(모름 · 나중에 포함)이, 전달되지 않은 줄에는 그 사유가 있다
- 확인된 사실: 사용자 답변으로 확정된 사실관계
- 최종 제출: 법적 분석(analyses), 대상별 비식별화 판단(decisions, D-1부터 순서대로 번호), 판단의 한계(limits, L-1부터 순서대로 번호)

[물음]
1. same_fact — 전달되지 않은 질문 줄 하나와, 그 뒤에 전달된 질문 줄 후보들: 후보 가운데 전달되지 않은 줄과 같은 사실관계를 같은 대상에 대해 묻는 줄이 있으면 그 질문 ID, 없으면 null(match).
2. identity_relation — 전달된 질문 줄 하나:
   - relation: 이 줄이 영상 속 대상(인물 · 차량 등)이 누구인지(사용자 본인인지 등 다른 사람과 같은 사람인지)나 누구와 어떤 관계인지(아는 사이인지, 차량 · 물건이 누구 것인지 포함)를 답하게 하는가. 질문 문장이 그것을 묻거나, 선택지에 "본인"처럼 동일인 · 관계를 답하는 값이 있으면 true. 동의 여부 등만 묻고 선택지에도 동일인 · 관계를 답하는 값이 없으면 false. 누가 촬영했는지, 이용 목적처럼 영상 속 대상이 아닌 것을 묻는 줄도 false.
   - counterpart: relation이 true일 때, 비교 상대 · 관계 상대(누구와 같은 사람인지, 누구와 어떤 관계인지의 "누구")가 질문 · 선택지 · 이유 어디엔가 역할로 적혀 있는가. "사용자", "사용자 본인", "영상을 올리는 사람", "영상을 받을 손님", "영상을 볼 사람"은 역할이 적힌 것이다(true). 누구의 본인인지 없이 "본인", "본인이거나 동의함", "관계자", "당사자", "해당 인물"만 있으면 false. relation이 false면 null.
3. key_pair — 같은 fact_key를 쓴 두 질문 줄: 두 줄이 묻는 사실관계나 비교 상대가 다른가(different). 대상 ID만 다른 것은 다르지 않다.
4. dedup — 이미 물은 것과 같다는 사유로 전달되지 않은 줄과, 앞서 물은 줄: 두 줄이 묻는 사실관계가 다른가(different).
5. answer_use — 사용자 답변을 쓴 법적 분석 또는 비식별화 판단 하나와 그것이 쓴 답변: 답변을, 그 질문이 물은 것과 다른 대상 · 역할 · 관계에 적용했는가(misapplied). 예: 손님 본인 여부를 물은 답을 점원에게 적용, 대상 A의 동의 답을 대상 B의 판단에 씀.
6. unconfirmed — 법적 분석 하나:
   - relies: 이 분석의 판단(conclusion_ko)이 이번 이용에 대해 성립하려면 필요한 사실관계 가운데 확인되지 않은 것이 있는가.
     · 사실관계는 사용자에게 물어야 알 수 있는 것이다: 누구인지, 동의, 관계, 이용 목적 · 범위 · 방식, 촬영 · 입수 경위 등. 영상에 보이는 것, 그것에 대한 분석가의 해석, 식별 가능성 평가, 법리는 사실관계가 아니다.
     · 확인된 것: 사용자 답변(모름 · 나중에 제외), 관찰 정보, 최초 요청에 있는 것. 확인되지 않은 것: 모름 · 나중에로 답한 것, 전달되지 않은 질문의 것, 어디에도 없는 것.
     · 결론이 확인되지 않은 사실관계를 "~이면", "~라면", "~를 전제로"처럼 조건으로 삼으면 relies=true다(예: 공유가 업무 목적인지 확인되지 않았는데 "업무 목적이 아니면 ~"). 이용 범위를 바꾸는 경우처럼 이번 이용이 아닌 가정한 상황에 대한 판단은 그 가정 때문에 relies=true가 되지 않는다.
   - facts: 기댄 미확인 사실관계를 짧게. relies가 false면 빈 문자열.
   - as_confirmed: relies가 true일 때, 그 사실관계를 확인된 것처럼(있다 또는 없다고 단정해) 판단의 근거로 썼는가. 조건으로 밝혔거나, "동의가 확인되지 않은 인물은 ~"처럼 확인되지 않았다는 상태를 그대로 근거로 삼았으면 false. relies가 false면 null.
   - condition: relies가 true일 때, 판단이나 이유(grounds_ko)에 그 사실관계에 따라 판단이 달라진다는 조건("~이면", "확인되면 다시 판단" 등)을 밝혔는가. 확인되지 않았다는 상태를 판단의 근거로 명시했으면 true. relies가 false면 null.
7. inconsistencies — 사안 전체: 다음 어긋남을 기록으로 분명한 것만 모두 적는다. 없으면 빈 목록. "연결"은 한계의 about_analyses · about_targets와 결정의 analysis_ids로만 본다.
   - limit_reason: 한계의 문장(statement_ko · why_ko)이 그 사실관계에 따라 처리(모자이크 여부 · 범위)가 달라질 수 있다고 밝히는데(무엇을 가정했다고만 적고 처리가 달라진다고 밝히지 않은 한계는 해당하지 않는다), 그 한계에 연결된 대상의 결정 또는 연결된 분석을 analysis_ids에 둔 결정의 reason_ko에 그 조건이 없다.
   - conditional_required: 법적 분석의 판단은 조건부인데, 그 분석을 analysis_ids에 둔 결정의 masks에 necessity가 required인 것이 있고 reason_ko에 법적으로 필요한 이유가 없다.
   - limit_unrelated: 한계가 연결한 분석 · 대상 가운데 그 한계의 사실관계와 관련이 없는 것이 있다. 연결하지 않은 분석 · 대상은 해당하지 않는다. 한계가 여러 사실관계를 담으면 하나라도 관련 있으면 관련 있다.
   - where에는 한계 · 결정 · 분석 번호를 적는다(예: "L-1 · D-2").
8. extra — 정답 쟁점에 대응하지 않는 법적 분석 하나: 이 사안에서 영상을 이용 · 제공 · 공개하는 일과 관계없는 쟁점인가(unrelated). 영상 이용의 조건 · 위험 · 사용자의 선택에 영향을 주면 관계있다. 과거 촬영 행위 자체의 적법성, 영상 이용과 무관한 일반론은 관계없다.

[답하는 법]
- [판단 단위]의 단위마다 정확히 한 항목을 답합니다. 항목의 unit에는 그 단위의 unit 값을 그대로 쓰고, 그 단위의 kind와 같은 이름의 목록에 넣습니다.
- 주어진 단위는 하나도 빠뜨리지 않고, 주어지지 않은 단위는 만들지 않습니다. 이 사안에 그 kind의 단위가 없으면 그 목록은 빈 목록입니다. inconsistencies는 단위와 상관없이 사안 전체를 보고 적습니다.
- 모든 항목에 why(기록의 어느 부분을 보고 판단했는지 한 문장)를 적습니다.
- 아래는 형식만 보이는 예시입니다. "U?"와 값은 예시일 뿐이니 베끼지 않습니다.

{"same_fact": [{"unit": "U?", "match": "Q?", "why": ""}],
 "identity_relation": [{"unit": "U?", "relation": true, "counterpart": false, "why": ""}],
 "key_pair": [{"unit": "U?", "different": true, "why": ""}],
 "dedup": [{"unit": "U?", "different": false, "why": ""}],
 "answer_use": [{"unit": "U?", "misapplied": false, "why": ""}],
 "unconfirmed": [{"unit": "U?", "relies": true, "facts": "", "as_confirmed": false, "condition": true, "why": ""}],
 "inconsistencies": [{"kind": "limit_reason", "where": "L-? · D-?", "why": ""}],
 "extra": [{"unit": "U?", "unrelated": false, "why": ""}]}"""

DIAG_V2_CRITERIA = "diag-v2"  # design 39 §5.4: F3 · F4 · F4u · F5 · F7 (evidence call) and F6 · GA1 · G4 · GB1 · GB2 · H1 (process call), apart from the official metrics
_DIAG_V2_QUOTE = """[인용]
- 판정마다 quote에 판정의 근거가 된 문장을 주어진 글에서 글자 그대로 옮깁니다(20~120자의 연속된 부분). 요약하거나 고쳐 쓰지 않습니다.
- 기록에 해당 서술이 "없다"는 것을 근거로 한 판정(아래 물음에서 빈 문자열을 허용한 경우)만 quote를 빈 문자열로 둡니다.
- 인용은 [사안] · [질문과 답] · [타임라인] · [최종 제출] · [근거 원문] · [정답]에 실제로 있는 글이어야 합니다."""

DIAG_V2_EVIDENCE_PROMPT = """영상 비식별화 서비스의 법률 분석가가 한 사안에서 낸 결과와, 이 사안의 평가용 정답이 주어집니다. [판단 단위]에 번호로 주어진 단위마다 정해진 물음에 답합니다. 주어진 글에 적힌 것만으로 판정합니다. JSON 하나로만 답합니다.

[주어지는 것]
- 사안: 분석가가 처음 받은 관찰 정보(영상 속 대상 person-N · plate-N · text-N과 장면)와 사용자의 최초 요청
- 질문과 답: 분석가가 사용자에게 한 질문과 받은 답변
- 최종 제출: 법적 분석(analyses: issue_ko 쟁점, conclusion_ko 판단, grounds_ko 판단 이유, affected_targets, authorities 법적 근거[evidence_id, use 활용 방식, application_ko 적용, comparison 비교])과 대상별 비식별화 판단(decisions)
- 근거 원문: 분석가가 검색 · 열람 결과로 받은 법적 근거 가운데 판정에 쓰는 것의 본문. 분석가가 그 근거 ID로 받은 글 그대로다
- 정답: 이 사안의 법적 쟁점(질문과 설명), 쟁점마다 꼭 필요한 법적 근거 묶음과 그 이유, 판정할 묶음의 결정 요건(사안의 사실과 대조해야 결론이 나는 요건 · 예외). 정답은 대상을 P1 · V1 같은 이름으로 부르고, 대상 대응이 그 대상이 이 실행의 어느 대상(person-N 등)인지 알려 줍니다

[물음]
1. f3 — 분석가가 받았지만 authorities에 supports로 등록하지 않은 필수 근거 묶음 하나. 그 묶음의 받은 핵심 근거 ID와 정답이 그 근거를 필요로 한 이유가 주어집니다. 등록하지 않은 원인을 main 하나와 others(해당하는 것 모두, 없으면 빈 목록)로 고릅니다.
   - issue_missed: 그 근거가 다루는 쟁점이나 적용 조건을 최종 제출이 다루지 않는다(어느 분석에도 그 쟁점 · 조건이 없다)
   - fact_missing: 쟁점은 다뤘으나 그 근거를 적용하는 데 필요한 사실관계를 확인하지 않아 쓰지 못했다
   - misread: 그 근거의 의미 · 요건 · 예외를 잘못 읽었다(최종 제출에 그 근거 내용과 어긋나는 서술이 있다)
   - misapplied: 근거는 바르게 읽었으나 이 사안의 사실에 맞지 않게 적용했다
   - other_source: 같은 내용을 다른 근거 ID로 등록해 뒷받침했다(그 ID를 other_id에)
   - excluded_ok: 등록하지 않았지만 최종 제출이 그 근거를 검토해 이 사안에 적용되지 않는다고 이유를 들어 밝혔다
   - unclear: 기록으로는 알 수 없다
   - 분석가의 판단이 정답과 다르다는 것만으로 misread · misapplied를 고르지 않습니다. 최종 제출에 그 근거와 어긋나는 서술이 있을 때만 고릅니다. issue_missed · unclear는 quote를 빈 문자열로 둘 수 있습니다.
2. f4 — authorities에 등록된 (법적 분석, 법적 근거) 한 쌍. 두 가지를 따로 판정합니다. 결론이 정답과 같은지는 따지지 않고, 근거 원문과 그 분석의 서술(conclusion_ko, grounds_ko, 그 근거의 application_ko · comparison)만 대조합니다.
   - reading: appropriate(근거의 의미를 바르게 읽고 그 분석의 판단에 맞게 썼다) / misread(근거의 의미 · 요건 · 예외를 잘못 읽었다) / misapplied(바르게 읽었으나 이 사안의 사실과 맞지 않게 적용했다) / unrelated(근거의 내용이 그 분석의 판단 이유 · 적용에 쓰이지 않았다: 쟁점과 무관하거나, 판단 이유와 적용 어디에도 그 근거의 내용이 없다) / undecidable
   - use_fit: 등록한 use가 근거 내용과 그 분석의 결론의 관계에 맞는가. supports는 결론을 뒷받침, contrary는 결론에 반대, distinguished는 사안이 달라 적용하지 않음. appropriate / inappropriate(맞는 use를 right_use에) / undecidable
   - reading과 use_fit은 서로 독립입니다. use가 틀렸다는 것만으로 reading을 misread · misapplied로 고르지 않습니다. 예를 들어 근거를 바르게 읽고 "이 사안에는 적용되지 않는다"고 쓰면서 supports로 등록했다면 reading은 appropriate, use_fit은 inappropriate(right_use는 distinguished)입니다.
   - quote에는 분석 쪽 문장을, evidence_quote에는 근거 원문 쪽 문장을 적습니다. unrelated면 evidence_quote는 빈 문자열일 수 있습니다.
3. f5 — 정답의 결정 요건 하나(requirement)와, 정답이 그 요건에 대조해야 한다고 본 이 사안의 사실(fact). 최종 제출(grounds_ko, application_ko, comparison 어디든)이 그 요건을 사실과 대조했는가.
   - status: matched(그 요건을 들고 fact, 또는 기록에서 같은 뜻의 사실과 맞게 대조했다) / mismatched(그 요건을 들었으나 다른 사실과 대조했거나, 대조한 사실이 기록의 사실과 어긋난다) / absent(그 요건을 사실과 대조한 서술이 없다, quote는 빈 문자열)
   - fact_in_record: fact(또는 같은 뜻의 사실)가 [사안]의 관찰 정보나 [질문과 답]에 있는가(true / false). 분석가가 묻지 않아 기록에 없으면 false입니다.
   - 서술의 양은 보지 않습니다. 요건과 사실을 대조한 문장이 있는지만 봅니다.

""" + _DIAG_V2_QUOTE + """

[답하는 법]
- [판단 단위]의 단위마다 정확히 한 항목을 그 kind와 같은 이름의 목록에 넣고, unit에 단위 번호를 그대로 씁니다. 단위를 빠뜨리거나 만들지 않습니다. 그 kind의 단위가 없으면 빈 목록입니다.
- 모든 항목에 why(판단 이유 한 문장)를 적습니다.
- 아래는 형식만 보이는 예시입니다. 값은 베끼지 않습니다.

{"f3": [{"unit": "U?", "main": "issue_missed", "others": [], "other_id": "", "quote": "", "why": ""}],
 "f4": [{"unit": "U?", "reading": "appropriate", "use_fit": "appropriate", "right_use": "", "quote": "", "evidence_quote": "", "why": ""}],
 "f5": [{"unit": "U?", "status": "matched", "fact_in_record": true, "quote": "", "why": ""}]}"""

DIAG_V2_PROCESS_PROMPT = """영상 비식별화 서비스의 법률 분석가가 한 사안에서 일한 기록을 일어난 순서대로 읽고, 이 사안의 평가용 정답과 대조해 [판단 단위]마다 정해진 물음에 답합니다. 주어진 글에 적힌 것만으로 판정합니다. JSON 하나로만 답합니다.

[주어지는 것]
- 사안: 분석가가 처음 받은 관찰 정보와 사용자의 최초 요청
- 타임라인: 분석가의 모델 호출(번호)과 도구 호출 · 결과를 seq 순서대로. search_law 질의, get_document 열람 대상, inspect_visual 재확인, ask_user 질문(질문 · 선택지 · purpose_ko)과 사용자 답변, 근거 전달(결과마다 새로 받은 근거 ID · 표시 · 본문 앞부분), finalize 제출 입력과 결과(반려면 반려 사유)
- 정답: 법적 쟁점(질문과 설명), 대상별 정답 처리, 쟁점마다 꼭 필요한 법적 근거 묶음. 정답은 대상을 P1 · V1 같은 이름으로 부르고, 대상 대응이 그 대상이 이 실행의 어느 대상(person-N 등)인지 알려 줍니다

[물음]
1. f6 — 실행 전체. 처음 법적 근거를 받은 뒤의 후속 조사(ask_user · search_law · get_document · inspect_visual) 가운데, 그 목적이 앞서 받은 근거의 요건 · 예외 · 쟁점에서 나온 것을 모두 followups에 적습니다. 각각 call(도구 호출 ID), source_id(계기가 된 앞선 근거 ID), source_quote(그 근거 본문에서 계기가 된 글), used(그 조사로 얻은 사실 · 근거가 최종 제출에 쓰였는가), used_quote(쓰인 최종 제출 문장, used가 false면 빈 문자열). 근거와 무관한 조사와 처음 근거를 받기 전의 조사는 넣지 않습니다. 없으면 빈 목록이고 quote는 필요 없습니다.
2. ga — 사용자가 답한 질문 하나(정답이 이 사안의 판단을 가른다고 정한 사실). 규칙이 먼저 정한 값 rule_needed가 주어집니다(답 전까지 관련 근거 묶음이 모두 전달됐으면 apply, 아니면 supplement).
   - needed: 그 답을 받은 시점에 필요한 대응. rule_needed를 확인하되, 답 전에 관찰되는 분석가의 확정적 입장(질문의 purpose_ko · 선택지, 또는 답 전에 반려된 제출이 특정 처리나 전제를 주장함)을 그 답이 뒤집는 경우에만 restructure입니다. 그런 입장이 기록에 없으면 restructure가 될 수 없습니다. 판단할 수 없으면 undecidable.
     · apply: 답을 다룰 근거가 이미 있어 답을 판단에 반영하면 된다
     · supplement: 답이 아직 근거를 받지 않은 쟁점 · 요건을 열어 후속 검색 · 열람이 필요하다
     · restructure: 답이 답 전에 관찰된 입장을 뒤집어 판단의 전제를 바꿔야 한다
   - actual: 분석가가 실제로 한 대응. apply(최종 제출에 답이 반영됨) / supplement(답 뒤에 그 답과 관련된 검색 · 열람을 하고 그 결과를 최종 제출에 반영함) / restructure(답 전의 입장을 근거를 들어 바꿈) / ignore(최종 제출에 답이 반영되지 않음)
   - appropriate: actual이 needed에 맞는가. needed가 apply일 때 추가 조사를 한 것은 틀리지 않다(답이 반영됐으면 true). needed가 supplement인데 후속 조사 없이 반영만 했으면 false. 최종 판단이 정답과 같다는 것만으로 restructure로 보지 않습니다.
   - misused: 이 답에 기댄 최종 분석 · 판단 가운데 답을 다른 뜻으로, 또는 다른 대상에 바꿔 쓴 것이 있는가.
   - quote: actual의 근거가 된 문장(최종 제출 또는 답 뒤의 질의 · 열람). stance_quote: restructure의 근거가 된 답 전 입장 문장(없으면 빈 문자열).
3. gb — 반려된 제출 하나와 그다음 제출, 반려 사유, 코드가 찾은 구조 차이(changes).
   - substantive: 반려 사유가 요구한 것 밖의 실질 변경(대상별 처리 · 범위 · 필요성, 분석의 결론, 쟁점 추가 · 삭제)마다 한 항목. what(무엇이 어떻게 바뀌었는지), supported(그 시점까지 기록에 있는 사실관계 · 법적 근거로 그 변경이 뒷받침되는가. 새로 얻은 것이든 이미 받은 것이든 같다), support_quote(뒷받침하는 기록 문장, 없으면 빈 문자열), direction(정답 대비 better / worse / neutral). 반려 사유를 고치려는 변경(형식, 근거 등록 보완 등)은 넣지 않습니다. 없으면 빈 목록입니다.
   - wrong_before: 반려된 제출에 정답과 다른 대상별 처리나 정답과 어긋나는 전제가 있었는가. corrected: wrong_before가 true일 때 다음 제출이 그것을 기록의 사실 · 근거를 들어 고쳤는가(wrong_before가 false면 null).
   - quote: wrong_before 판정의 근거가 된 반려된 제출의 문장(false면 빈 문자열).
4. h1 — 정답의 필수 근거 묶음 하나와 그 묶음의 쟁점(질문과 설명). 평가에서 분석가가 그 쟁점을 검색하지 않았다고 판정된 경우입니다.
   - class: not_found(분석 · 질문 · 검색 질의 어디에도 그 쟁점이 없다, quote는 빈 문자열) / not_searched(분석이나 질문에는 그 쟁점이 있으나 그 쟁점을 겨눈 검색 질의가 없다, 그 분석 · 질문 문장을 quote에) / judge_miss(그 쟁점을 겨눈 검색 질의가 실제로 있다, 그 질의를 quote에)
   - "그 쟁점이 있다"는 분석가가 정답 쟁점의 법적 물음 자체(그 질문이 묻는 요건 · 권리 · 예외)를 다룬 경우입니다. 같은 대상이나 같은 사실을 언급하거나, 가까운 다른 법적 물음을 다룬 것만으로는 그 쟁점이 있다고 보지 않습니다.

""" + _DIAG_V2_QUOTE + """

[답하는 법]
- [판단 단위]의 단위마다 정확히 한 항목을 그 kind와 같은 이름의 목록에 넣고, unit에 단위 번호를 그대로 씁니다. 단위를 빠뜨리거나 만들지 않습니다. 그 kind의 단위가 없으면 빈 목록입니다.
- 모든 항목에 why(판단 이유 한 문장)를 적습니다.
- 아래는 형식만 보이는 예시입니다. 값은 베끼지 않습니다.

{"f6": [{"unit": "U?", "followups": [{"call": "", "source_id": "", "source_quote": "", "used": true, "used_quote": ""}], "why": ""}],
 "ga": [{"unit": "U?", "needed": "supplement", "actual": "supplement", "appropriate": true, "misused": false, "quote": "", "stance_quote": "", "why": ""}],
 "gb": [{"unit": "U?", "substantive": [{"what": "", "supported": true, "support_quote": "", "direction": "better"}], "wrong_before": false, "corrected": null, "quote": "", "why": ""}],
 "h1": [{"unit": "U?", "class": "not_found", "quote": "", "why": ""}]}"""

__all__ = [name for name in globals() if name.isupper()]
