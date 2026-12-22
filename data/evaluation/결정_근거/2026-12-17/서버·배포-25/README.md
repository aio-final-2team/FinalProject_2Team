서버와 작업자가 같은 영속 캐시를 쓰는 설정은 이미 받은 파일의 재다운로드를 줄이는 공식 캐시 원리와 맞아요. [출처 확인](results.json)

```mermaid
flowchart TD
  A["서버의 검색"] --> C["공유 모델 캐시"]
  B["작업자의 검색"] --> C
  C --> D["같은 파일 재사용"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 기준 판 설정 | 서버·작업자에 hf_cache 하나가 연결돼요. | [원본](results.json) |
| 공식 캐시 원리 | 이미 받은 변경 없는 파일을 재사용해요. | [원본](results.json) |
| 배포 기록 | 공유 전 중복 저장을 발견했다는 변경 설명이 있어요. | [원본](results.json) |
| 배포 전후 받은 바이트·첫 검색 시간 | 새로 측정하지 않았어요. | [원본](results.json) |

**근거** A `compose.yaml:75,109,177` · [공식 캐시 안내](https://huggingface.co/docs/huggingface_hub/guides/manage-cache) · [공유 결정과 관찰 기록](https://github.com/aio-final-2team/FinalProject_2Team/pull/508) · 확인 날짜 2026-12-17 · [응답 지문](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

공식 문서는 공유 캐시에서 받은 파일을 재사용한다고 설명해요. 기준 판은 두 서비스에 같은 볼륨을 연결해요. 변경 기록에 있는 중복 저장 용량은 작성자의 당시 관찰이며 새로 측정한 전송 절감량이 아니에요. 같은 모델이라도 파일 판이 달라지거나 캐시가 사라지면 다시 받을 수 있어요. 가벼운 확인 범위를 지키려고 모델 전체를 새로 받거나 배포하지 않았어요. 실제 전송량과 첫 검색 지연은 태웅이 다음 승인된 배포에서 확인해요. [설정·출처 확인 코드](collect.py) · [당시 변경 본문](pr-record.json)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
python3 data/evaluation/결정_근거/2026-12-17/서버·배포-25/collect.py --repo "$PWD" --out data/evaluation/결정_근거/2026-12-17 --row 25
```

</details>
