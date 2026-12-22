#!/usr/bin/env bash
set -Eeuo pipefail
wrapper="${1:?공용 시험 서버 래퍼 경로가 필요해요}"
wt="${2:?A 기준 판 작업 폴더가 필요해요}"
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$wt"
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false
unset OPENAI_API_KEY LLM_MODEL_SUPERVISOR EMBEDDING_MODEL
env systemd-run --scope -q -p CPUQuota=200% -p CPUWeight=20 nice -n 10 bash "$wrapper" "$wt" "$here/measure.py" -k test_concurrent_replacement -q -s 2>&1 | sed -u 's/^/[TEST] /'
