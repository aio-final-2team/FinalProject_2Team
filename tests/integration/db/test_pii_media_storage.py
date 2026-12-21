"""[TEST] 요청자 권한으로 얼굴 지정·A 상담의 현재 동의와 실제 암호문 분석."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from agents import consultations as analysis
from app import backend
from app.core import config, consultation_notes, media
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.mock import seed, store
from app.modules.consultations import preparation
from app.modules.orchestration.interfaces import Incident, WorkItem
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_class_photos import photo_env as photo_env, created, auth
from tests.integration.db.test_pii_e3_review import revoke


@pytest.mark.parametrize("reason", ["inactive", "scope"])
@pytest.mark.parametrize("requester", [seed.DIRECTOR, seed.TEACHER_OTHER])
@pytest.mark.parametrize("design", ["legacy", "a"])
def test_current_requester_assigns_after_uploader_leaves(photo_env, monkeypatch, reason, requester, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    photo = created(photo_env)
    if photo_env[0] == "mock":
        state = store.state()
        # 같은 반의 동료 교사로 배정해요.
        original = next(row for row in state.classroom_staff if row.user_id == seed.TEACHER)
        state.classroom_staff.append(replace(original, user_id=seed.TEACHER_OTHER))
    else:
        with transaction() as conn:
            conn.execute(text("INSERT INTO classroom_staff(org_id,classroom_id,user_id) VALUES (:org,:room,:uid) ON CONFLICT DO NOTHING"),
                         dict(org=seed.ORG, room=seed.CLASS_STAR, uid=seed.TEACHER_OTHER))
    revoke(photo_env[0], seed.TEACHER, reason)
    # 특징값이 없어 사진을 다시 읽는 경로까지 통과해야 해요.
    pid, fid = UUID(photo["id"]), UUID(photo["faces"][0]["id"])
    if photo_env[0] == "mock":
        store.state().class_photo_faces[fid]["embedding"] = None
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE class_photo_faces SET embedding=NULL WHERE id=:id"), dict(id=fid))
    response = photo_env[1].patch(f"/api/v1/class-photos/{pid}/faces/{fid}",
                                headers=auth(requester), json={"child_id": str(seed.CHILD)})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("revoked", [False, True])
def test_a_summary_reads_encrypted_audio_only_after_current_consent(seeded_db, monkeypatch, tmp_path, revoked):
    from app.core import users
    from app.modules.consents import consents
    from app.modules.consultations import notes
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "consents", consents)
    monkeypatch.setattr(backend, "consultation_notes", notes)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    bid, _ = booking(SimpleNamespace(engine=seeded_db))
    teacher = users.get_member(seed.TEACHER)
    # upload()는 config 모듈의 설정을 사용해 A 배정을 기록해요.
    result = consultation_notes.upload(teacher, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    key = result["id"]
    with transaction() as conn:
        scope = preparation._scope(conn, seed.ORG, bid)
    incident = Incident(seed.ORG, key, "consult_summary", key, 1, None, scope, str(key))
    item = WorkItem(1, "consult_summary")
    if revoked:
        with transaction() as conn:
            conn.execute(text("DELETE FROM user_consents WHERE user_id=:id AND item='child_face' AND terms_version=:version"),
                         dict(id=seed.PARENT, version=CONSENT_VERSION))
        def no_read(*args, **kwargs):
            pytest.fail("[TEST] 현재 동의 없이 음성을 복호화하면 안 돼요")
        monkeypatch.setattr(media, "read", no_read)
        with pytest.raises((PermissionError, ApiError)):
            preparation.summarize_consultation(incident, item)
    else:
        preparation.summarize_consultation(incident, item)
        with transaction() as conn:
            assert conn.scalar(text("SELECT status FROM consultation_notes WHERE id=:id"), dict(id=key)) == "draft"


def test_database_verify_runs_in_read_only_transaction(seeded_db):
    from app.maintenance.pii_rotate import rotate_database
    with seeded_db.begin() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        assert rotate_database(conn, verify=True)["verified"] > 0


def test_authorization_reuses_connection_without_nested_pool_checkout(seeded_db, monkeypatch, tmp_path):
    from app.core import users
    from app.modules.consents import consents
    from app.modules.consultations import notes
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "consents", consents)
    monkeypatch.setattr(backend, "consultation_notes", notes)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    bid, _ = booking(SimpleNamespace(engine=seeded_db))
    result = consultation_notes.upload(users.get_member(seed.TEACHER), bid,
                                      (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    def forbidden():
        pytest.fail("[TEST] 기존 연결 안에서 두 번째 연결을 열면 안 돼요")
    with transaction() as conn:
        note = dict(conn.execute(text("SELECT * FROM consultation_notes WHERE id=:id"),
                                 dict(id=result["id"])).mappings().one())
        monkeypatch.setattr(users, "_transaction", forbidden)
        monkeypatch.setattr(consents, "transaction", forbidden)
        notes.authorize(conn, note)


def test_a_photo_reads_encrypted_file_and_gallery_with_fixture_detector(seeded_db, monkeypatch, tmp_path):
    from datetime import date
    from app.core import class_photos as rules, users
    from app.modules.photos import class_photos
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    data = media.clean(seed.profile_photo(seed.CHILD).read_bytes())
    photo = class_photos.create(users.get_member(seed.TEACHER), seed.CLASS_STAR, date(2026, 11, 30),
                                [(data, media.inspect(data), [])])[0]
    class_photos.run(photo["id"])
    with transaction() as conn:
        row = conn.execute(text("SELECT storage_path,status FROM class_photos WHERE id=:id"),
                           dict(id=photo["id"])).mappings().one()
        assert row["status"] in ("ready", "blurry")
        assert media.read(row["storage_path"], field="media.class_photo") == data
        gallery = conn.scalar(text("SELECT embedding FROM face_gallery WHERE child_id=:child LIMIT 1"),
                              dict(child=seed.CHILD))
        assert len(rules.open_embedding(gallery, table="face_gallery")) == 2048
        assert conn.scalar(text("SELECT count(*) FROM class_photo_faces WHERE photo_id=:id"),
                           dict(id=photo["id"])) > 0
