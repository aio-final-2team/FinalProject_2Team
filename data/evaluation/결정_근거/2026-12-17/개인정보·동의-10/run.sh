#!/usr/bin/env bash
set -euo pipefail
: "${YUCHION_TESTDB_WRAPPER:?공용 DB 시험 래퍼 경로를 지정해요}"
: "${YUCHION_TEST_PRIORITY_FILE:?우선 시험 표 경로를 지정해요}"
while [[ -e "$YUCHION_TEST_PRIORITY_FILE" ]]; do
  echo "[TEST] 우선 시험이 끝날 때까지 기다려요"
  sleep 10
done
export PYTHONPATH="$PWD:$PWD/apps/api" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
exec bash "$YUCHION_TESTDB_WRAPPER" "$PWD" --import-mode=importlib -q -s "$(dirname "$0")/test_measure.py"
