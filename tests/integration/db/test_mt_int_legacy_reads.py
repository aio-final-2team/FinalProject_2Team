"""[TEST] legacy 대화 기록은 실패를 격리하고 ID·수량·지문만 남겨요."""

import json
import logging
from dataclasses import replace

import pytest

from app.core import config
from app.core.log_policy import fingerprint
from app.mock import seed
from app.modules.memories import records
from app.modules.requests import commands, redraft
from tests.integration.db.test_cards import BASE, auth, create


@pytest.fixture
def legacy_request(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    rid, _ = create(db_client, "inquiry")
    return rid


def read_dialogue(engine, rid):
    with engine.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        return redraft.conversation(conn, req)


def test_legacy_dialogue_record_failure_keeps_response_and_state(
        db_client, seeded_db, monkeypatch, caplog, legacy_request):
    rid = legacy_request
    url, headers = f"{BASE}/requests/{rid}", auth(seed.PARENT)
    expected_dialogue = read_dialogue(seeded_db, rid)
    before = db_client.get(url, headers=headers)
    calls = []

    def broken_sink(*args, **kwargs):
        calls.append(True)
        raise RuntimeError("[TEST] 기록 저장 실패 원문비밀")

    monkeypatch.setattr(records.log, "info", broken_sink)
    assert read_dialogue(seeded_db, rid) == expected_dialogue
    after = db_client.get(url, headers=headers)
    assert calls == [True]
    assert after.status_code == before.status_code == 200
    assert after.json() == before.json()
    assert "기록 실패 step=dialogue_read error_type=RuntimeError" in caplog.text
    assert "원문비밀" not in caplog.text


@pytest.mark.parametrize("level", ["basic", "debug"])
def test_legacy_dialogue_record_contains_only_metadata(
        seeded_db, monkeypatch, caplog, legacy_request, level):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=level))
    caplog.set_level(logging.INFO, logger=records.__name__)
    body, _ = read_dialogue(seeded_db, legacy_request)
    entries = [r for r in caplog.records if r.name == records.__name__ and "read_messages=" in r.msg]
    assert len(entries) == 1
    detail = entries[0].__dict__.get("detail")
    assert detail == dict(request_id=str(legacy_request), read_messages=1,
                          input_chars=len(body), **fingerprint(body))
    assert "[TEST] 일반 요청" not in json.dumps(detail, ensure_ascii=False)
    assert body not in str(entries[0].__dict__)
    assert "[TEST] 일반 요청" not in caplog.text
