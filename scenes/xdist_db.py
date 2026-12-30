"""[TEST] 나눠 도는 시험마다 데이터베이스·미디어 폴더를 따로 주고, 실패하면 열린 화면을 찍어 둔다."""
import os
from pathlib import Path

import psycopg
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config, parser, args):
    # conftest가 앱 설정을 읽기 전에 바꿔야 해서 가장 이른 훅을 쓴다
    wid = os.environ.get("PYTEST_XDIST_WORKER")
    if not wid:
        return
    media = Path.cwd() / f"var/media-{wid}"
    media.mkdir(parents=True, exist_ok=True)
    os.environ["MEDIA_DIR"] = str(media)
    if "TEST_DATABASE_URL" not in os.environ:
        return
    base, name = os.environ["TEST_DATABASE_URL"].rsplit("/", 1)
    name = f"{name}_{wid}"
    with psycopg.connect(os.environ["YC_ADMIN_URL"], autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name} TEMPLATE template0")
    os.environ["TEST_DATABASE_URL"] = os.environ["DATABASE_URL"] = f"{base}/{name}"


def pages(value, depth=0):
    if hasattr(value, "screenshot") and hasattr(value, "goto"):
        yield value
    elif isinstance(value, (tuple, list)) and depth < 2:
        for item in value:
            yield from pages(item, depth + 1)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    result = yield
    if call.when != "call" or not result.get_result().failed:
        return
    folder = Path(os.environ.get("FAIL_SHOTS", "var/fail-shots"))
    folder.mkdir(parents=True, exist_ok=True)
    name = "".join(c if c.isalnum() else "_" for c in item.nodeid.split("/")[-1])[-150:]
    for number, page in enumerate(p for v in item.funcargs.values() for p in pages(v)):
        try:
            page.screenshot(path=str(folder / f"{name}_{number}.png"), full_page=True, timeout=5000)
        except Exception:
            pass
