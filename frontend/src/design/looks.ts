// Design 46, stage 1: the three looks under comparison. A look changes type, colour, density and one signature
// move; the layout and every control are the same for all three (src/design/design.css).
export type LookId = "a" | "b" | "c";

export interface Look {
  id: LookId;
  letter: string;
  name: string;
  /** where the look comes from */
  source: string;
  thesis: string;
  /** each colour and the one thing it means */
  colours: { name: string; value: string; job: string }[];
  type: string;
  density: string;
  signature: string;
  risk: string;
}

export const LOOKS: Look[] = [
  {
    id: "a",
    letter: "가",
    name: "근거 장부",
    source: "현행 화면 · 증거 목록과 대장",
    thesis: "판단마다 일련번호가 붙고, 그 번호가 영상 · 판단 · 근거를 잇습니다. 지금 색과 카드를 그대로 두고 배치만 새로 짰습니다.",
    colours: [
      { name: "바탕 회색", value: "#f2f4f5", job: "화면 바탕" },
      { name: "청록", value: "#0b5e74", job: "주 동작 · 선택 행 · 법적으로 필요" },
      { name: "초록", value: "#1b8a5a", job: "유지" },
      { name: "파랑", value: "#2a78d6", job: "모자이크" },
      { name: "호박", value: "#8f5a00", job: "확인 필요" },
      { name: "빨강", value: "#b42318", job: "법적으로 필요한 모자이크 해제 · 오류" },
    ],
    type: "Pretendard 14px · 굵기 600 / 400",
    density: "보통 · 흰 카드와 둥근 모서리",
    signature: "문장 끝 일련번호(D-1 · A-1 · E1)를 누르면 그 문장이 기댄 자료가 열립니다.",
    risk: "회색 바탕에 강조색 하나인 흔한 업무 화면과 구별이 약합니다. 청록이 동작 · 선택 · 법적 필요 세 가지를 함께 뜻합니다.",
  },
  {
    id: "b",
    letter: "나",
    name: "근거 붙은 모자이크",
    source: "비공개 처리된 공문서 · 지운 자리마다 근거 조항을 적는 관례",
    thesis: "처리한 자리마다 근거가 적혀 있습니다. 모자이크가 보이는 곳이면 영상이든 목록이든 그 조문이 바로 옆에 붙습니다.",
    colours: [
      { name: "먹", value: "#15181d", job: "틀(작업 바 · 결정 바) · 글자 · 선택" },
      { name: "흰 작업면", value: "#ffffff", job: "읽고 조작하는 면" },
      { name: "도장 파랑", value: "#2444c4", job: "법적 근거 전용(근거 꼬리표 · 문장 끝 표시 · 근거 목록)" },
      { name: "픽셀 무늬", value: "#3d444b", job: "모자이크(색이 아니라 무늬) · 유지는 빈 테두리" },
      { name: "호박", value: "#8a5300", job: "확인 필요" },
      { name: "빨강", value: "#c0271e", job: "법적으로 필요한 모자이크 해제 · 오류" },
    ],
    type: "Pretendard 15px · 굵기 800 / 600 / 400 · 번호와 시간은 고정폭 숫자",
    density: "조금 높음 · 카드 대신 가는 선",
    signature: "근거 꼬리표 [필요 | 제17조①]: 처리가 보이는 모든 곳(영상 위, 목록 행, 판단의 분석 권고 줄, 결과 표)에 붙습니다.",
    risk: "먹색 틀이 무겁게 느껴질 수 있습니다. 꼬리표의 조문 줄임 표기는 법을 모르는 사용자에게 낯설 수 있어 전체 이름을 상세와 풍선말에 둡니다. 행마다 꼬리표가 들어가 1280 폭에서는 판단 글이 한 줄 31자로 좁아집니다(목표 35~45자).",
  },
  {
    id: "c",
    letter: "다",
    name: "밀착 인화지",
    source: "사진 밀착 인화지 · 필름 띠에서 장면을 고르는 관례 (방향 절차의 무작위 배정)",
    thesis: "대상마다 영상에서 잘라낸 조각이 시간 순으로 놓입니다. 무엇을 어떻게 처리하는지 글보다 조각으로 먼저 봅니다.",
    colours: [
      { name: "필름 검정", value: "#101011", job: "영상과 대상 띠가 놓이는 시트(왼쪽 전체)" },
      { name: "인화지 흰색", value: "#ffffff", job: "판단을 읽는 면 · 시트 위의 확인 필요(테두리 글자)" },
      { name: "표시 노랑", value: "#f5c518", job: "선택 전용(띠 테두리 · 영상 테두리 · 선택 행)" },
      { name: "빨강", value: "#c0271e", job: "법적으로 필요한 모자이크 해제 · 오류" },
    ],
    type: "Pretendard 14px · 굵기 700 / 500 / 400 · 띠 가장자리 시간은 작은 고정폭 숫자",
    density: "왼쪽은 높음(조각 띠), 오른쪽은 보통",
    signature: "대상 띠: 레인이 색 막대가 아니라 그 대상의 장면 조각이고, 모자이크 · 유지가 조각에 그대로 보입니다. 대상이 화면에 없는 칸은 비고, 정확한 구간은 조각 아래 가는 선이 보입니다.",
    risk: "검은 시트와 조각 띠가 전문가용 편집 도구처럼 보일 수 있습니다(피할 모습에 해당). 실제 영상에서는 칸마다 프레임을 불러와야 합니다(대상 20건이면 화면 폭에 따라 160~340장). 실험실 짝에서는 노랑이 링크와 주 버튼에도 쓰여 '선택 전용' 규칙이 깨집니다.",
  },
];

export const lookOf = (id: string | undefined): Look => LOOKS.find((l) => l.id === id) ?? LOOKS[0];
