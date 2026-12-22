"""[TEST] 상담 신청 보호자의 현재 가입 요건을 원본 음성 저장 전에 확인해요."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from agents import consultations
from app import backend
from app.core import consultation_notes, jobs, media, users
from app.core.auth import issue_token
from app.core.consents import required_items
from app.core.constants import CONSENT_VERSION
from app.mock import seed
from app.modules.consultations import notes
from tests.integration.api.test_consultation_reminders import booking

BASE = "/api/v1"


@pytest.fixture
def recording_context(seeded_db, db_client, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(backend, "consultation_notes", notes)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api", data_backend="db"))
    monkeypatch.setattr(consultation_notes, "settings", replace(consultation_notes.settings, consultation_analyzer="stub"))
    ctx = SimpleNamespace(engine=seeded_db, root=tmp_path, client=db_client)
    ctx.bid, _ = booking(ctx)
    ctx.url = f"{BASE}/consultations/{ctx.bid}/recordings"
    ctx.headers = {uid: {"Authorization": "Bearer " + issue_token(users.get_user(uid))}
                   for uid in (seed.TEACHER, seed.PARENT)}
    with seeded_db.begin() as connection:
        # 다른 보호자가 현재 전부 동의해도 신청한 보호자의 누락을 대신하지 못해요.
        connection.execute(text("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
            VALUES (:org,:child,:other,'other')"""),
            {"org": seed.ORG, "child": seed.CHILD, "other": seed.PARENT_OTHER})
    assert backend.consents.get(users.get_user(seed.PARENT_OTHER))["complete"]
    ctx.save = Mock(wraps=media.save)
    ctx.dispatch = Mock(wraps=jobs.dispatch)
    ctx.transcribe = Mock(wraps=consultations.transcribe)
    ctx.summarize = Mock(wraps=consultations.summarize)
    for module, name, spy in ((media, "save", ctx.save), (jobs, "dispatch", ctx.dispatch),
                              (consultations, "transcribe", ctx.transcribe), (consultations, "summarize", ctx.summarize)):
        monkeypatch.setattr(module, name, spy)
    return ctx


def upload(ctx):
    return ctx.client.post(ctx.url, headers=ctx.headers[seed.TEACHER],
        files={"file": ("[TEST].mp3", (consultations.FIXTURES / "consult-01.mp3").read_bytes(), "audio/mpeg")})


def observed(ctx, response):
    with ctx.engine.connect() as connection:
        status = connection.scalar(text("SELECT status FROM consultation_notes WHERE booking_id=:id"), {"id": ctx.bid})
    return (response.status_code, ctx.save.call_count, sum(p.is_file() for p in ctx.root.rglob("*")), status,
            ctx.dispatch.call_count, ctx.transcribe.call_count, ctx.summarize.call_count)


@pytest.mark.parametrize("state", ["missing", "previous"])
def test_parent_signup_requirements_block_before_audio_save(recording_context, state):
    ctx = recording_context
    for item in required_items("parent"):
        args = {"org": seed.ORG, "parent": seed.PARENT, "item": item, "version": CONSENT_VERSION}
        with ctx.engine.begin() as connection:
            original = dict(connection.execute(text("""SELECT * FROM user_consents WHERE org_id=:org
                AND user_id=:parent AND item=:item AND terms_version=:version"""), args).mappings().one())
            if state == "missing":
                changed = connection.execute(text("""DELETE FROM user_consents WHERE org_id=:org
                    AND user_id=:parent AND item=:item AND terms_version=:version"""), args)
            else:
                changed = connection.execute(text("""UPDATE user_consents SET terms_version='previous' WHERE org_id=:org
                    AND user_id=:parent AND item=:item AND terms_version=:version"""), args)
            assert changed.rowcount == 1
        # 철회 전에 발급된 토큰은 인증되지만 현재 가입 요건은 미완료로 나와야 해요.
        consent = ctx.client.get(BASE + "/consents", headers=ctx.headers[seed.PARENT])
        assert consent.status_code == 200 and consent.json()["complete"] is False
        response = upload(ctx)
        actual = observed(ctx, response)
        expected = (422, 0, 0, None, 0, 0, 0)
        print("[TEST] recording", state, item, "http/save/files/note/dispatch/transcribe/summarize", actual)
        assert actual == expected, f"{state}/{item}: 원본 음성은 접수 단계에서 막아야 해요"
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"
        assert response.json()["error"]["details"]["field"] == "booking_id"
        with ctx.engine.begin() as connection:
            if state == "missing":
                connection.execute(text("""INSERT INTO user_consents(id,org_id,user_id,item,terms_version,agreed_at)
                    VALUES (:id,:org_id,:user_id,:item,:terms_version,:agreed_at)"""), original)
            else:
                connection.execute(text("UPDATE user_consents SET terms_version=:terms_version WHERE id=:id"), original)


def test_complete_parent_keeps_existing_recording_flow(recording_context):
    ctx = recording_context
    assert backend.consents.get(users.get_user(seed.PARENT))["complete"]
    response = upload(ctx)
    actual = observed(ctx, response)
    print("[TEST] recording current http/save/files/note/dispatch/transcribe/summarize", actual)
    assert actual == (202, 1, 1, "draft", 1, 1, 1)
    assert response.json()["status"] == "pending"
