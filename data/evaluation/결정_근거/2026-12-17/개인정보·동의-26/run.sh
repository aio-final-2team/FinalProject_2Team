#!/usr/bin/env bash
set -euo pipefail
runner="${1:?공용 시험 DB 실행기를 첫 인자로 넣어 주세요.}"
base=$(cd -- "$(dirname -- "$0")" && pwd)
cp -- "$base/test_p26.py" tests/integration/api/test_p26.py
export SHARED_MOCK=1
LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1 bash "$runner" "$PWD" tests/integration/api/test_p26.py -k 'mock and not db' -q -p no:cacheprovider --tb=short
