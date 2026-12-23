# 한 요청이 DB 연결을 하나만 쓰면 몰릴 때 멈추지 않아요

연결을 하나 쥔 채 사용자를 확인하는 일 40개를 한꺼번에 돌려 모두 200번을 했어요. 확인할 때 연결을 하나 더 빌리면 187번이 실패했고, 쥔 연결을 그대로 쓰면 모두 끝났어요.

| 연결 최대 | 동시에 | 모두 | 전: 실패 | 전: 전체 시간 | 후: 실패 | 후: 전체 시간 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 15개 | 8개 | 40번 | 0 | 0.1초 | 0 | 0.1초 |
| 15개 | 14개 | 70번 | 0 | 0.1초 | 0 | 0.1초 |
| 15개 (지금 설정) | 40개 | 200번 | **187** | 150.1초 | **0** | 0.3초 |
| 35개 | 40개 | 200번 | **112** | 90.2초 | **0** | 0.3초 |

- 실패는 모두 연결을 30초 기다리다 난 시간 초과예요. 열다섯 개가 하나씩 쥔 채 "하나 더"를 기다리면 아무도 놓지 않아요.
- 연결을 35개로 늘려도 112번이 실패했어요. 그래서 개수를 늘리지 않고 겹쳐 빌리는 곳을 고쳤어요.
- 동시에 14개까지는 전에도 실패가 없었어요. 연결 수보다 많이 몰릴 때만 생기는 일이에요.

연결이 딱 하나뿐인 설정으로 문의 접수와 알림장 초안을 끝까지 해 보면, 전에는 시험 2개가 모두 실패했고 후에는 모두 통과했어요. 이 시험(`tests/integration/db/test_one_connection.py`)은 CI에서 계속 돌아요.

**한계**: 사용자 확인 하나만 몰아서 잰 값이에요. 실제 등원 시간에 몇 명이 한꺼번에 쓰는지, 팀 서버에서 얼마나 걸리는지는 재지 않았어요. 권한 없는 접근 기록, 주기 점검, 상담 녹음을 올릴 때의 동의 확인은 아직 연결을 따로 써요.

<details>
<summary>재는 방법과 재현</summary>

- GitHub이 빌려주는 컴퓨터(ubuntu-26.04)와 PostgreSQL 16에서 쟀어요. 전은 `ccf0b5de3` 판([실행 기록](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51024578542)), 후는 `e6aaddde0` 판([실행 기록](https://github.com/aio-final-2team/FinalProject_2Team/actions/runs/51026663113))이에요. 각각 한 번씩 쟀어요.
- [회차별 원본](results.jsonl), [재는 코드](pool_probe.py)

```bash
cp data/evaluation/결정_근거/2026-12-22/DB_연결_하나/pool_probe.py tests/integration/db/test_tmp_pool_probe.py
python -m pytest -q tests/integration/db/test_tmp_pool_probe.py   # TEST_DATABASE_URL 등은 tools/test_db.sh와 같아요
rm tests/integration/db/test_tmp_pool_probe.py
```

</details>
