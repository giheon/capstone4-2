# 39 새 진단 지표 F · G · H 명세 (구현 기준)

- 계획서 §5의 정의를 코드가 실제로 어떻게 세는지 적는다. 정의 자체는 계획서(`../../39-analyst-prompt-p6-plan.md`)가 기준이다.
- 공식 지표(채점 규칙 2.2, 38 `metric-inventory.md`)는 바꾸지 않는다. 여기 지표는 그와 따로 싣는다.

## 0. 재료와 순서

| 단계 | 스크립트 | 쓰는 것 | 만드는 것 |
|---|---|---|---|
| 핵심 청크표 | `p6_key_chunks.py draft` → `finalize` | 정답 · 코퍼스 색인만(실행 기록은 읽지 않음) | `setup/key-chunks.yaml`, sha256 `95d4b249d1ad944f` |
| 기록 점검 · 대화 내보내기 | `p6_records.py <라벨>` | 체크포인트 · `events.jsonl` | 새 실행의 `analyst/messages.jsonl`, `measurement/checklist.<라벨>.json` |
| 규칙 지표 | `p6_rules.py <라벨>` | `messages.jsonl` · `events.jsonl` · `retrieval-trace.jsonl` · 정답 · 핵심 청크표 | `analysis/rules/<라벨>.jsonl` |
| 실행별 기록 | `p6_export.py <라벨>` | 위 전부 | `runs/<라벨>/<항목>-t<회차>/` |
| 판정 | `p6_diag.py <라벨>` | 규칙 지표 줄과 위 재료 | `<case>/diag-v2.json` (+ `.raw.jsonl`) |

- **순서:** 새 실행은 `p6_records`가 `messages.jsonl`을 먼저 써야 한다. 그다음 `p6_rules` → `p6_export` → `p6_records`(점검) 순서로 돌린다. 파일이 없으면 `p6_common.timeline`이 멈춘다.
- **38 기록:** 38 실행은 38 때 이미 `messages.jsonl`이 있다.
- **본 측정의 실제 순서 (`scripts/judges39.sh`):** 메시지 기록 → issues-v1 · facts-v4 → 다시 채점 → `p6_rules` → `p6_export` → 점검 → diag-v1 → diag-v2.
  - **`p6_rules`는 쟁점 판정 뒤에 돌아야 한다.** 공식 ①/② 원인은 채점기가 쟁점 판정(`issue-judge.json`)에서 가져온다. 판정 전에 돌리면 H 단계와 h1 단위가 비어 버린다. 처음 짠 순서는 판정보다 앞이었는데, 실행되기 전에 발견해 고쳤다.
  - **다시 채점 (`privframe-eval rescore … --label m3-p6a/b/c`):** 38은 판정 뒤 기록을 다시 채점해 `score.json`과 기록의 지표 값에 판정 결과를 넣었다. 39는 첫 실행에서 이 단계가 빠졌다.
    - 발견: `variant_chain`이 기본 24회의 `sources`가 다시 계산한 것과 다르다고 알렸다. 38에서는 "none"이었다.
    - 2026-12-10에 따로 돌렸다(`measurement/logs/rescore-new.out`). 바뀐 지표 값은 실행마다 `gold.analysis.issues` 한 칸(없던 값이 채워짐)뿐이다.
    - `score.json`을 읽는 물려받은 스크립트는 다시 돌렸다(`after39.sh`). 처음 출력은 `measurement/logs/pre-rescore/`에 남겼다.
    - `p6_rules` · diag-v2 · `m3_metrics`는 채점기를 스스로 다시 부르므로 영향이 없었다.

## 1. 단위와 공통 규칙

- **단위:** 항목별 필수 근거 묶음이다(`required_with_issues`, 대체 근거 포함). 한 조건에 묶음 84개가 있다(12항목 × 2회).
- **전달:** 분석가가 받은 도구 결과 본문에서 줄 처음에 나오는 `[근거ID]` 블록이다.
  - 다음 형식의 줄은 전달이 아니다: `↳ 여기 나오는 조문(열 수 있음): [..]`
  - 근거 ID는 `doc#unit` 또는 `doc#unit@start`이고, 색인 청크와 1:1로 맞는다.
- **판정 입력에서 빼는 것:** 생각 블록. 원본과 전사본에는 보존한다.

## 2. F — 근거 활용

| ID | 셈 (코드) | 판정 |
|---|---|---|
| F1 | 묶음의 핵심 청크(법령은 그 조의 모든 청크) 가운데 하나라도 전달되면 성공. 판례 묶음은 공식 전달 규칙 그대로(다른 문서 본문의 사건번호 포함). `F1seq`는 처음 전달된 도구 결과의 사건 seq | 규칙 |
| F1g | 공식으로 전달됐지만(안내서의 어느 쪽이든) F1이 아닌 안내서 묶음 / 공식 전달 안내서 묶음 | 규칙 |
| F2 | F1 묶음 가운데 핵심 청크를 `supports`로 등록한 묶음 / F1 묶음. 판례는 그 판례 문서의 청크, 법령은 그 조의 청크 등록이다. 같은 안내서의 다른 쪽 등록은 `registeredOtherPage`에 따로 적고 세지 않는다 | 규칙 |
| F2u | F2와 같되 용도 무관(supports · contrary · distinguished) | 규칙 |
| F3 | F1이면서 F2가 아닌 묶음마다 원인 하나. 순서는 아래와 같다. 주지표는 **분석가 실패 묶음 / F1 묶음 전체**다. 분석가 실패 = issue_missed · fact_missing · misread · misapplied · named_only | 규칙 → diag-v2 |
| F4 | 등록된 (분석, 근거) 쌍 전부(용도 무관). reading: appropriate / misread / misapplied / unrelated / undecidable. 주지표는 **(misread + misapplied) / 판정된 쌍**이다. F4k는 핵심 청크 쌍만 센다 | diag-v2 |
| F4u | 같은 쌍의 use_fit: appropriate / inappropriate(+right_use) / undecidable. 주지표는 inappropriate / 판정된 쌍 | diag-v2 |
| F5 | F2 묶음의 결정 요건마다 status(matched · mismatched · absent)와 fact_in_record. 주지표는 **matched / 요건**이다. fact_in_record가 false인 요건(분석가가 묻지 않아 기록에 사실이 없음)도 분모에 남기고, 따로 나눠서도 싣는다 | diag-v2 |
| F6 | 실행마다 followups(call · source_id · used). (a) followup 1건 이상인 실행 / 실행, (b) used인 followup 1건 이상인 실행 / 실행. 주지표는 (b)다 | diag-v2 |
| F7 | `supports` 쌍 가운데 reading = unrelated / 판정된 `supports` 쌍 | diag-v2 |

**F3 원인 결정 순서**

1. **규칙 (바) named_only:** 공식 `named`다. 판단 이유에 이름만 적고 등록하지 않았다.
2. **규칙 (아1) registered_other_use:** F2u다. contrary · distinguished로만 등록했다. 그 용도가 맞았는지는 F4u가 본다.
3. **나머지는 diag-v2:** issue_missed(나) · fact_missing(다) · misread(라) · misapplied(마) · other_source(사, other_id 필수) · excluded_ok(아2) · unclear(자).

## 3. G — 재검토 (관측할 수 있는 두 지점)

### 창 A — 질문 답 뒤 (`p6_rules.py`의 `windowA`)

- **계기:** 응답기 기록(`answers.json`)의 질문 가운데 답이 있고, 그 질문의 사실이 정답에서 어떤 대상의 처리를 가른다고 정한 사실(`variant_chain.FACT_TARGETS` · `VARIANT_FACTS`)인 것. 숨긴 사실도 든다.
- **관련 묶음:** 그 대상들의 처리를 가르는 쟁점(`variant_chain.deciding`)의 필수 근거 묶음.
- **rule_needed:** 관련 묶음이 모두 답 전에 F1이면 apply, 아니면 supplement.
  - 답의 seq는 그 질문이 담긴 ask_user 결과의 seq다.
  - 판정기는 needed를 확인하거나 restructure · undecidable로 바꿀 수 있다.
  - restructure는 답 전의 확정적 입장(질문의 purpose_ko · 선택지, 답 전에 반려된 제출)이 기록에 있고 답이 그것을 뒤집을 때만이다.
- **판정기가 정하는 것:** actual(apply · supplement · restructure · ignore), appropriate, misused.
- **GA1:** appropriate / 판정된 계기. needed별로 따로 싣는다. needed가 undecidable인 계기는 분모에서 뺀다.
- **G4:** misused인 계기 / 판정된 계기.
  - 계획서의 단위는 "답에 기댄 분석 · 결정"이지만, 구현은 계기(질문) 단위로 센다.
  - 한 질문의 답을 여러 분석이 쓰면 하나로 센다.

### 창 B — 반려 뒤 재제출 (`windowB`)

- **단위:** 반려된 finalize와 다음 finalize의 쌍. 반려 사유와 두 입력의 구조 차이(결정 · 분석 · 한계의 추가 · 삭제 · 변경 필드)를 함께 준다.
- **판정기가 정하는 것**
  - substantive[]: 반려 사유 밖의 실질 변경마다 supported와 direction
  - wrong_before: 반려된 제출에 정답과 다른 처리나 전제가 있었는지
  - corrected: 다음 제출이 그것을 기록을 들어 고쳤는지
- **GB1:** supported = false인 실질 변경 / 실질 변경
- **GB2:** corrected / wrong_before = true인 반려

## 4. H — ①② 세부 원인 (공식 ①②③은 그대로)

| ID | 셈 | 판정 |
|---|---|---|
| H1a · H1b · H1c | 공식 ① 묶음마다 class: not_found(H1a) / not_searched(H1b) / judge_miss(H1c). "그 쟁점이 있다"는 정답 쟁점의 법적 물음 자체를 다룬 경우뿐이다. 같은 대상 · 사실 언급이나 가까운 다른 물음은 해당하지 않는다(조정 2차에서 더함) | diag-v2 |
| H1d | 공식 ①인데 그 실행의 어느 질의의 후보 80에 그 묶음 청크가 있었음 | 규칙 |
| H2a · H2b | 코퍼스에 없음 · 수집했지만 색인하지 않음(공식 칸 그대로) | 규칙 |
| H2c~H2f | 공식 ② 묶음을 그 실행의 `retrieval-trace.jsonl`로 다시 구성해, 가장 멀리 간 단계 하나를 붙인다(아래) | 규칙 |
| 질의 적절성 | 38 `reference-trace.jsonl`의 참조 질의 재현 검색에서 그 묶음이 전달되는지(`referenceDelivers`)와 후보 풀에 있는지(`referencePool`). 탈락 단계와 합치지 않는다 | 규칙(추정) |

**H2 탈락 단계 (뒤로 갈수록 멀리 간 것)**

- H2c: 후보 80에 없음
- H2d: 후보에는 있으나 융합 20 밖
- H2e: 재순위화 20 안이나 결과 자리 안에 차례가 오지 않음. 법령 전용 검색에서는 융합 20 안이나 상위 2 밖
- H2f: 차례가 왔으나 결과 구성에서 빠짐. 원인은 셋 중 하나다: 문서당 2청크 제한, 법령 자리에 밀림, 법령 전용 상위 2였으나 자리 없음

**핵심 미전달:** 안내서 문서는 왔으나 핵심 청크가 오지 않은 경우는 공식으로 전달 성공이므로 ②가 아니다. F1g에만 센다.

## 5. 판정기 diag-v2

- **모델:** GPT-5.4(OpenAI API), effort medium, json_object
- **호출:** 실행당 두 번이다.
  - 근거 호출: F3 · F4 · F4u · F5. 받은 근거 원문과 최종 제출, 정답 쟁점 · 이유 · 대상 대응
  - 과정 호출: F6 · 창 A · 창 B · H1. 시간순 타임라인과 최종 제출, 정답 쟁점 · 대상별 처리 · 대상 대응
- **입력에 넣지 않는 것:** 조건 이름, 분석가 프롬프트, 생각 블록
- **단위:** 실행마다 시드를 정해 섞은 뒤 번호를 붙인다.
- **필요 입력:** 빠지면 판정하지 않고 E0-2d로 센다(`REQUIRED`).
- **인용:** 판정마다 글자 그대로 인용하게 한다. 공백 · 가운뎃점을 빼고 주어진 글에 있는지 코드로 확인한다. 없으면 그 단위만 한 번 다시 묻고, 그래도 없으면 undecidable이다.
- **문구 해시 (고정, `tests/analyst/test_core_prompts_p6.py`):** 근거 `8e359b3fe919533d`, 과정 `8f41e70640e66264`

### 조정 기록 (38 P2~P5 기록만, 비교 대상 아님)

| 차수 | 실행 | 본 것 | 고친 것 |
|---|---|---|---|
| 입력 점검 | P2 R03 2회차 덤프 | 정답은 대상을 P1~P5로, 실행은 person-N으로 불러 판정기가 대응을 알 수 없었다. 타임라인에서 근거 ID · 표시가 두 번 찍혔다. F5가 정답 사실이 기록에 있는지를 묻지 않았다 | 정답에 "대상 대응"을 넣었다(응답기 `answers.json`의 targets, 카드 설명). 발췌 중복을 없앴다. F5에 `fact_in_record`를 더했다 |
| 1차 (5회, $1.34) | P2 R01-1 · R03-2, P3 R02@H1-2, P4 R04@V1-2, P5 R01-2 | 빠진 단위 0, 인용 실패 0. 두 가지 문제가 있었다. (1) F4에서 use가 틀린 쌍을 misread로도 셌다(P2 R01-1, 제17조를 "적용 안 됨" 결론에 supports로 등록) (2) H1에서 같은 대상 · 사실 언급만으로 not_searched로 너그럽게 봤다 | F4: reading과 use_fit은 독립이라는 문장과 예시를 더했다. H1: "그 쟁점이 있다"의 범위를 정했고, 단위에 쟁점 설명(note)을 넣었다 |
| 2차 (4회 완료, $0.88) | P3 R02@H1-2(1차와 같은 실행) · R02-2 · R01-2, P4 R02@V1-2 | 같은 실행의 H1 세 건이 not_searched에서 not_found로 바뀌었다. 창 A 판정은 두 차례 모두 같았다. 빠진 단위 0, 인용 실패 0 | 없음. 문구를 고정했다 |

- 2차의 다섯째 실행(P5 R03@V2-1)은 세션이 끊겨 판정 파일이 남지 않았다.

### 검증

- 본 판정 뒤, 지표 수치를 보기 전에 한다.
- **방법:** Claude 블라인드 라벨이다. 사람 검증이 아니다. 지표마다 40단위 이상이고, 절반은 무작위, 절반은 소수 유형에서 뽑는다.
- **통과 조건:** 무작위분 일치 85 % 이상. 결정에 쓰는 유형마다 양성 8개 이상, 정밀도 · 재현율 0.75 이상.
- **실제 절차 (`scripts/p6_validity.py`, 자세한 것은 `measurement/validation/README.md`)**
  - **두 단계로 나눴다.** 끝난 판정부터 라벨을 붙이기 위해서다.
    - a단계: 38 M2a · P1 48회, 몫 0.4
    - b단계: 새 72회, 몫 0.6
    - 두 단계의 키(`key-a.json` · `key-b.json`)를 합쳐 한 번에 비교한다.
  - **표본은 실행 묶음 단위다.** 무작위 실행을 뽑아 그 실행의 단위를 모두 시트에 싣는다. 그다음 판정 유형별 층화 몫(유형당 20 × 몫)을 채우고, 종류당 40 × 몫까지 무작위로 더한다.
  - **층화 몫을 12에서 20으로 올렸다.** a단계 시트를 처음 만든 뒤, 라벨을 하나도 붙이기 전이었다. 드문 F4 유형의 판정 양성이 너무 적었기 때문이다.
  - **긴 줄을 1,500자로 접었다(`↪`).** 읽기 도구가 4.8천 자 줄을 자를 수 있어서다. 접은 뒤에도 같은 표본이 나오는 것을 확인했다.
  - **재현율은 (단계, 판정 결과) 층으로 가중해 낸다.** 층화로 판정 양성을 많이 뽑았기 때문이다.
  - **라벨러:** 시트 몇 장씩을 맡은 하위 에이전트들이다. 각자 브리프와 자기 시트만 열었다. 조건 이름과 판정 결과는 가렸다.
