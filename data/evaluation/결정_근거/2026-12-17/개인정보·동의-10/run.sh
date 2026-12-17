#!/bin/bash
set -euo pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
key=$(python -c 'import secrets; print(secrets.token_hex(16))')
cluster=$(docker run --pull=never --detach --tmpfs /var/lib/postgresql/data --publish 127.0.0.1::5432 -e POSTGRES_PASSWORD="$key" -e POSTGRES_DB=ledger_test pgvector/pgvector:pg16)
trap 'docker rm -fv "$cluster" >/dev/null' EXIT
port=$(docker port "$cluster" 5432/tcp | head -1)
export DATABASE_URL="postgresql+psycopg://postgres:$key@$port/ledger_test"
for i in {1..60}; do
    if docker exec "$cluster" pg_isready -h 127.0.0.1 -U postgres -d ledger_test >/dev/null; then
        python "$(dirname "$0")/measure.py"
        exit 0
    fi
    sleep 0.5
done
exit 1
