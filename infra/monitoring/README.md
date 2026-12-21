# 로컬 관측 프로필

기본 `docker compose up`에서는 관측 서비스가 뜨지 않고 API `/metrics`는 404이며 DB의 `auto_explain`도 꺼져 있습니다. 관측할 때는 API 메트릭과 DB `auto_explain`을 켜는 Compose 덮어쓰기 파일을 함께 사용합니다. DB 기동 명령이 바뀌므로 기본 실행과 관측 실행을 전환할 때 DB 컨테이너가 다시 만들어집니다.

`POSTGRES_MONITOR_PASSWORD`를 실행 환경에 별도로 설정해야 PostgreSQL exporter가 연결됩니다. 비밀번호를 저장소에 쓰지 마세요. 관측 프로필을 켤 때 DB와 API를 먼저 띄우고, 다음 SQL을 **한 번** 실행한 뒤 나머지 관측 서비스를 띄웁니다. SQL은 다시 실행해도 안전합니다.

```sh
OPENAI_API_KEY= docker compose -f compose.yaml -f infra/monitoring/compose.monitoring.yaml --profile monitoring up -d db api redis
docker compose exec -T db psql -U "${POSTGRES_USER:-yuchion}" -d "${POSTGRES_DB:-yuchion}" -v ON_ERROR_STOP=1 -v monitor_password="$POSTGRES_MONITOR_PASSWORD" -f - < infra/monitoring/pg_monitor_init.sql
OPENAI_API_KEY= docker compose -f compose.yaml -f infra/monitoring/compose.monitoring.yaml --profile monitoring up -d --no-build prometheus grafana node-exporter cadvisor postgres-exporter celery-exporter
```

관측 SQL은 앱 마이그레이션에 넣지 않으므로 기본 실행에서는 앱의 `public` 표·뷰와 마이그레이션 판 번호가 그대로입니다.

관측 실행의 `auto_explain` 계획에는 바인드 값이 보일 수 있습니다. 관측 DB 로그를 공유하거나 보관할 때 값이 포함되는지 확인하세요.

Prometheus·exporter 포트는 호스트에 공개하지 않습니다. Grafana만 127.0.0.1에 바인딩합니다. API의 `/metrics`는 관측할 때 API 포트에서도 접근 가능하므로 팀 서버에서는 API 포트의 외부 접근 정책을 함께 확인하세요. 기본 계측값은 경로 템플릿·메서드·상태·지연 시간이며 요청 본문과 인증 헤더는 포함하지 않습니다.
