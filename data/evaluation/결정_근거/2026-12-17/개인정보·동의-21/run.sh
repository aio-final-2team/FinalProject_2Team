#!/usr/bin/env bash
set -euo pipefail
runner="${1:?공용 시험 DB 실행기를 첫 인자로 넣어 주세요.}"
base=$(cd -- "$(dirname -- "$0")" && pwd)
cp -- "$base/test_p21.py" tests/integration/db/test_p21.py
LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1 bash "$runner" "$PWD" tests/integration/db/test_p21.py -q -p no:cacheprovider --tb=short
