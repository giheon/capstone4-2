# 2026-12-09 본 측정 도중 노트북 잠자기와 실행기 재시작

## 무슨 일

1. **잠자기:** 05:34:12Z(KST 14:34:12)에 덮개를 닫아 잠자기에 들어갔고, 06:03:53Z에 깨어났다(`pmset -g log`). 이 30분 동안 실행 3개가 멈춰 있었다. 그중 2개(bd51 · 44fc)는 깨어난 뒤 정상으로 끝나 기록됐다.
2. **메모리:** 깨어난 뒤 실행기 프로세스의 메모리 사용량(footprint)이 10 GB였고, 스왑은 8~10 GB를 썼다. 시스템 부하는 44였다.
3. **재시작 1 (06:09Z):** 사용자가 "멀티프로세싱 검토해서 빨리"를 요청했다. 실행기를 내리고 프로세스 2개(조건 3개씩) × 동시 2로 다시 띄웠다.
   - 두 프로세스가 동시에 시작하면서, 중단된 실행을 PAUSED로 표시하는 정리(`RunManager._load`, recover)가 같은 임시 파일 이름으로 부딪쳤다. 그래서 A가 시작하자마자 죽었다(`../../logs/main-v6-A.crash.out`). A만 다시 띄웠다.
   - 다시 띄운 A의 정리가 B의 실행 중인 실행 2개의 `case.json`을 한 번 PAUSED로 덮어썼다. B가 메모리의 상태로 곧 다시 써서 실행은 계속됐다.
4. **판단 잘못과 재시작 2 (06:13Z):** 새로 띄운 프로세스가 시작 직후 각각 7.7 GB · 8.4 GB였다. 메모리는 쌓여서 늘어난 게 아니라 처음 모델을 올릴 때부터 이만큼이었다. 두 프로세스가 되자 스왑이 14 GB(남은 0.9 GB)까지 찼다. 둘 다 내리고 프로세스 하나 × 동시 3(원래 설정)으로 다시 띄웠다(`../../logs/main-v6-c.log`).
   - 멀티프로세싱은 속도를 올리지 못했다. 병목은 CPU가 아니라 메모리였다. 이 기계(16 GB)에서는 프로세스 하나 × 동시 3이 맞다.

## 버린 실행 (측정값에 넣지 않음, 다시 돈다)

두 번의 재시작 때 끝나지 않은 실행들이다. 결과를 보고 고른 것이 아니라, 실행기를 내린 시점에 돌고 있었기 때문에 버렸다. label 파일에 기록되지 않았으므로 실행기가 같은 일정을 새 실행으로 다시 돈다.

| 실행 | 멈춘 단계 | 분석가 비용 |
|---|---|---|
| eval_1209052855_320e | verify_output (잠자기 동안 실행 중) | $0.2226 |
| eval_1209060559_d8f2 | 실행 중 | $0.1474 |
| eval_1209060645_e0fe | verify_output | $0.1769 |
| eval_1209061053_80bf | verify_output | $0.1366 |
| eval_1209061053_cc2b | verify_output | $0.1858 |
| eval_1209061131_02df | 실행 중 | $0.1172 |
| eval_1209061131_6769 | 실행 중 | $0.2180 |
| **합계** | | **$1.2045** |

- 실행 폴더는 지우지 않았다.
- 실행기의 `--spent-before`는 9.10에서 10.31로 올렸다(9.10 + 1.2045, 응답기 몇 센트 포함 반올림).

## 다시 시작한 명령 (06:14Z, 남은 35회)

```
cd backend && R=$PWD/../experiments/privframe-rag-v1/analyst-m3/38-records && \
nohup uv run --no-sync --group models privframe-eval fork-run \
  privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \
  privframe-rag-v1/R01@V1 privframe-rag-v1/R01@H1 privframe-rag-v1/R02@V1 privframe-rag-v1/R02@H1 \
  privframe-rag-v1/R03@V1 privframe-rag-v1/R03@V2 privframe-rag-v1/R03@H1 privframe-rag-v1/R04@V1 \
  --bases $R/setup/bases.json --profile service-yolo-plate-fusion-v6 \
  --arm m3-m2a=m2a --arm m3-p1=m2a-p1 --arm m3-p2=m2a-p2 --arm m3-p3=m2a-p3 --arm m3-p4=m2a-p4 --arm m3-p5=m2a-p5 \
  --turns 2 --parallel 3 --max-usd 71 --spent-before 10.31 \
  --log $R/measurement/logs/main-v6-c.log --yes > $R/measurement/logs/main-v6-c.out 2>&1 &
```

- 진행 기록은 `main-v6.log`(1~109번째)와 `main-v6-c.log`(나머지)로 나뉜다. `main-v6-A.log` · `main-v6-B.log`에는 끝난 실행이 없다.
- 맥이 저절로 잠들지 않도록 `caffeinate -i -w <pid>`를 걸었다. 배터리로 쓰는 중에 덮개를 닫으면 이것으로도 막을 수 없다.

## 측정에 미치는 영향

- 잠자기 동안 멈췄다가 끝난 2회(bd51 · 44fc)는 그대로 쓴다. 분석가 호출 중에 잠든 것이 아니다(bd51은 출력 검증 중, 44fc는 시작 직후). 기록의 `seconds`(벽시계)에는 잠든 시간이 들어 있으므로 시간 지표에서는 이 둘을 표시한다.
- 일정 순서가 바뀐 것은 없다. 남은 일정은 계획의 순서대로 처음부터 다시 돈다.
- 실행 사이에 상태를 넘기지 않으므로, 재시작 자체가 결과에 주는 영향은 없다.
