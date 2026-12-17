성주가 12월 15일 앱 식별자·SDK·백업 설정을 함께 관리하려고 안드로이드 프로젝트를 넣었어요. 실제 설치 성공을 뜻하지 않아요. [결정 기록](decision.json)

```mermaid
flowchart TD
  A["같은 앱 설정"] --> B["웹 빌드 포함"]
  B --> C["HTTPS 내부 주소"]
  C --> D["SDK별 서명·설치 확인"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 결정한 사람·날짜 | 성주, 2026-12-15 변경 본문 | [원본](results.json) |
| 설정 | 최소 SDK 24·목표 36, 혼합 콘텐츠 끔 | [원본](results.json) |
| 서명 빌드·설치 | 당시 기록도 미확인이고 실제 기기 대조는 못 했어요. | [원본](results.json) |
| 백업 끔의 한계 | 일부 Android 12 이상 제조사 기기는 기기 간 이전이 남을 수 있어요. | [원본](results.json) |

**근거** [성주의 설정 통일 결정](https://github.com/aio-final-2team/FinalProject_2Team/pull/543) · A `apps/web/capacitor.config.ts:8-18` · `apps/web/android/variables.gradle:2-4` · `apps/web/android/app/src/main/AndroidManifest.xml:5` · [설정 공식 문서](https://capacitorjs.com/docs/v8/config) · [백업 속성의 한계](https://developer.android.com/guide/topics/manifest/application-element#allowbackup) · 확인 날짜 2026-12-17

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

변경 작성자는 성주이며, 본문은 앱 식별자·SDK·백업 설정을 모두 같은 값으로 빌드하려는 이유를 직접 적었어요. 공식 설정 문서의 HTTPS 내부 주소·혼합 콘텐츠 기본값과 맞아요. 개발용 외부 주소 설정은 기준 판의 설정 객체에 없어요. 설치 도구·실제 기기가 준비되지 않아 SDK 24·36에서 설치·로그인·업데이트를 비교하지 못했어요. 백업 끔을 모든 제조사의 기기 간 이전 차단으로 설명하지 않아요. 성주가 서명 빌드와 두 SDK의 설치·로그인·업데이트, 제조사별 이전 동작을 확인해요. [실행 환경·설정 확인](results.json) · [변경 본문](pr-record.json) · [확인 코드](collect.py)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
python3 data/evaluation/결정_근거/2026-12-17/서버·배포-26/collect.py --repo "$PWD" --out data/evaluation/결정_근거/2026-12-17 --row 26
```

</details>
