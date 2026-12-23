"""API가 요청을 받기 전에 자료 검색 모델을 읽는지 봐요. 모델은 가짜예요."""

import time
from dataclasses import replace

import anyio
import pytest

from app import main
from app.core import jobs
from app.modules.daily_notes import runner
from app.modules.documents import embedding


def start(monkeypatch, embed, backend="db"):
    """API를 띄워 요청을 받기 시작한 순간까지 걸린 초를 돌려줘요."""
    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend=backend, run_in="api"))
    monkeypatch.setattr(jobs, "run_api_maintenance", lambda: None)
    monkeypatch.setattr(runner, "requeue_daily_note_drafts", lambda stale_only: [])
    monkeypatch.setattr(embedding, "embed", embed)

    async def run():
        began = time.monotonic()
        async with main.lifespan(main.app):
            return time.monotonic() - began

    return anyio.run(run)


@pytest.mark.parametrize("backend,expected", [("db", [["준비"]]), ("mock", [])])
def test_model_is_read_before_the_first_request(monkeypatch, backend, expected):
    read = []
    start(monkeypatch, read.append, backend)
    assert read == expected


def test_api_starts_even_if_the_model_takes_too_long(monkeypatch):
    monkeypatch.setattr(main, "SEARCH_MODEL_WAIT", .05)
    done = []
    assert start(monkeypatch, lambda texts: (time.sleep(1), done.append(texts))) < .8
