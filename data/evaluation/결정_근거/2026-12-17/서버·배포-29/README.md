유효 시간은 대기 중 오래된 점검을 거르는 설정이에요. 이미 실행 중인 점검과 다음 점검의 겹침은 막아 주지 않아요. [공식 안내와 기준 값](results.json)

```mermaid
flowchart TD
  A["정기 점검 전달"] --> B{"받을 때 만료"}
  B -->|예| C["실행하지 않음"]
  B -->|아니요| D["점검 시작"]
  D --> E["실행 중 겹침은 별도 확인"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 카드·초안 점검 | 전송 300초·유효 290초 | [원본](results.json) |
| 나머지 네 점검 | 전송 60초·유효 55초 | [원본](results.json) |
| 만료 메시지 | 작업자가 받을 때 만료됐으면 실행하지 않아요. | [원본](results.json) |
| 실행 중 겹침 | 주기만으로 막히지 않아 잠금 등 별도 조치가 필요해요. | [원본](results.json) |
| 실제 정체의 만료 수·처리 지연 | 재지 않았어요. | [원본](results.json) |

**근거** A `apps/api/app/worker.py:22-31` · [작업 만료](https://docs.celeryq.dev/en/v5.6.0/userguide/calling.html#expiration) · [정기 작업의 겹침](https://docs.celeryq.dev/en/v5.6.0/userguide/periodic-tasks.html#entries) · 확인 날짜 2026-12-17 · [출처 응답 지문](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

초 단위 expires는 전송 시각 기준이에요. 공식 안내는 만료된 메시지를 받으면 취소 상태로 표시하며, 앞 작업이 끝나기 전에 다음 작업이 시작되면 정기 작업도 겹칠 수 있다고 설명해요. 300·290초와 60·55초의 차이가 실제 최적 여유인지는 이 자료로 판단하지 않아요. 태웅이 별도 시험 대기열에서 유효 시간 전후의 대기를 주고 만료 건수·점검 간격·실행 중 겹침을 대조해요. [설정·출처 확인 코드](collect.py)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
python3 data/evaluation/결정_근거/2026-12-17/서버·배포-29/collect.py --repo "$PWD" --out data/evaluation/결정_근거/2026-12-17 --row 29
```

</details>
