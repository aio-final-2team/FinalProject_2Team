# 로컬 관측 프로필

기본 `docker compose up`에서는 관측 서비스가 뜨지 않고 API `/metrics`는 404입니다. 관측할 때는 다음처럼 API 메트릭을 켜는 Compose 덮어쓰기 파일을 함께 사용합니다.

```sh
OPENAI_API_KEY= docker compose -f compose.yaml -f infra/monitoring/compose.monitoring.yaml --profile monitoring up -d
```

`POSTGRES_MONITOR_PASSWORD`를 실행 환경에 별도로 설정해야 PostgreSQL exporter가 연결됩니다. 비밀번호를 저장소에 쓰지 마세요. 마이그레이션 0061은 이 변수가 있을 때 모니터링 역할의 암호를 설정합니다. 기존 DB에 이미 0061이 적용됐다면 DB 관리자에게 이 역할의 암호 갱신을 요청해야 합니다.

Prometheus·exporter 포트는 호스트에 공개하지 않습니다. Grafana만 127.0.0.1에 바인딩합니다. API의 `/metrics`는 관측할 때 API 포트에서도 접근 가능하므로 팀 서버에서는 API 포트의 외부 접근 정책을 함께 확인하세요. 기본 계측값은 경로 템플릿·메서드·상태·지연 시간이며 요청 본문과 인증 헤더는 포함하지 않습니다.
