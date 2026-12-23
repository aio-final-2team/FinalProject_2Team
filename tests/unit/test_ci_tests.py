"""CI에서 시험을 나눠 돌려도 하나도 빠지지 않고 순서가 그대로인지 확인해요."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from tools import ci_tests

ROOT = Path(__file__).resolve().parents[2]


def collect(*targets: str) -> list[str]:
    env = os.environ | {"DATA_BACKEND": "mock"}
    result = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", *targets],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    return [line for line in result.stdout.splitlines() if "::" in line]


def test_parts_run_the_same_tests_in_the_same_order():
    names = [name for kind in ("db", "http") for part in ci_tests.split(ci_tests.test_files(kind), {}, 5) for name in part]
    whole = collect("tests/integration/db", *ci_tests.test_files("http"))
    assert whole and collect(*names) == whole


def test_split_keeps_every_file_and_balances_time():
    files = [f"test_{number}.py" for number in range(6)]
    seconds = {"test_0.py": 50, "test_1.py": 10, "test_2.py": 10, "test_3.py": 10, "test_4.py": 20}
    # 시간을 모르는 test_5.py는 평균(20초)으로 봐요.
    assert ci_tests.split(files, seconds, 2) == [files[:2], files[2:]]
    for total in range(1, 7):
        parts = ci_tests.split(files, seconds, total)
        assert len(parts) == total and all(parts) and sum(parts, []) == files
    for broken, total in ((files, 0), (files, 7), (files + files[:1], 2), ([], 1)):
        with pytest.raises(SystemExit):
            ci_tests.split(broken, seconds, total)


@pytest.mark.parametrize("names,expected", [
    (["Docs/Step5/안내.md", "Docs/새 문서.md"], True),
    (["Docs/Step5/안내.md", "apps/api/app/main.py"], False),
    (["Docs/Step2/db_schema_draft.sql"], False),
    (["Docs/그림.png"], False),
    (["README.md"], False),
    (["agents/prompts/common.md"], False),
    (["Docs/Step2/API_설계_문서.md"], False),  # 시험이 읽는 문서
    ([], False),
])
def test_only_unread_documents_skip_database_tests(names, expected):
    assert ci_tests.docs_only(names, '(ROOT / "Docs/Step2/API_설계_문서.md").read_text()') is expected


@pytest.mark.parametrize("nodeid,reason,missing", [
    ("tests/integration/api/test_new.py::test_a[db]", f"Skipped: {ci_tests.NO_DB} DB 시험을 건너뛰어요.", True),
    ("tests/unit/test_new.py::test_a", f"Skipped: {ci_tests.NO_DB} DB 시험을 건너뛰어요.", True),
    ("tests/integration/api/test_auth.py::test_a[db]", f"Skipped: {ci_tests.NO_DB} DB 시험을 건너뛰어요.", False),
    ("tests/integration/db/test_cards.py::test_a", f"Skipped: {ci_tests.NO_DB} DB 시험을 건너뛰어요.", False),
    ("tests/integration/api/test_new.py::test_a", "Skipped: 다른 이유", False),
])
def test_database_test_outside_the_ci_list_is_reported(nodeid, reason, missing):
    assert bool(ci_tests.missing_from_db_jobs(nodeid, reason)) is missing
    assert ci_tests.NO_DB in (ROOT / "tests/conftest.py").read_text(encoding="utf-8")
