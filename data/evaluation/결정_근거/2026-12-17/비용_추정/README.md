# 서버·알림장·문의 비용 계산 근거

코드·평가 원본은 제품 저장소 커밋 `ad2958df`의 Git 객체예요. 저장된 가상 평가의 호출·토큰을 재집계하며 새 모델·제품 API 호출은 0회예요. 운영 서버·제품 DB·청구액은 조회하지 않아요. `result.json`의 `code_commit`·`new_model_calls`·`product_api_calls`·`production_usage_measured`예요.

원 1곳·3개 반·반당 20명·월 22일을 가정해요. 서버는 24시간·월 730시간이에요. `result.json.scenario`예요. 월 22일을 평일 실측치로 해석하지 않아요.

## 선택한 표본과 계산식

`own-real` 제품 A의 반 마감 18건에서 모델 작성 20회·검사 20회를 모두 실행한 기록은 N02(투약 요청 포함)·N03(귀가 요청 포함)의 각 2회, 총 4건이에요. 이 조건을 만족하는 전체 기록을 써요. N02 일부 2건의 값도 비교용으로 보관해요. 동일 상황 반복이므로 실제 여러 반·여러 날짜의 사용량 표본은 아니에요. `full_four_steps`·`own_real.A.N.selected_steps`·원본 `cases.json`이에요.

업무당 비용은 `((P-C)*r + C*0.01 + O*0.50)/1e6/n`이에요. P는 캐시 포함 총입력, C는 캐시 읽기, O는 출력, n은 접수 수예요. 캐시 쓰기 수가 원본에 없어서 r=0.10 또는 0.125 두 가정을 써요. 실제 청구액의 상·하한은 아니에요. 공식 단가·캐시 문서 URL과 확인일은 아래 표에 있어요.

| 항목 | 하루 달러 | 월 달러 | 집계 키 |
|---|---:|---:|---|
| 서버 기본료 | 2.496 | 75.92 | `server` |
| 전원 작성 4기록 평균 × 3개 반 | 0.015283530000~0.016564342500 | 0.336237660000~0.364415535000 | `projection.full_four` |
| 두 항목 소계 | 2.511283530000~2.512564342500 | 76.256237660000~76.284415535000 | `subtotal_day_full_four`·`subtotal_month_full_four` |
| 전원 작성 4기록의 캐시 읽기 0 가정 | 결과 파일 참고 | 0.894306600000~1.077503625000 | `projection.full_four.per_school_month_without_cache` |

보호자 문의는 `request_types=["inquiry"]` 단계 40건·131회예요. 민원 42회와 요청 유형 없이 접수 불가인 Q11·Q17 6단계(0회)를 제외해요. 시간 초과 1회의 토큰은 없어서 청구액을 과소 추정할 수 있어요. 교직원 지시를 제외했다는 근거는 이 묶음에 없어요. `own_real.A.Q.unit`·`selected_steps`·`excluded_steps`예요.

## 원본 대조

- `own-real` A·기존 경로, `own-fixed` A·B, 공유 파이프라인 A·B의 원본 호출 로그를 각각의 `scores.json`과 건수·호출·입력·캐시·출력별로 대조해요. 모든 요청 모델과 사용량이 있는 응답 모델이 `gpt-6-luna`인지 검사해요. 사용량 없는 실패 호출은 별도로 남겨요. 계산 파일의 `summary`·`check_score`예요.
- SHA-256 체크섬·커밋·경로는 `source_manifest`예요. `3bb2032f`(다른 브랜치 통합 커밋)·`cd69b8bb`(장부 커밋)의 공유 파이프라인 채점표도 기준 커밋과 같아요.
- 제품 커밋 `9216abb4`·평가 도구 `39c6210e`는 기준 커밋의 이전 이력이에요. 작성·검사·모델 연결 다섯 파일의 Git 내용은 제품 커밋부터 같아요(`same_files_since_product_commit`). 다른 전체 파일이나 운영 성능까지 같다는 뜻은 아니에요.
- `878dff4f`·`a44ea965`는 기준 커밋의 이전 이력이 아니에요(`ancestry_to_baseline`). 별도 기록 코드의 운영 배포·DB 적용 여부는 못 함: 운영 접근 없이 확정할 수 없으며 문서 마지막 표에서 확인할 담당·주기를 정해야 해요.

## 공개 단가 원본

| 보관 파일 | 출처·확인일 |
|---|---|
| `aws_rate.json` | [AWS 서울 공식 요금표](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-northeast-2/index.csv), 2026-12-17 선택 행 보관본이에요. Linux·Shared·t3.large·시간당 $0.104예요. |
| `openai_pricing.md` | [OpenAI 공식 요금표](https://developers.openai.com/api/docs/pricing), 2026-12-17 보관본과 같은 날 공개 페이지를 대조했어요. |
| `openai_prompt_caching.md` | [프롬프트 캐시 설명](https://developers.openai.com/api/docs/guides/prompt-caching), 2026-12-17 보관본과 같은 날 공개 페이지를 대조했어요. 최소 30분 유지 쓰기는 입력의 1.25배이며 일반 입력에 중복 가산하지 않아요. |

단가 파일은 2026-12-17에 공식 페이지에서 보관한 원본이에요. [AWS T3 사양](https://aws.amazon.com/ec2/instance-types/t3/)·[추가 CPU 크레딧 요금](https://aws.amazon.com/ec2/pricing/on-demand/)도 2026-12-17 공개 페이지에서 대조했어요.

## 재현

필요한 Git 객체가 있는 제품 저장소 루트에서 실행해요. Git 원본과 이 폴더의 단가 파일만 읽고 같은 폴더의 `result.json`을 생성해요. `cost.py`는 호출량 × 단가 계산에 전원 작성 4기록 환산과 버전 대조를 포함해요.

```bash
python3 data/evaluation/결정_근거/2026-12-17/비용_추정/cost.py .
```

문서의 짧은 표시는 반올림 값이며 환산은 반올림 전 값으로 해요. 팀 문서 통합 시 이 폴더 전체를 위 상대 경로로 옮겨야 링크가 연결돼요.
