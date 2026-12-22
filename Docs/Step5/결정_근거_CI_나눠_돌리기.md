# CI 시험을 나눠 돌리기로 한 근거 · 2026-12-22

PR마다 도는 시험을 묶음으로 나눠 동시에 돌려요. 30분 제한에 걸려 끊기던 시험이 9분대에 끝나고, 빠진 시험은 없어요(T74, 시험·측정-45, [#605](https://github.com/aio-final-2team/FinalProject_2Team/pull/605)).

## 무엇을 정했나

| 정한 것 | 고른 값 | 코드 |
| --- | --- | --- |
| 나누는 수 | PostgreSQL 시험 4묶음, 공유 HTTP 시험 3묶음. 묶음마다 DB를 따로 씀 | `.github/workflows/ci.yml:64,127` |
| 나누는 방법 | 돌던 순서 그대로 앞에서부터 자름. 가장 긴 묶음이 가장 짧아지는 자리를 고름 | `tools/ci_tests.py:47-66` |
| 시험용 DB | 디스크에 저장을 확정하는 기다림을 끔. 시험이 끝나면 버리는 DB에만 적용 | `.github/workflows/ci.yml:97,160` |
| 결과 | `Tests` 하나로 모음. 하나라도 실패·취소·시간 초과면 빨강 | `.github/workflows/ci.yml:180-201` |
| 문서만 바뀐 PR | PostgreSQL·HTTP 시험을 건너뜀. 코드나 시험이 이름을 부르는 문서면 전부 돌림 | `tools/ci_tests.py:69-73` |

## 다른 안

- **제한 시간 더 늘리기**: 이미 20분에서 30분으로 늘렸는데(#583) 시험이 늘면서 다시 넘었어요. 기다리는 시간도 그대로예요.
- **시험 줄이기**: 확인하던 것을 잃어요.
- **파일을 섞어 고르게 나누기**: 묶음 길이는 더 고르게 맞출 수 있지만, 나누기 전과 같은 시험이 같은 순서로 도는지 바로 견줄 수 없어요.

## 왜

| 올린 때부터 전부 끝날 때까지 | 시간 |
| --- | ---: |
| 전: #566이 들어가기 전 성공한 실행 25번 | 13~26분 |
| 전: #566이 들어간 뒤 실행 2번([1](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51010069582) · [2](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51010871733)) | 둘 다 30분에 끊김 |
| **후: 같은 판으로 3번([실행 기록](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51010857854))** | **9분 37초 · 9분 21초 · 9분 20초** |

**시험은 빠지지 않아요.**

| 시험 이름 목록 | 전 | 후 (묶음 합) | 빠짐 | 겹침 |
| --- | ---: | ---: | ---: | ---: |
| PostgreSQL | 1,982개 | 1,982개 | 0 | 0 |
| 공유 HTTP | 2,021개 | 2,021개 | 0 | 0 |

- 시험 파일 248개를 하나씩 새 DB에서 따로 돌려도 모두 통과했어요. 앞 파일에 기대는 시험이 없어서 어디서 잘라도 돼요.
- 디스크 기다림을 끄자 같은 컴퓨터에서 PostgreSQL 시험은 21%, 공유 HTTP 시험은 8% 짧아졌어요.
- 작업 12개 중 동시에 도는 것은 최대 10개예요. 조직 한도가 20개라 PR 두 개가 겹쳐도 줄을 서지 않아요.

**실패를 놓치지 않는지도 일부러 실패시켜 봤어요.**

| 해 본 것 | 결과 |
| --- | --- |
| PostgreSQL 시험 하나를 실패시킴 | [`Tests`가 빨강](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51016565277) |
| 공유 HTTP 제한 시간을 2분으로 줄임 | [시간 초과로 취소되고 `Tests`가 빨강](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51011992911) |
| 문서만 바꿈 | [두 시험만 건너뛰고 4분 35초에 통과](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51010932952) |
| 문서와 코드를 함께 바꿈 | [작업 12개가 모두 돎](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51011522464) |

## 한계

- GitHub이 빌려주는 컴퓨터의 빠르기가 매번 달라 같은 시험도 1.5배까지 차이가 나요. 시험이 더 늘면 10분을 넘을 수 있어요. 그때는 묶음 수를 늘려요.
- **`Tests`는 아직 머지 필수 검사가 아니에요.** 필수는 `Build api image`와 `Build web image` 두 개라, 시험이 빨강이어도 머지 단추가 눌려요.
- CI가 돌리지 않는 시험이 있어요. 나누기 전에도 같았어요: 화면 시험 103개(브라우저 도구 없음), DB가 필요한 API 시험 50개(목록에 없음), 웹 시험 11개(부르는 곳 없음).

## 원자료

- 실행 기록은 위 표의 링크에 있어요. 파일별로 걸린 시간은 [ci_seconds.json](../../tools/ci_seconds.json)에 있어요.
- 나누는 코드는 [ci_tests.py](../../tools/ci_tests.py)이고, 이름과 순서가 나누기 전과 같은지는 [test_ci_tests.py](../../tests/unit/test_ci_tests.py)가 PR마다 확인해요.
