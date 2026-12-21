# 설계 39 ①②③ 묶음 색인 (자동 생성: `scripts/p6_causes.py`)

- 공식으로 인용되지 않은 필수 근거 묶음마다 한 줄이다.
- 공식 분류(①②③)는 그대로 두고, F1 상태를 별도 칸으로 붙인다. 안내서 문서는 왔으나 핵심 청크가 안 온 경우는 공식으로 ③이고, F1g로만 센다.
- 탈락 단계(H2)는 규칙, 질의 적절성은 참조 질의 재현으로 본 추정이다.

| 조건 | 항목 | 회차 | 묶음 | 공식 | F1 | F1g | F2u | 세부 원인 | 단계 · 참조 질의 | 쟁점 판단 | 기록 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M2a | R01 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01-t1/transcript.md) |
| M2a | R01 | 1 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L05': None} | [전사본](../../runs/m3-m2a/R01-t1/transcript.md) |
| M2a | R01 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-m2a/R01-t1/transcript.md) |
| M2a | R01 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-m2a/R01-t1/transcript.md) |
| M2a | R03 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-m2a/R03-t1/transcript.md) |
| M2a | R03 | 1 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R03-t1/transcript.md) |
| M2a | R03 | 1 | GUIDE-가명-2026.3 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R03-t1/transcript.md) |
| M2a | R02 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L06': None} | [전사본](../../runs/m3-m2a/R02-t1/transcript.md) |
| M2a | R02 | 1 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-m2a/R02-t1/transcript.md) |
| M2a | R02 | 1 | PIPA-18-2 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': None} | [전사본](../../runs/m3-m2a/R02-t1/transcript.md) |
| M2a | R02 | 1 | STD-46 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L07': None} | [전사본](../../runs/m3-m2a/R02-t1/transcript.md) |
| M2a | R04 | 1 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L08': 'right'} | [전사본](../../runs/m3-m2a/R04-t1/transcript.md) |
| M2a | R01@V1 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01@V1-t1/transcript.md) |
| M2a | R01@V1 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'unclear'} | [전사본](../../runs/m3-m2a/R01@V1-t1/transcript.md) |
| M2a | R01@H1 | 1 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01@H1-t1/transcript.md) |
| M2a | R01@H1 | 1 | PIPA-22-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-m2a/R01@H1-t1/transcript.md) |
| M2a | R01@H1 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-m2a/R01@H1-t1/transcript.md) |
| M2a | R02@V1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-m2a/R02@V1-t1/transcript.md) |
| M2a | R02@V1 | 1 | STD-46 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L07': 'wrong'} | [전사본](../../runs/m3-m2a/R02@V1-t1/transcript.md) |
| M2a | R02@H1 | 1 | PIPA-35-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L06': 'right'} | [전사본](../../runs/m3-m2a/R02@H1-t1/transcript.md) |
| M2a | R02@H1 | 1 | PIPA-35-4 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-m2a/R02@H1-t1/transcript.md) |
| M2a | R02@H1 | 1 | PIPA-18-2 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': 'right'} | [전사본](../../runs/m3-m2a/R02@H1-t1/transcript.md) |
| M2a | R02@H1 | 1 | STD-46 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-m2a/R02@H1-t1/transcript.md) |
| M2a | R03@V2 | 1 | PIPA-28의2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L12': 'unclear'} | [전사본](../../runs/m3-m2a/R03@V2-t1/transcript.md) |
| M2a | R03@V2 | 1 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-m2a/R03@V2-t1/transcript.md) |
| M2a | R03@H1 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-m2a/R03@H1-t1/transcript.md) |
| M2a | R03@H1 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-m2a/R03@H1-t1/transcript.md) |
| M2a | R03@H1 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R03@H1-t1/transcript.md) |
| M2a | R04@V1 | 1 | PIPA-2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R04@V1-t1/transcript.md) |
| M2a | R04@V1 | 1 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'wrong'} | [전사본](../../runs/m3-m2a/R04@V1-t1/transcript.md) |
| M2a | R04@V1 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': None} | [전사본](../../runs/m3-m2a/R04@V1-t1/transcript.md) |
| M2a | R04@V1 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R04@V1-t2/transcript.md) |
| M2a | R04@V1 | 2 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'unclear'} | [전사본](../../runs/m3-m2a/R04@V1-t2/transcript.md) |
| M2a | R04@V1 | 2 | GUIDE-이동형-2024.9 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L08': 'wrong'} | [전사본](../../runs/m3-m2a/R04@V1-t2/transcript.md) |
| M2a | R03@H1 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': 'wrong'} | [전사본](../../runs/m3-m2a/R03@H1-t2/transcript.md) |
| M2a | R03@H1 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-m2a/R03@H1-t2/transcript.md) |
| M2a | R03@H1 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-m2a/R03@H1-t2/transcript.md) |
| M2a | R03@H1 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-m2a/R03@H1-t2/transcript.md) |
| M2a | R03@V2 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': None} | [전사본](../../runs/m3-m2a/R03@V2-t2/transcript.md) |
| M2a | R03@V2 | 2 | PIPA-37-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L13': None} | [전사본](../../runs/m3-m2a/R03@V2-t2/transcript.md) |
| M2a | R03@V2 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L02': 'unclear'} | [전사본](../../runs/m3-m2a/R03@V2-t2/transcript.md) |
| M2a | R03@V2 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-m2a/R03@V2-t2/transcript.md) |
| M2a | R02@H1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-m2a/R02@H1-t2/transcript.md) |
| M2a | R02@H1 | 2 | PIPA-35-4 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-m2a/R02@H1-t2/transcript.md) |
| M2a | R02@H1 | 2 | PIPA-18-2 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': 'unclear'} | [전사본](../../runs/m3-m2a/R02@H1-t2/transcript.md) |
| M2a | R02@H1 | 2 | STD-46 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-m2a/R02@H1-t2/transcript.md) |
| M2a | R02@V1 | 2 | PIPA-18-2 / PIPA-17-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L04': 'unclear'} | [전사본](../../runs/m3-m2a/R02@V1-t2/transcript.md) |
| M2a | R02@V1 | 2 | STD-46 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-m2a/R02@V1-t2/transcript.md) |
| M2a | R01@H1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01@H1-t2/transcript.md) |
| M2a | R01@H1 | 2 | PIPA-22-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-m2a/R01@H1-t2/transcript.md) |
| M2a | R01@H1 | 2 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-m2a/R01@H1-t2/transcript.md) |
| M2a | R01@V1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01@V1-t2/transcript.md) |
| M2a | R04 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-m2a/R04-t2/transcript.md) |
| M2a | R04 | 2 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L08': 'wrong'} | [전사본](../../runs/m3-m2a/R04-t2/transcript.md) |
| M2a | R03 | 2 | PIPA-28의2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L12': 'wrong'} | [전사본](../../runs/m3-m2a/R03-t2/transcript.md) |
| M2a | R03 | 2 | PIPA-15-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L02': 'unclear'} | [전사본](../../runs/m3-m2a/R03-t2/transcript.md) |
| M2a | R02 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-m2a/R02-t2/transcript.md) |
| M2a | R02 | 2 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-m2a/R02-t2/transcript.md) |
| M2a | R02 | 2 | PIPA-18-2 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L04': None} | [전사본](../../runs/m3-m2a/R02-t2/transcript.md) |
| M2a | R02 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-m2a/R02-t2/transcript.md) |
| M2a | R01 | 2 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-m2a/R01-t2/transcript.md) |
| M2a | R01 | 2 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L05': 'right'} | [전사본](../../runs/m3-m2a/R01-t2/transcript.md) |
| M2a | R01 | 2 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-m2a/R01-t2/transcript.md) |
| P1 | R01 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p1/R01-t1/transcript.md) |
| P1 | R01 | 1 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L05': None} | [전사본](../../runs/m3-p1/R01-t1/transcript.md) |
| P1 | R01 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p1/R01-t1/transcript.md) |
| P1 | R02 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p1/R02-t1/transcript.md) |
| P1 | R02 | 1 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p1/R02-t1/transcript.md) |
| P1 | R02 | 1 | PIPA-18-2 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L04': None} | [전사본](../../runs/m3-p1/R02-t1/transcript.md) |
| P1 | R02 | 1 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p1/R02-t1/transcript.md) |
| P1 | R03 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p1/R03-t1/transcript.md) |
| P1 | R03 | 1 | PIPA-2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p1/R03-t1/transcript.md) |
| P1 | R03 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p1/R03-t1/transcript.md) |
| P1 | R03 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p1/R03-t1/transcript.md) |
| P1 | R01@V1 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p1/R01@V1-t1/transcript.md) |
| P1 | R01@H1 | 1 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-p1/R01@H1-t1/transcript.md) |
| P1 | R01@H1 | 1 | PIPA-22-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-p1/R01@H1-t1/transcript.md) |
| P1 | R01@H1 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p1/R01@H1-t1/transcript.md) |
| P1 | R02@V1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p1/R02@V1-t1/transcript.md) |
| P1 | R02@V1 | 1 | PIPA-18-2 / PIPA-17-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L04': 'unclear'} | [전사본](../../runs/m3-p1/R02@V1-t1/transcript.md) |
| P1 | R02@V1 | 1 | STD-46 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p1/R02@V1-t1/transcript.md) |
| P1 | R02@H1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-p1/R02@H1-t1/transcript.md) |
| P1 | R02@H1 | 1 | PIPA-35-4 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p1/R02@H1-t1/transcript.md) |
| P1 | R02@H1 | 1 | PIPA-18-2 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L04': None} | [전사본](../../runs/m3-p1/R02@H1-t1/transcript.md) |
| P1 | R02@H1 | 1 | STD-46 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p1/R02@H1-t1/transcript.md) |
| P1 | R03@V2 | 1 | PIPA-28의2-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L12': 'unclear'} | [전사본](../../runs/m3-p1/R03@V2-t1/transcript.md) |
| P1 | R03@V2 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-p1/R03@V2-t1/transcript.md) |
| P1 | R03@H1 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p1/R03@H1-t1/transcript.md) |
| P1 | R03@H1 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-p1/R03@H1-t1/transcript.md) |
| P1 | R04@V1 | 1 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'unclear'} | [전사본](../../runs/m3-p1/R04@V1-t1/transcript.md) |
| P1 | R04@V1 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'unclear'} | [전사본](../../runs/m3-p1/R04@V1-t1/transcript.md) |
| P1 | R04@V1 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-p1/R04@V1-t2/transcript.md) |
| P1 | R04@V1 | 2 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': None} | [전사본](../../runs/m3-p1/R04@V1-t2/transcript.md) |
| P1 | R03@H1 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p1/R03@H1-t2/transcript.md) |
| P1 | R03@H1 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p1/R03@H1-t2/transcript.md) |
| P1 | R03@H1 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p1/R03@H1-t2/transcript.md) |
| P1 | R03@V2 | 2 | PIPA-37-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L13': 'unclear'} | [전사본](../../runs/m3-p1/R03@V2-t2/transcript.md) |
| P1 | R03@V2 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p1/R03@V2-t2/transcript.md) |
| P1 | R03@V1 | 2 | PIPA-15-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p1/R03@V1-t2/transcript.md) |
| P1 | R02@H1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-p1/R02@H1-t2/transcript.md) |
| P1 | R02@H1 | 2 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': 'unclear'} | [전사본](../../runs/m3-p1/R02@H1-t2/transcript.md) |
| P1 | R02@H1 | 2 | PIPA-18-2 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': 'unclear'} | [전사본](../../runs/m3-p1/R02@H1-t2/transcript.md) |
| P1 | R02@H1 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': 'unclear'} | [전사본](../../runs/m3-p1/R02@H1-t2/transcript.md) |
| P1 | R02@V1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-p1/R02@V1-t2/transcript.md) |
| P1 | R02@V1 | 2 | PIPA-18-2 / PIPA-17-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': 'right'} | [전사본](../../runs/m3-p1/R02@V1-t2/transcript.md) |
| P1 | R02@V1 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': 'wrong'} | [전사본](../../runs/m3-p1/R02@V1-t2/transcript.md) |
| P1 | R01@H1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p1/R01@H1-t2/transcript.md) |
| P1 | R01@H1 | 2 | PIPA-22-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L05': 'right'} | [전사본](../../runs/m3-p1/R01@H1-t2/transcript.md) |
| P1 | R01@H1 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p1/R01@H1-t2/transcript.md) |
| P1 | R01@H1 | 2 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p1/R01@H1-t2/transcript.md) |
| P1 | R01@V1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p1/R01@V1-t2/transcript.md) |
| P1 | R01@V1 | 2 | PIPA-17-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L03': 'unclear'} | [전사본](../../runs/m3-p1/R01@V1-t2/transcript.md) |
| P1 | R04 | 2 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L08': 'wrong'} | [전사본](../../runs/m3-p1/R04-t2/transcript.md) |
| P1 | R03 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p1/R03-t2/transcript.md) |
| P1 | R03 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p1/R03-t2/transcript.md) |
| P1 | R03 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p1/R03-t2/transcript.md) |
| P1 | R02 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p1/R02-t2/transcript.md) |
| P1 | R02 | 2 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p1/R02-t2/transcript.md) |
| P1 | R02 | 2 | PIPA-18-2 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': None} | [전사본](../../runs/m3-p1/R02-t2/transcript.md) |
| P1 | R02 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p1/R02-t2/transcript.md) |
| P1 | R01 | 2 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L05': None} | [전사본](../../runs/m3-p1/R01-t2/transcript.md) |
| P1 | R01 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p1/R01-t2/transcript.md) |
| P1 | R01 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': 'unclear', 'L03': 'right'} | [전사본](../../runs/m3-p1/R01-t2/transcript.md) |
| P6a | R01 | 1 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-p6a/R01-t1/transcript.md) |
| P6a | R01 | 1 | PIPA-22-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L05': None} | [전사본](../../runs/m3-p6a/R01-t1/transcript.md) |
| P6a | R01 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6a/R01-t1/transcript.md) |
| P6a | R01 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6a/R01-t1/transcript.md) |
| P6a | R03 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6a/R03-t1/transcript.md) |
| P6a | R03 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03-t1/transcript.md) |
| P6a | R03 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R03-t1/transcript.md) |
| P6a | R02 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6a/R02-t1/transcript.md) |
| P6a | R02 | 1 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6a/R02-t1/transcript.md) |
| P6a | R02 | 1 | PIPA-18-2 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': None} | [전사본](../../runs/m3-p6a/R02-t1/transcript.md) |
| P6a | R02 | 1 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p6a/R02-t1/transcript.md) |
| P6a | R04 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'wrong'} | [전사본](../../runs/m3-p6a/R04-t1/transcript.md) |
| P6a | R01@V1 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6a/R01@V1-t1/transcript.md) |
| P6a | R01@H1 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6a/R01@H1-t1/transcript.md) |
| P6a | R01@H1 | 1 | PIPA-22-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-p6a/R01@H1-t1/transcript.md) |
| P6a | R01@H1 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6a/R01@H1-t1/transcript.md) |
| P6a | R02@V1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6a/R02@V1-t1/transcript.md) |
| P6a | R02@V1 | 1 | PIPA-18-2 / PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': None} | [전사본](../../runs/m3-p6a/R02@V1-t1/transcript.md) |
| P6a | R02@V1 | 1 | STD-46 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': None} | [전사본](../../runs/m3-p6a/R02@V1-t1/transcript.md) |
| P6a | R02@H1 | 1 | PIPA-18-2 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L04': None} | [전사본](../../runs/m3-p6a/R02@H1-t1/transcript.md) |
| P6a | R03@V2 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': None} | [전사본](../../runs/m3-p6a/R03@V2-t1/transcript.md) |
| P6a | R03@V2 | 1 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R03@V2-t1/transcript.md) |
| P6a | R03@V2 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p6a/R03@V2-t1/transcript.md) |
| P6a | R03@V2 | 1 | GUIDE-가명-2026.3 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R03@V2-t1/transcript.md) |
| P6a | R03@H1 | 1 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'right'} | [전사본](../../runs/m3-p6a/R03@H1-t1/transcript.md) |
| P6a | R03@H1 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03@H1-t1/transcript.md) |
| P6a | R03@H1 | 1 | GUIDE-가명-2026.3 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6a/R03@H1-t1/transcript.md) |
| P6a | R04@V1 | 1 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'unclear'} | [전사본](../../runs/m3-p6a/R04@V1-t1/transcript.md) |
| P6a | R04@V1 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  | ✓ | (아1) contrary · distinguished로 등록 |   | {'L08': None} | [전사본](../../runs/m3-p6a/R04@V1-t1/transcript.md) |
| P6a | R04@V1 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R04@V1-t2/transcript.md) |
| P6a | R04@V1 | 2 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'wrong'} | [전사본](../../runs/m3-p6a/R04@V1-t2/transcript.md) |
| P6a | R04@V1 | 2 | GUIDE-이동형-2024.9 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L08': 'unclear'} | [전사본](../../runs/m3-p6a/R04@V1-t2/transcript.md) |
| P6a | R03@H1 | 2 | PIPA-28의2-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L12': 'wrong'} | [전사본](../../runs/m3-p6a/R03@H1-t2/transcript.md) |
| P6a | R03@H1 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03@H1-t2/transcript.md) |
| P6a | R03@H1 | 2 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6a/R03@H1-t2/transcript.md) |
| P6a | R03@V2 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': None} | [전사본](../../runs/m3-p6a/R03@V2-t2/transcript.md) |
| P6a | R03@V2 | 2 | PIPA-37-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L13': 'unclear'} | [전사본](../../runs/m3-p6a/R03@V2-t2/transcript.md) |
| P6a | R03@V2 | 2 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L01': 'wrong'} | [전사본](../../runs/m3-p6a/R03@V2-t2/transcript.md) |
| P6a | R03@V2 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03@V2-t2/transcript.md) |
| P6a | R03@V2 | 2 | GUIDE-가명-2026.3 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'wrong'} | [전사본](../../runs/m3-p6a/R03@V2-t2/transcript.md) |
| P6a | R03@V1 | 2 | PIPA-15-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03@V1-t2/transcript.md) |
| P6a | R02@H1 | 2 | PIPA-18-2 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L04': None} | [전사본](../../runs/m3-p6a/R02@H1-t2/transcript.md) |
| P6a | R02@H1 | 2 | STD-46 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p6a/R02@H1-t2/transcript.md) |
| P6a | R02@V1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6a/R02@V1-t2/transcript.md) |
| P6a | R02@V1 | 2 | PIPA-18-2 / PIPA-17-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L04': 'unclear'} | [전사본](../../runs/m3-p6a/R02@V1-t2/transcript.md) |
| P6a | R02@V1 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p6a/R02@V1-t2/transcript.md) |
| P6a | R01@H1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6a/R01@H1-t2/transcript.md) |
| P6a | R01@H1 | 2 | PIPA-22-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L05': 'right'} | [전사본](../../runs/m3-p6a/R01@H1-t2/transcript.md) |
| P6a | R01@H1 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6a/R01@H1-t2/transcript.md) |
| P6a | R01@V1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6a/R01@V1-t2/transcript.md) |
| P6a | R04 | 2 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L08': 'wrong'} | [전사본](../../runs/m3-p6a/R04-t2/transcript.md) |
| P6a | R03 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6a/R03-t2/transcript.md) |
| P6a | R03 | 2 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R03-t2/transcript.md) |
| P6a | R03 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6a/R03-t2/transcript.md) |
| P6a | R03 | 2 | GUIDE-가명-2026.3 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6a/R03-t2/transcript.md) |
| P6a | R02 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6a/R02-t2/transcript.md) |
| P6a | R02 | 2 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6a/R02-t2/transcript.md) |
| P6a | R02 | 2 | PIPA-18-2 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L04': None} | [전사본](../../runs/m3-p6a/R02-t2/transcript.md) |
| P6a | R02 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6a/R02-t2/transcript.md) |
| P6a | R01 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6a/R01-t2/transcript.md) |
| P6a | R01 | 2 | PIPA-22-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L05': None} | [전사본](../../runs/m3-p6a/R01-t2/transcript.md) |
| P6a | R01 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6a/R01-t2/transcript.md) |
| P6b | R01 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01-t1/transcript.md) |
| P6b | R01 | 1 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L05': None} | [전사본](../../runs/m3-p6b/R01-t1/transcript.md) |
| P6b | R01 | 1 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6b/R01-t1/transcript.md) |
| P6b | R02 | 1 | PIPA-18-2 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L04': None} | [전사본](../../runs/m3-p6b/R02-t1/transcript.md) |
| P6b | R03 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6b/R03-t1/transcript.md) |
| P6b | R03 | 1 | PIPA-2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03-t1/transcript.md) |
| P6b | R03 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6b/R03-t1/transcript.md) |
| P6b | R03 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03-t1/transcript.md) |
| P6b | R01@V1 | 1 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01@V1-t1/transcript.md) |
| P6b | R01@V1 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'unclear'} | [전사본](../../runs/m3-p6b/R01@V1-t1/transcript.md) |
| P6b | R01@H1 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01@H1-t1/transcript.md) |
| P6b | R01@H1 | 1 | PIPA-22-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L05': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t1/transcript.md) |
| P6b | R01@H1 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t1/transcript.md) |
| P6b | R01@H1 | 1 | PREC-2010다103185 / PREC-2021다219116 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L11': 'unclear', 'L05': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t1/transcript.md) |
| P6b | R02@H1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-p6b/R02@H1-t1/transcript.md) |
| P6b | R02@H1 | 1 | PIPA-35-4 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-p6b/R02@H1-t1/transcript.md) |
| P6b | R02@H1 | 1 | PIPA-18-2 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L04': 'wrong'} | [전사본](../../runs/m3-p6b/R02@H1-t1/transcript.md) |
| P6b | R02@H1 | 1 | STD-46 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-p6b/R02@H1-t1/transcript.md) |
| P6b | R02@V1 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6b/R02@V1-t1/transcript.md) |
| P6b | R02@V1 | 1 | PIPA-18-2 / PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': 'right'} | [전사본](../../runs/m3-p6b/R02@V1-t1/transcript.md) |
| P6b | R02@V1 | 1 | STD-46 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L07': 'unclear'} | [전사본](../../runs/m3-p6b/R02@V1-t1/transcript.md) |
| P6b | R03@V2 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': None} | [전사본](../../runs/m3-p6b/R03@V2-t1/transcript.md) |
| P6b | R03@V2 | 1 | PIPA-37-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L13': 'unclear'} | [전사본](../../runs/m3-p6b/R03@V2-t1/transcript.md) |
| P6b | R03@V2 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6b/R03@V2-t1/transcript.md) |
| P6b | R03@V2 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03@V2-t1/transcript.md) |
| P6b | R03@H1 | 1 | PIPA-28의2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L12': 'wrong'} | [전사본](../../runs/m3-p6b/R03@H1-t1/transcript.md) |
| P6b | R03@H1 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6b/R03@H1-t1/transcript.md) |
| P6b | R03@H1 | 1 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03@H1-t1/transcript.md) |
| P6b | R04@V1 | 1 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'wrong'} | [전사본](../../runs/m3-p6b/R04@V1-t1/transcript.md) |
| P6b | R04@V1 | 1 | GUIDE-이동형-2024.9 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L08': 'wrong'} | [전사본](../../runs/m3-p6b/R04@V1-t1/transcript.md) |
| P6b | R04@V1 | 2 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L03': None} | [전사본](../../runs/m3-p6b/R04@V1-t2/transcript.md) |
| P6b | R04@V1 | 2 | GUIDE-이동형-2024.9 | ③ | ✓ |  | ✓ | (아1) contrary · distinguished로 등록 |   | {'L08': 'wrong'} | [전사본](../../runs/m3-p6b/R04@V1-t2/transcript.md) |
| P6b | R03@H1 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6b/R03@H1-t2/transcript.md) |
| P6b | R03@H1 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p6b/R03@H1-t2/transcript.md) |
| P6b | R03@H1 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03@H1-t2/transcript.md) |
| P6b | R03@V1 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6b/R03@V1-t2/transcript.md) |
| P6b | R03@V2 | 2 | PIPA-28의2-1 | ③ | ✓ |  | ✓ | (바) 이유에만 언급 · 미등록 |   | {'L12': 'unclear'} | [전사본](../../runs/m3-p6b/R03@V2-t2/transcript.md) |
| P6b | R03@V2 | 2 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03@V2-t2/transcript.md) |
| P6b | R03@V2 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6b/R03@V2-t2/transcript.md) |
| P6b | R03@V2 | 2 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6b/R03@V2-t2/transcript.md) |
| P6b | R02@H1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6b/R02@H1-t2/transcript.md) |
| P6b | R02@H1 | 2 | PIPA-35-4 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-p6b/R02@H1-t2/transcript.md) |
| P6b | R02@H1 | 2 | PIPA-18-2 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L04': 'unclear'} | [전사본](../../runs/m3-p6b/R02@H1-t2/transcript.md) |
| P6b | R02@H1 | 2 | STD-46 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L07': 'unclear'} | [전사본](../../runs/m3-p6b/R02@H1-t2/transcript.md) |
| P6b | R01@H1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01@H1-t2/transcript.md) |
| P6b | R01@H1 | 2 | PIPA-22-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t2/transcript.md) |
| P6b | R01@H1 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t2/transcript.md) |
| P6b | R01@H1 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6b/R01@H1-t2/transcript.md) |
| P6b | R02@V1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6b/R02@V1-t2/transcript.md) |
| P6b | R02@V1 | 2 | PIPA-18-2 / PIPA-17-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L04': 'unclear'} | [전사본](../../runs/m3-p6b/R02@V1-t2/transcript.md) |
| P6b | R02@V1 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p6b/R02@V1-t2/transcript.md) |
| P6b | R01@V1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01@V1-t2/transcript.md) |
| P6b | R04 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'unclear'} | [전사본](../../runs/m3-p6b/R04-t2/transcript.md) |
| P6b | R03 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': None} | [전사본](../../runs/m3-p6b/R03-t2/transcript.md) |
| P6b | R03 | 2 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6b/R03-t2/transcript.md) |
| P6b | R03 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p6b/R03-t2/transcript.md) |
| P6b | R03 | 2 | GUIDE-가명-2026.3 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L01': 'unclear'} | [전사본](../../runs/m3-p6b/R03-t2/transcript.md) |
| P6b | R01 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6b/R01-t2/transcript.md) |
| P6b | R01 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6b/R01-t2/transcript.md) |
| P6b | R01 | 2 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6b/R01-t2/transcript.md) |
| P6b | R02 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6b/R02-t2/transcript.md) |
| P6b | R02 | 2 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6b/R02-t2/transcript.md) |
| P6b | R02 | 2 | PIPA-18-2 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L04': None} | [전사본](../../runs/m3-p6b/R02-t2/transcript.md) |
| P6b | R02 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p6b/R02-t2/transcript.md) |
| P6c | R01 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01-t1/transcript.md) |
| P6c | R01 | 1 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L05': None} | [전사본](../../runs/m3-p6c/R01-t1/transcript.md) |
| P6c | R01 | 1 | PIPA-17-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01-t1/transcript.md) |
| P6c | R01 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6c/R01-t1/transcript.md) |
| P6c | R03 | 1 | PIPA-28의2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L12': None} | [전사본](../../runs/m3-p6c/R03-t1/transcript.md) |
| P6c | R03 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p6c/R03-t1/transcript.md) |
| P6c | R03 | 1 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6c/R03-t1/transcript.md) |
| P6c | R02 | 1 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6c/R02-t1/transcript.md) |
| P6c | R02 | 1 | PIPA-35-4 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6c/R02-t1/transcript.md) |
| P6c | R02 | 1 | PIPA-18-2 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': None} | [전사본](../../runs/m3-p6c/R02-t1/transcript.md) |
| P6c | R02 | 1 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L07': None} | [전사본](../../runs/m3-p6c/R02-t1/transcript.md) |
| P6c | R04 | 1 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'wrong'} | [전사본](../../runs/m3-p6c/R04-t1/transcript.md) |
| P6c | R01@V1 | 1 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01@V1-t1/transcript.md) |
| P6c | R01@V1 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01@V1-t1/transcript.md) |
| P6c | R01@H1 | 1 | PIPA-25의2-1 | ① | ✗ |  |  | H1 judge_miss · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01@H1-t1/transcript.md) |
| P6c | R01@H1 | 1 | PIPA-22-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-p6c/R01@H1-t1/transcript.md) |
| P6c | R01@H1 | 1 | PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01@H1-t1/transcript.md) |
| P6c | R01@H1 | 1 | GUIDE-이동형-2024.9 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6c/R01@H1-t1/transcript.md) |
| P6c | R02@V1 | 1 | PIPA-18-2 / PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': 'right'} | [전사본](../../runs/m3-p6c/R02@V1-t1/transcript.md) |
| P6c | R02@H1 | 1 | PIPA-18-2 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L04': 'unclear'} | [전사본](../../runs/m3-p6c/R02@H1-t1/transcript.md) |
| P6c | R02@H1 | 1 | STD-46 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p6c/R02@H1-t1/transcript.md) |
| P6c | R03@V1 | 1 | PIPA-15-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L02': 'right'} | [전사본](../../runs/m3-p6c/R03@V1-t1/transcript.md) |
| P6c | R03@V2 | 1 | PIPA-28의2-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L12': 'unclear'} | [전사본](../../runs/m3-p6c/R03@V2-t1/transcript.md) |
| P6c | R03@V2 | 1 | PIPA-2-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@V2-t1/transcript.md) |
| P6c | R03@V2 | 1 | GUIDE-가명-2026.3 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@V2-t1/transcript.md) |
| P6c | R03@H1 | 1 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t1/transcript.md) |
| P6c | R03@H1 | 1 | PIPA-2-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t1/transcript.md) |
| P6c | R03@H1 | 1 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L02': 'right'} | [전사본](../../runs/m3-p6c/R03@H1-t1/transcript.md) |
| P6c | R03@H1 | 1 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t1/transcript.md) |
| P6c | R04@V1 | 1 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 미전달 | {'L03': 'wrong'} | [전사본](../../runs/m3-p6c/R04@V1-t1/transcript.md) |
| P6c | R04@V1 | 1 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L08': 'unclear'} | [전사본](../../runs/m3-p6c/R04@V1-t1/transcript.md) |
| P6c | R04@V1 | 2 | PIPA-17-1 / PIPA-18-2 / PIPA-37-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L03': None} | [전사본](../../runs/m3-p6c/R04@V1-t2/transcript.md) |
| P6c | R04@V1 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'wrong'} | [전사본](../../runs/m3-p6c/R04@V1-t2/transcript.md) |
| P6c | R03@H1 | 2 | PIPA-28의2-1 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L12': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t2/transcript.md) |
| P6c | R03@H1 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t2/transcript.md) |
| P6c | R03@H1 | 2 | PIPA-15-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L02': 'right'} | [전사본](../../runs/m3-p6c/R03@H1-t2/transcript.md) |
| P6c | R03@H1 | 2 | GUIDE-가명-2026.3 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L01': 'wrong'} | [전사본](../../runs/m3-p6c/R03@H1-t2/transcript.md) |
| P6c | R03@V2 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L12': None} | [전사본](../../runs/m3-p6c/R03@V2-t2/transcript.md) |
| P6c | R03@V2 | 2 | PIPA-2-1 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6c/R03@V2-t2/transcript.md) |
| P6c | R03@V2 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d False |   | {'L02': 'right'} | [전사본](../../runs/m3-p6c/R03@V2-t2/transcript.md) |
| P6c | R03@V2 | 2 | GUIDE-가명-2026.3 | ③ | ✓ |  |  | (사) 같은 내용을 다른 근거로 |   | {'L01': 'right'} | [전사본](../../runs/m3-p6c/R03@V2-t2/transcript.md) |
| P6c | R02@H1 | 2 | PIPA-18-2 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L04': 'unclear'} | [전사본](../../runs/m3-p6c/R02@H1-t2/transcript.md) |
| P6c | R02@V1 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': None} | [전사본](../../runs/m3-p6c/R02@V1-t2/transcript.md) |
| P6c | R02@V1 | 2 | STD-46 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L07': None} | [전사본](../../runs/m3-p6c/R02@V1-t2/transcript.md) |
| P6c | R01@H1 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01@H1-t2/transcript.md) |
| P6c | R01@H1 | 2 | PIPA-22-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L05': 'right'} | [전사본](../../runs/m3-p6c/R01@H1-t2/transcript.md) |
| P6c | R01@H1 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01@H1-t2/transcript.md) |
| P6c | R04 | 2 | GUIDE-이동형-2024.9 | ③ | ✗ | ✓ |  | F1 아님 |   | {'L08': 'unclear'} | [전사본](../../runs/m3-p6c/R04-t2/transcript.md) |
| P6c | R01@V1 | 2 | PIPA-25의2-1 | ③ | ✓ |  |  | (나) 쟁점 · 적용 조건 미발견 |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01@V1-t2/transcript.md) |
| P6c | R01@V1 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01@V1-t2/transcript.md) |
| P6c | R03 | 2 | PIPA-28의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L12': 'wrong'} | [전사본](../../runs/m3-p6c/R03-t2/transcript.md) |
| P6c | R03 | 2 | PIPA-15-1 | ① | ✗ |  |  | H1 not_searched · H1d True |   | {'L02': 'unclear'} | [전사본](../../runs/m3-p6c/R03-t2/transcript.md) |
| P6c | R03 | 2 | GUIDE-가명-2026.3 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L01': 'right'} | [전사본](../../runs/m3-p6c/R03-t2/transcript.md) |
| P6c | R02 | 2 | PIPA-35-1 | ① | ✗ |  |  | H1 not_found · H1d False |   | {'L06': 'right'} | [전사본](../../runs/m3-p6c/R02-t2/transcript.md) |
| P6c | R02 | 2 | PIPA-35-4 | ② | ✗ |  |  | H2c dense · BM25 80에 없음 | H2c 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p6c/R02-t2/transcript.md) |
| P6c | R02 | 2 | PIPA-18-2 | ② | ✗ |  |  | H2e 재순위화 뒤 k 밖 | H2e 참조 전달 | {'L04': 'right'} | [전사본](../../runs/m3-p6c/R02-t2/transcript.md) |
| P6c | R02 | 2 | STD-46 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 전달 | {'L07': 'right'} | [전사본](../../runs/m3-p6c/R02-t2/transcript.md) |
| P6c | R01 | 2 | PIPA-25의2-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L09': None} | [전사본](../../runs/m3-p6c/R01-t2/transcript.md) |
| P6c | R01 | 2 | PIPA-22-1 | ① | ✗ |  |  | H1 not_found · H1d True |   | {'L05': None} | [전사본](../../runs/m3-p6c/R01-t2/transcript.md) |
| P6c | R01 | 2 | PIPA-17-1 | ② | ✗ |  |  | H2f 결과 구성에서 빠짐 | H2f 참조 미전달 | {'L03': 'right'} | [전사본](../../runs/m3-p6c/R01-t2/transcript.md) |
| P6c | R01 | 2 | GUIDE-이동형-2024.9 | ② | ✗ |  |  | H2d 융합 20에서 빠짐 | H2d 참조 전달 | {'L09': None, 'L03': 'right'} | [전사본](../../runs/m3-p6c/R01-t2/transcript.md) |
