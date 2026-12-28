# 두 자료가 서로 다르게 적힌 곳을 찾는 시험

새 안내에는 재롱잔치가 12월 17일, 먼저 올린 통신문에는 18일이라고 적혀 있을 때 그 한 쌍만 찾아내는지 봐요. 진짜 엇갈림을 놓치는 것과, 다른 행사 둘을 엇갈렸다고 하는 것을 따로 세요.

## 문항 50개

| 묶음 | 수 | 무엇 |
| --- | ---: | --- |
| ex3 | 13 | 옛 규칙이 틀린 것으로 확인한 두 자료의 짝(다른 행사의 참가비, 줄글로 적은 날짜 등) |
| test | 2 | 전부터 시험에 있던 겨울방학·등원 체온 |
| new | 26 | 새로 만든 표현. 엇갈림이 있는 것 13, 없는 것 13 |
| demo | 1 | 시연 원 자료 66개(`demo.json`)를 하나씩 올린다고 보고 앞선 자료 전부와 맞춤 |
| long | 8 | 시연 자료 66개 가운데 하나에 줄 하나를 묻고 새 자료 하나를 전부와 맞춤. 앞 9%부터 맨 끝까지 자리를 달리함. 엇갈림이 있는 것 6, 없는 것 2 |

모두 가상 자료예요. 정답은 `cases.json`과 `cases_long.json`의 `answer`, 합격 기준은 [PASS.md](PASS.md)와 [PASS_long.md](PASS_long.md)에 있고 재기 전에 `FREEZE.sha256`·`FREEZE_long.sha256`으로 고정했어요. 앞의 41개는 두 글을 합쳐 중앙 55자라 짧고, 실제 길이는 demo와 long이 봐요.

## 두 판과 재는 법

옛 판은 develop의 `find_conflicts`, 새 판은 앱이 쓰는 입력 만들기 → AI → 코드 검사 → 같은 엇갈림 합치기까지예요. DB만 고정 자료로 바꿔요. 문항마다 두 판을 붙여 3번, 순서를 번갈아 돌려요.

```sh
python probe.py --old <옛 코드 폴더> --new <새 코드 폴더> --out results.jsonl
python probe.py --old <옛> --new <새> --out recheck.jsonl --ids new-03 --repeat 10
python probe.py --old <옛> --new <새> --out offline.jsonl --offline   # AI를 안 부르고 입력 크기만
```

- 결과는 한 줄에 관찰 하나예요. `metrics`에 놓침(`missed`)·헛걸림(`false_alarm`)·사람에게 가는 할 일(`tasks`, 원장·담임을 나눠서), `extra`에 정답표 밖으로 나온 쌍과 원문 줄이 있어요.
- 마지막 줄 `summary.verdict`가 PASS.md 1~5번과 PASS_long.md 1·2번을 계산해요. 시연 자료에서 정답표 밖으로 나온 쌍은 여기서 모두 헛걸림으로 세고, 진짜인지는 사람이 원문을 보고 갈라요.
- 호출이 실패하면 "맞춰 보지 못했어요" 할 일로 세고 까닭을 `failures`에 적어요. 원문과 다르게 옮겨서 한 번 더 물은 횟수는 `stats.reasked`, 코드가 버린 답은 `stats.dropped`에 있어요.
- 시연 자료 한 번은 새 판 AI 호출 65번이에요(다시 물은 것은 빼고요). 자료 전체가 한 번 호출에 들어가요(가장 큰 입력은 본문 약 2만 2천 자, 줄 번호를 붙이면 3만 5천 자).

고르기 권한, 동시에 고르기, 두 자료를 같이 올리기, 되돌리기는 `tests/integration/db/test_doc_compare.py`와 `test_migrations.py`에서 봐요.
