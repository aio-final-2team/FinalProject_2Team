#!/usr/bin/env bash
set -euo pipefail
runner="${1:?공용 시험 DB 실행기를 첫 인자로 넣어 주세요.}"
base=$(cd -- "$(dirname -- "$0")" && pwd)
cp -- "$base/test_s14.py" tests/integration/api/test_s14.py
LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1 bash "$runner" "$PWD" tests/integration/api/test_s14.py -k db -q -p no:cacheprovider --tb=short
