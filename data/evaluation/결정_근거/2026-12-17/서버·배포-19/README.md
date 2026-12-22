별도 프로젝트와 빈 복구 DB는 공식 안내와 맞고, 빈 대기열은 과거 작업의 재실행을 막으려는 복구 절차예요. 복구 훈련 성과는 아직 없어요. [출처 확인](results.json)

```mermaid
flowchart TD
  A["보존한 원 환경"] --> B["백업 선택"]
  B --> C["별도 프로젝트·이미지"]
  C --> D["빈 DB·대기열"]
  D --> E["시드 전에 행 수 비교"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 프로젝트 분리 | 서로 다른 환경을 격리하는 공식 사용법이에요. | [원본](results.json) |
| 빈 DB 복원 | DB 복원 안내에서 권하는 초기 상태예요. | [원본](results.json) |
| 빈 대기열·별도 이미지 | 제품 복구 절차가 정한 추가 조건이에요. | [원본](results.json) |
| 세 백업의 복구·중복 작업 수 | 실행하지 않았어요. | [원본](results.json) |

**근거** A `Docs/Step5/T66_배포_아키텍처.md:150-177` · [프로젝트 이름의 격리 목적](https://docs.docker.com/compose/how-tos/project-name/) · [DB dump 복원](https://www.postgresql.org/docs/16/backup-dump.html) · 확인 날짜 2026-12-17 · [출처 응답 지문](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

공식 자료는 환경 분리와 빈 DB 복원의 이유를 뒷받침해요. 같은 프로젝트 이름을 쓰지 않는다는 이유만으로 이미지 태그나 외부 자원까지 자동 분리됐다고 보지는 않아요. 제품 문서는 이미지 이름도 따로 정하고, 시드 전에 행 수를 맞추며, 복구용 대기열은 비워 두도록 해요. 공용 시험 래퍼의 기존 복원 시험은 전용 컨테이너 변수가 없어 건너뛰도록 되어 있어요. 운영 이미지·볼륨·대기열을 새로 띄우는 전체 훈련은 실행하지 않았어요. 태웅이 별도 복구 환경에서 가상 백업 세 개의 상태별 행 수와 중복 작업 수·소요 시간을 확인해요. A `tests/integration/db/test_backup_restore.py:55-60` · [설정과 출처 확인 코드](collect.py)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
python3 data/evaluation/결정_근거/2026-12-17/서버·배포-19/collect.py --repo "$PWD" --out data/evaluation/결정_근거/2026-12-17 --row 19
```

</details>
