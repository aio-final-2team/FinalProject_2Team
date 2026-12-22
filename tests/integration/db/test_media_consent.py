"""[TEST] FB-036-7·9. 가상 사진의 자동 표시와 신청 보호자 동의로 실제 DB 경로를 확인해요."""

from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from agents import consultations
from agents.photos.faces import Face
from app import backend
from app.core import class_photos, config, consultation_notes, jobs, media, note_activities
from app.core.constants import CONSENT_VERSION
from app.mock import seed
from app.modules.consultations import notes
from app.modules.photos import class_photos as photos
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.api.test_consultations import audio_upload
from tests.integration.api.test_note_activities import model_answer, suggest, suggest_photo
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_class_photos import created

# FB-035-1 results.csv의 M·after·sharp=1. 오연결 8행과 미검출·전원 동의 각 1행.
# 두 반을 한 가상 반에 한 장씩 재현해요. 숫자는 원래 번호, None은 미확정이에요.
SCENES = [
    ("sun-group-121", 4, [12, 14, None, 15]),
    ("sun-small_group-106", 4, [6, 14, 12]),
    ("group-005", 6, [3, None, None, 10, None]),
    ("small_group-012", 6, [16, 10]),
    ("sun-group-118", 6, [10, 12, 19, 17]),
    ("sun-group-121", 6, [12, 14, 1, 15]),
    ("sun-small_group-106", 6, [6, 14, 12]),
    ("sun-small_group-114", 6, [1, 12, 9]),
    ("sun-solo-024", 3, []),
    ("sun-group-121", 0, [2, 14, 13, 15]),
]


@pytest.fixture(autouse=True)
def local_media(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api", data_backend="db"))
    monkeypatch.setattr(backend, "class_photos", photos)
    monkeypatch.setattr(backend, "consultation_notes", notes)
    if hasattr(config.settings, "agent_design"):
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))


@pytest.fixture(params=SCENES, ids=[f"{name}-{size}" for name, size, _ in SCENES])
def scene(request, seeded_db):
    name, size, tags = request.param
    children = {n: seed.demo_id(f"54{n:02d}") for n in range(1, 19)}
    children[19] = seed.CHILD
    excluded = [children[n] for n in (7, 13, 18, 2, 5, 11)[:size]]
    with seeded_db.begin() as conn:
        # 기본 자료에 보호자가 없는 두 아이도 동의한 보호자와 연결해요.
        for n in (3, 17):
            conn.execute(text("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                VALUES (:org,:child,:parent,'other') ON CONFLICT DO NOTHING"""),
                dict(org=seed.ORG, child=children[n], parent=seed.PARENT_OTHER))
        for child in excluded:
            args = dict(child=child, org=seed.ORG, version=CONSENT_VERSION)
            removed = conn.execute(text("""DELETE FROM user_consents c USING child_guardians g
                WHERE g.child_id=:child AND g.org_id=:org AND (c.org_id,c.user_id)=(g.org_id,g.user_id)
                  AND c.terms_version=:version AND c.item IN ('child_face','ai_processing')"""), args)
            assert removed.rowcount == 2
            conn.execute(text("DELETE FROM face_gallery WHERE org_id=:org AND child_id=:child"), args)
    ids = [children[n] if n is not None else None for n in tags]
    assert not set(ids).intersection(excluded)
    return SimpleNamespace(name=name, size=size, ids=ids)


def test_upload_before_teacher_check(scene, db_client, monkeypatch):
    # 분류기 출력만 재현하고 동의 조회와 전송 결정은 제품 코드에 맡겨요.
    faces = [Face([20*i, 0, 20*i+10, 10], .99, [1.] + [0.] * 511) for i in range(len(scene.ids))]
    detect = Mock(return_value=(150, faces))
    monkeypatch.setattr(class_photos, "detect", detect)
    monkeypatch.setattr(class_photos, "decide", lambda found, *_: [
        dict(face=f, decision="auto" if cid else "unknown", child_id=cid, candidates=[])
        for f, cid in zip(found, scene.ids, strict=True)])
    post = AsyncMock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"),
                     json={"answers": {"answer": {"type": "noul", "noul": 0.1}}}))
    monkeypatch.setenv("TYPESAFE_API_KEY", "[TEST]")
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    photo = created(("db", db_client))
    print("[TEST] upload", scene.name, scene.size, photo["status"], "detect", detect.call_count, "Jev", post.await_count)
    if scene.size and getattr(config.settings, "agent_design", None) == "a":
        # A판은 보호자와 연결된 반 아이를 검출 전에 검사해요.
        assert (photo["status"], detect.call_count, post.await_count) == ("processing", 0, 0)
        return
    assert photo["status"] == "ready" and detect.call_count == 1
    assert len(photo["faces"]) == len(scene.ids)
    assert post.await_count == int(not scene.size and find_spec("agents.photos.jev") is not None)


def test_saved_photo_before_activity_suggestion(scene, seeded_db, db_client, monkeypatch):
    key = suggest_photo("db")
    with seeded_db.begin() as conn:
        for cid in scene.ids:
            conn.execute(text("""INSERT INTO class_photo_faces(id,org_id,photo_id,child_id,box,det,decision)
                VALUES (:id,:org,:photo,:child,'[0,0,10,10]',0.99,:decision)"""),
                dict(id=uuid4(), org=seed.ORG, photo=key, child=cid, decision="auto" if cid else "unknown"))
    provider = Mock(return_value=model_answer([key]))
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    monkeypatch.setattr(note_activities, "bounded_openai", provider)
    response = suggest(db_client, auth(seed.TEACHER), [key])
    print("[TEST] activity", scene.name, scene.size, response.status_code, "provider", provider.call_count)
    if scene.size:
        assert (response.status_code, provider.call_count) == (200, 0)
        assert response.json()["skipped_photos"][0]["photo_id"] == key
        assert response.json()["activities"] == []
    else:
        assert response.status_code == 200 and provider.call_count == 1


@pytest.mark.parametrize("case", ["missing", "previous_with_other", "unlinked", "current"])
def test_recording_requires_booking_parent(case, seeded_db, db_client, tmp_path, monkeypatch):
    ctx = SimpleNamespace(engine=seeded_db, audio=consultations.FIXTURES / "consult-01.mp3")
    ctx.bid, ctx.rid = booking(ctx)
    ctx.url = f"{BASE}/consultations/{ctx.bid}"
    with seeded_db.begin() as conn:
        args = dict(org=seed.ORG, child=seed.CHILD, parent=seed.PARENT, other=seed.PARENT_OTHER, version=CONSENT_VERSION)
        current = " WHERE org_id=:org AND user_id=:parent AND item='ai_processing' AND terms_version=:version"
        assert conn.scalar(text("SELECT count(*) FROM user_consents" + current), args) == 1
        if case == "missing":
            assert conn.execute(text("DELETE FROM user_consents" + current), args).rowcount == 1
        elif case == "previous_with_other":
            assert conn.execute(text("UPDATE user_consents SET terms_version='previous'" + current), args).rowcount == 1
            conn.execute(text("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                VALUES (:org,:child,:other,'other')"""), args)
            assert conn.scalar(text("SELECT count(*) FROM user_consents" + current), dict(args, parent=seed.PARENT_OTHER))
        elif case == "unlinked":
            assert conn.execute(text("""DELETE FROM child_guardians WHERE org_id=:org
                AND child_id=:child AND user_id=:parent"""), args).rowcount == 1

    monkeypatch.setattr(consultation_notes, "settings", replace(consultation_notes.settings, consultation_analyzer="stub"))
    save, transcribe, summarize = (Mock(wraps=fn) for fn in (media.save, consultations.transcribe, consultations.summarize))
    monkeypatch.setattr(media, "save", save)
    monkeypatch.setattr(consultations, "transcribe", transcribe)
    monkeypatch.setattr(consultations, "summarize", summarize)
    response = audio_upload(db_client, auth(seed.TEACHER), ctx)
    with seeded_db.connect() as conn:
        status = conn.scalar(text("SELECT status FROM consultation_notes WHERE booking_id=:id"), {"id": ctx.bid})
    files = sum(p.is_file() for p in (tmp_path / "consultations").rglob("*"))
    observed = (response.status_code, save.call_count, files, status, transcribe.call_count, summarize.call_count)
    print("[TEST] recording", case, "http/save/files/note/transcribe/summarize", observed)
    if case == "current":
        assert observed == (202, 1, 1, "draft", 1, 1)
    else:
        assert observed == (422, 0, 0, None, 0, 0)
        assert response.json()["error"]["details"]["field"] == "booking_id"
