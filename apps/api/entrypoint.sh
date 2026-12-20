#!/usr/bin/env bash
set -Eeuo pipefail

# DB를 바꾸기 전에 백엔드 값과 JWT 키 등 앱 설정부터 검사해요.
python -c 'from app.core.config import settings'
if [[ "${DATA_BACKEND:-mock}" == "db" ]]; then
    DB_MIGRATION_URL="${DB_BOOTSTRAP_URL:-${DB_MIGRATION_URL:-${DATABASE_URL:-}}}" \
        python -m alembic -c apps/api/alembic.ini upgrade head
    # 기동 자식만 변환 자격을 쓴다. 앱/worker에는 DDL 자격을 전달하지 않는다.
    export DB_PROCESS_ROLE=migration
    unset DB_BOOTSTRAP_URL
    if [[ -n "${DB_APP_URL:-}" ]]; then
        python -m app.maintenance.db_prepare
    fi
    python -m app.maintenance.pii_media encrypt
    if [[ "${SEED_DEMO:-true}" != "false" ]]; then
        python -m db.seeds.demo
        # 자료 창고 가상 원 자료 66개(T20). 같은 내용은 건너뛰어서 다시 켜도 안전해요.
        python -m db.seeds.documents
        python -m db.seeds.memories
        # 지난 2주 알림장·사진·소식·요청·상담·모임·버스(가상). 있는 행은 두고 없는 것만 넣어요.
        python -m db.seeds.history
    fi
    if [[ "${QA_TOOLS:-false}" == "true" || "${QA_TOOLS:-false}" == "1" ]]; then
        python -m db.seeds.qa_orgs
    fi
fi

# 역할 분리에서는 공용 관리자 주소도 남기지 않는다. 로컬 단일 DB 설정은 유지한다.
if [[ -n "${DB_APP_URL:-}" ]]; then unset DATABASE_URL; fi

# 종료 신호를 uvicorn에 바로 전달해요. API 프로세스는 하나만 띄워요.
exec env -u DB_PROCESS_ROLE -u DB_MIGRATION_URL -u DB_MIGRATION_PASSWORD -u DB_BOOTSTRAP_URL \
    -u DB_APP_PASSWORD -u DB_BUS_PASSWORD -u DB_BACKUP_PASSWORD -u DB_SUPPORT_PASSWORD \
    -u DB_BACKUP_URL -u DB_SUPPORT_URL "$@"
