#!/usr/bin/env bash
set -Eeuo pipefail
evidence_dir="$(cd "$(dirname "$0")" && pwd)"
: "${MEASURE_WT:?측정 작업 트리 필요}"
: "${SHARED_TESTDB:?공용 시험 DB 래퍼 필요}"
if [ -e "${TEST_PRIORITY_FILE:?시험 우선순위 파일 경로 필요}" ]; then
  echo '[TEST] 다른 갈래의 우선 시험이 있어 시작하지 않아요.'; exit 75
fi
mkdir -p "$MEASURE_WT/.p1n11199"
cp "$evidence_dir/measure.py" "$MEASURE_WT/.p1n11199/test_one.py"
P1N3_OUT="$evidence_dir" bash "$SHARED_TESTDB" "$MEASURE_WT" .p1n11199/test_one.py -q -s
