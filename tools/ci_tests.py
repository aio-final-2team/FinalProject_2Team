"""CI의 DB·공유 HTTP 시험을 지금 순서 그대로 이어진 구간으로 잘라, 맡은 구간만 돌려요.

    python tools/ci_tests.py db 1 3        # PostgreSQL 시험을 3구간으로 자른 첫 구간
    python tools/ci_tests.py http 2 2      # 공유 HTTP 시험을 2구간으로 자른 둘째 구간
    python tools/ci_tests.py changes       # 이번 PR에 시험을 전부 돌려야 하는지(full=true|false)

순서를 섞지 않아요. 새 시험 파일은 자동으로 들어가고, tools/ci_seconds.json에 시간이 없으면 평균값으로 봐요.
"""

from functools import cache
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
SECONDS = ROOT / "tools/ci_seconds.json"
NO_DB = "TEST_DATABASE_URL이 없어"  # tests/conftest.py의 db_engine이 건너뛸 때 쓰는 말이에요.


def test_files(kind: str) -> list[str]:
    """지금 CI가 도는 파일을 도는 순서대로 돌려줘요."""
    if kind == "db":  # python -m pytest tests/integration/db 와 같은 파일·같은 순서
        return [str(path.relative_to(ROOT)) for path in sorted((ROOT / "tests/integration/db").glob("test_*.py"))]
    if kind == "http":  # 목록은 tools/test_db.sh 한 곳에서 관리해요. 로컬과 CI가 같은 파일을 돌려요.
        command = (ROOT / "tools/test_db.sh").read_text(encoding="utf-8").split("\nDATA_BACKEND=mock python -m pytest", 1)[1]
        return re.findall(r"tests/integration/api/\w+\.py", command)
    raise SystemExit(f"db나 http만 돼요: {kind}")


@cache
def files_with_database() -> frozenset[str]:
    return frozenset(test_files("db") + test_files("http"))


def missing_from_db_jobs(nodeid: str, reason: str) -> str | None:
    """DB가 없어 건너뛴 시험인데 DB가 있는 CI 작업에서도 안 도는 파일이면 알려 줄 말을 돌려줘요."""
    name = nodeid.split("::", 1)[0]
    if NO_DB not in reason or name in files_with_database():
        return None
    return f"{name}은 DB가 필요한데 CI의 어느 DB 작업에서도 돌지 않아요. tools/test_db.sh의 공유 HTTP 목록에 적어 주세요."


def split(files: list[str], seconds: dict[str, float], total: int) -> list[list[str]]:
    """제일 긴 구간이 가장 짧아지게 앞에서부터 잘라요. 하나라도 빠지거나 겹치거나 비면 멈춰요."""
    if len(set(files)) != len(files) or not 1 <= total <= len(files):
        raise SystemExit(f"나눌 수 없어요: 파일 {len(files)}개(겹침 {len(files) - len(set(files))}개), 구간 {total}개")
    known = [seconds[name] for name in files if name in seconds]
    average = sum(known) / len(known) if known else 1.0
    cost = [seconds.get(name, average) for name in files]
    # best[k][i] = 앞 i개를 k구간으로 자를 때 제일 긴 구간의 시간과 마지막 자른 자리
    best = [{0: (0.0, 0)}]
    for part in range(1, total + 1):
        best.append({end: min((max(best[-1][cut][0], sum(cost[cut:end])), cut) for cut in best[-1] if cut < end)
                     for end in range(part, len(files) + 1)})
    parts, end = [], len(files)
    for part in range(total, 0, -1):
        cut = best[part][end][1]
        parts.insert(0, files[cut:end])
        end = cut
    if [name for part in parts for name in part] != files or not all(parts):
        raise SystemExit("나눈 구간을 이으면 원래 목록과 달라요")
    return parts


def docs_only(names: list[str], code: str) -> bool:
    """바뀐 파일이 전부 문서(Docs 아래 .md)이고 코드·시험이 이름을 부르지 않는 문서일 때만 참이에요."""
    names = [unicodedata.normalize("NFC", name) for name in names]
    return bool(names) and all(name.startswith("Docs/") and name.endswith(".md") and name.rsplit("/", 1)[1] not in code
                               for name in names)


def changed_files() -> list[str]:
    """PR을 합친 커밋(부모 둘)에서 base와 달라진 파일이에요. 옮긴 파일은 옛 이름과 새 이름을 모두 봐요."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    if len(git("rev-list", "--parents", "-n", "1", "HEAD").split()) != 3:
        raise ValueError("PR을 합친 커밋이 아니에요")
    return [name for name in git("diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD").split("\0") if name]


def main(args: list[str]) -> None:
    if args == ["changes"]:
        try:
            names = changed_files()
            web = any(name.startswith("apps/web/") or name in (".github/workflows/ci.yml", "tools/ci_tests.py") for name in names)
            code = "\n".join(path.read_text(encoding="utf-8") for folder in ("tests", "apps/api", "agents", "db")
                             for path in (ROOT / folder).rglob("*.py"))
            full = not docs_only(names, unicodedata.normalize("NFC", code))
            print(f"바뀐 파일 {len(names)}개", *names[:50], sep="\n  ", file=sys.stderr)
        except Exception as error:  # 바뀐 파일을 확실히 모르면 전부 돌려요.
            print(f"바뀐 파일을 알 수 없어 전부 돌려요: {error}", file=sys.stderr)
            full = True
            web = True
        print(f"web={str(web).lower()}")
        print(f"full={str(full).lower()}", file=sys.stderr)
        print(f"full={str(full).lower()}")
        return
    kind, part, total = args[0], int(args[1]), int(args[2])
    parts = split(test_files(kind), json.loads(SECONDS.read_text(encoding="utf-8")), total)
    if not 1 <= part <= total:
        raise SystemExit(f"구간은 1~{total}이에요: {part}")
    for number, names in enumerate(parts, 1):
        print(f"{number}/{total}: {len(names)}개 {names[0]} ~ {names[-1]}", flush=True)
    os.chdir(ROOT)
    os.execv(sys.executable, [sys.executable, "-m", "pytest", "-q", "-rs", "--durations=20", *parts[part - 1]])


if __name__ == "__main__":
    main(sys.argv[1:])
