"""[TEST] 보호자 얼굴 등록은 가상 JPEG와 대역 검출기로만 시험해요."""

from io import BytesIO
import json
from itertools import cycle
from math import cos, sin, tau

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest
from sqlalchemy import text

from agents.photos import faces, org_model
from app import backend
from app.core.auth import issue_token
from app.core.class_photos import pack, unpack
from app.core.db import transaction
from app.mock import seed

URL = f"/api/v1/children/{seed.CHILD}/face-enrollment"


def pose_slot(name):
    if name == "center":
        return {"slot": name, "yaw": 0., "pitch": 0.}
    direction, size = name.split("-")
    radius = .18 if size == "small" else .4
    angle = int(direction) * tau / 12
    return {"slot": name, "yaw": radius * cos(angle), "pitch": -radius * sin(angle)}


SLOTS = [pose_slot(name) for name in
         ["center"] * 6 + [f"{i}-{size}" for i in range(12) for size in ("small", "large")]]
UNIT = np.eye(512)
MARKER = "[TEST] PRIVATE-CAPTURE"


def jpeg(size=480, kind="JPEG"):
    stream = BytesIO()
    Image.new("RGB", (size, size)).save(stream, kind)
    return stream.getvalue()


def auth(actor=seed.PARENT):
    return {"Authorization": "Bearer " + issue_token(backend.users.get_user(actor))}


def upload(client, slots=SLOTS, count=30, data=jpeg(), actor=seed.PARENT):
    return client.post(URL, headers=auth(actor), data={"slots": json.dumps(slots)},
                       files=[("files", (MARKER + ".jpg", data, "image/jpeg"))] * count)


def status(client):
    response = client.get(URL, headers=auth())
    assert response.status_code == 200
    body = response.json()
    # 이유(reason)는 실패했을 때만 오는 선택 칸이에요
    assert set(body) - {"missing"} == {"status", "used", "total", "updated_at"} | ({"reason"} if body["status"] == "failed" else set())
    if "missing" in body:  # 모자란 방향은 방향 문제로 실패했을 때만, 정해진 이름만
        assert body["reason"] == "directions" and body["missing"] and set(body["missing"]) <= {"front", "right", "up", "left", "down"}
    return body


def gallery():
    with transaction() as conn:
        return conn.execute(text("SELECT id,source,embedding FROM face_gallery WHERE child_id=:child"),
                            {"child": seed.CHILD}).mappings().all()


def enrolled():
    return {g.id: unpack(g.embedding) for g in gallery() if g.source == "enrollment"}


def revoke():
    with transaction() as conn:
        conn.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item='child_face'"),
                     {"user": seed.PARENT})


def detect(embedding):
    return [faces.Face([0, 0, 100, 100], .99, embedding)]


def diverse_detector(reference=UNIT[0]):
    shots = []
    for slot in SLOTS:
        group = -1 if slot["slot"] == "center" else ((int(slot["slot"].split("-")[0]) + 1) % 12) // 3
        offset = UNIT[100 + group] * .5 if group >= 0 else 0
        emb = reference + offset
        shots.append(detect(emb / np.linalg.norm(emb)))
    found = cycle(shots)
    return lambda _: next(found)


@pytest.fixture
def client(seeded_db, monkeypatch, caplog):
    from app.main import app
    with transaction() as conn:
        conn.execute(text("UPDATE face_gallery SET embedding=:emb WHERE child_id=:child"),
                     {"child": seed.CHILD, "emb": pack(UNIT[0])})
        conn.execute(text("""INSERT INTO face_gallery(org_id,child_id,source,embedding)
            VALUES (:org,:child,'confirmed',:emb)"""), {"org": seed.ORG, "child": seed.CHILD, "emb": pack(UNIT[0])})
    monkeypatch.setattr(faces, "detect", diverse_detector())
    yield TestClient(app)
    org_model.forget(seed.ORG)
    with transaction() as conn:
        details = conn.scalars(text("SELECT detail FROM events WHERE detail->>'feature'='face_enrollment'")).all()
    assert MARKER not in json.dumps(details) + caplog.text
    assert "embedding" not in json.dumps(details)


def test_seven_directions_to_five_means_replace_and_delete(client, monkeypatch, tmp_path, caplog):
    from app.core import media
    monkeypatch.setattr(media, "save", lambda *a, **kw: pytest.fail("[TEST] 원본 저장 금지"))
    existing = {g.id for g in gallery()}
    # 정면 6장, 7방향 각 2장만 남겨요. 나머지는 무검출·다인·정면과 다른 얼굴이에요.
    directions = (11, 0, 1, 3, 5, 6, 9)
    shots = [detect(UNIT[0])] * 6
    for i in range(12):
        if i in directions:
            shots.extend(detect((UNIT[0] + UNIT[i + 1] * weight) / np.hypot(1, weight)) for weight in (.4, .6))
        else:
            shots.extend([[] if i == 2 else detect(UNIT[0]) * 2, detect(UNIT[30])])
    found = iter(shots)
    monkeypatch.setattr(faces, "detect", lambda data: next(found))
    response = upload(client)
    assert response.status_code == 202
    assert response.json() == {"status": "processing"}
    view = status(client)
    assert view == dict(status="ready", used=20, total=30, updated_at=view["updated_at"])
    assert view["updated_at"]
    first = enrolled()
    assert len(first) == 5
    for bins in ((), (11, 0, 1), (3,), (5, 6), (9,)):
        expected = np.mean([shots[6 + 2 * i + j][0].emb for i in bins for j in (0, 1)], axis=0) if bins else UNIT[0]
        assert any(np.allclose(v, expected / np.linalg.norm(expected)) for v in first.values())
    with transaction() as conn:
        details = conn.scalars(text("""SELECT detail FROM events WHERE detail->>'feature'='face_enrollment'
                                      ORDER BY id""")).all()
    assert [d["status"] for d in details] == ["processing", "ready"]
    assert details[-1]["used"] == 20 and details[-1]["total"] == 30
    assert all(set(d) <= {"feature", "child_id", "status", "used", "total", "trace_id", "reason", "consent_id", "missing"}
               for d in details)
    assert MARKER not in json.dumps(details) + caplog.text
    assert "embedding" not in json.dumps(details) + caplog.text
    monkeypatch.setattr(faces, "detect", diverse_detector())
    assert upload(client).status_code == 202
    assert status(client)["used"] == 30
    assert len(enrolled()) == 5 and not first.keys() & enrolled().keys()
    for _ in range(2):
        assert client.delete(URL, headers=auth()).status_code == 204
        assert status(client) == dict(status="none", used=0, total=0, updated_at=None)
        assert {g.id for g in gallery()} == existing


def test_only_linked_parent_with_current_consent_and_revocation_cascades(client):
    existing = {g.id for g in gallery()}
    assert upload(client).status_code == 202
    assert len(enrolled()) == 5
    revoke()
    assert {g.id for g in gallery()} == existing
    for actor, code in ((seed.PARENT, "CONSENT_REQUIRED"), (seed.PARENT_OTHER, "FORBIDDEN_ROLE"),
                        (seed.TEACHER, "FORBIDDEN_ROLE")):
        for response in (client.get(URL, headers=auth(actor)), upload(client, actor=actor),
                         client.delete(URL, headers=auth(actor))):
            assert response.status_code == 403
            assert response.json()["error"]["code"] == code


def test_withdraw_removes_enrollment(client):
    from app.maintenance.withdraw_child import run
    assert upload(client).status_code == 202
    assert len(enrolled()) == 5
    with transaction() as conn:
        run(conn, seed.CHILD)
    assert not gallery()
    assert client.get(URL, headers=auth()).status_code == 403


def test_invalid_multipart(client):
    invalid = [dict(count=29), dict(count=31), dict(data=jpeg(481)), dict(data=jpeg(kind="PNG")),
               dict(data=jpeg()[:-200]), dict(data=jpeg() + b"x" * (300 * 1024)), dict(slots=SLOTS[:-1])]
    for slot in ({"slot": "12-large"}, {"slot": "0-small"}, {"yaw": "bad"}, {"pitch": float("inf")}):
        invalid.append(dict(slots=[*SLOTS[:-1], {**SLOTS[-1], **slot}]))
    for params in invalid:
        response = upload(client, **params)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert status(client)["status"] == "none"
    assert not enrolled()


def test_failed_retry_keeps_previous_and_hides_input(client, monkeypatch, caplog):
    assert upload(client).status_code == 202
    previous = set(enrolled())
    assert len(previous) == 5
    # 19장만 남은 경우, 정면 없음, 기존 얼굴과 다름, 검출기 장애.
    def broken(_):
        raise RuntimeError(MARKER)
    mismatch = diverse_detector(UNIT[1])
    reasons, gaps = [], []
    for detector in (iter([detect(UNIT[0])] * 19 + [[]] * 11), iter([[]] * 6 + [detect(UNIT[0])] * 24),
                     iter([mismatch(None) for _ in range(30)]), None):
        monkeypatch.setattr(faces, "detect", broken if detector is None else lambda data: next(detector))
        assert upload(client).status_code == 202
        view = status(client)
        assert view["status"] == "failed"
        reasons.append(view["reason"])
        gaps.append(view.get("missing"))
        assert set(enrolled()) == previous
        assert MARKER not in caplog.text + json.dumps(view)
    # 19장뿐 → few, 정면이 하나도 없음 → 장수가 아니라 정면이 빈 것(directions+front), 다른 얼굴 → mismatch, 장애 → error
    assert reasons == ["few", "directions", "mismatch", "error"]
    assert gaps == [None, ["front"], None, None]
    with transaction() as conn:
        details = conn.scalars(text("SELECT detail FROM events WHERE detail->>'feature'='face_enrollment'")).all()
    assert any(d.get("reason") == "mismatch" for d in details)
    # 이벤트에 남는 방향은 정해진 다섯 이름뿐이에요(사진·특징값·점수는 없어요)
    assert [d["missing"] for d in details if "missing" in d] == [["front"]]
    assert all(set(d["missing"]) <= {"front", "right", "up", "left", "down"} for d in details if "missing" in d)
    assert MARKER not in json.dumps(details)


def test_busy_and_late_result_cannot_restore_deleted_or_revoked(client, monkeypatch):
    queued = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
    for cancel in (lambda: client.delete(URL, headers=auth()), revoke):
        assert upload(client).status_code == 202
        assert status(client)["status"] == "processing"
        assert upload(client).status_code == 409
        cancel()
        fn, args = queued.pop()
        fn(*args)
        assert not enrolled()


def test_cleanup_and_migration(client, alembic_config, seeded_db):
    from alembic import command
    from db.seeds.qa_orgs import DELETE_ORDER
    from tests.integration.db.test_migrations import schema_dump
    before = schema_dump()
    assert upload(client).status_code == 202
    assert len(enrolled()) == 5
    with transaction() as conn:
        for table in DELETE_ORDER:
            conn.execute(text(f"DELETE FROM {table} WHERE org_id=:org"), {"org": seed.ORG})
        assert not conn.scalar(text("SELECT count(*) FROM face_gallery WHERE org_id=:org"), {"org": seed.ORG})
        assert not conn.scalar(text("SELECT count(*) FROM events WHERE org_id=:org"), {"org": seed.ORG})
    command.downgrade(alembic_config, "0033")
    command.upgrade(alembic_config, "head")
    assert schema_dump() == before


def test_first_registration_without_any_reference(client):
    with transaction() as conn:
        conn.execute(text("DELETE FROM face_gallery WHERE child_id=:child"), {"child": seed.CHILD})
    assert upload(client).status_code == 202
    assert status(client)["status"] == "ready" and len(enrolled()) == 5


def test_revoked_job_stays_cancelled_after_fresh_consent(client, monkeypatch):
    from app.core.consents import required_items
    from app.core.constants import CONSENT_VERSION
    queued = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
    assert upload(client).status_code == 202
    revoke()
    backend.consents.agree(backend.users.get_user(seed.PARENT), required_items("parent"), CONSENT_VERSION)
    fn, args = queued.pop()
    fn(*args)
    assert not enrolled() and status(client)["status"] == "none"


def test_expired_job_cannot_overwrite_the_next_registration(client, monkeypatch):
    queued = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
    assert upload(client).status_code == 202
    with transaction() as conn:
        conn.execute(text("""UPDATE events SET created_at=now()-interval '301 seconds'
            WHERE detail->>'feature'='face_enrollment'"""))
    assert status(client)["status"] == "failed"
    assert upload(client).status_code == 202
    fn, args = queued.pop(0)
    fn(*args)
    assert not enrolled() and status(client)["status"] == "processing"
    fn, args = queued.pop(0)
    fn(*args)
    assert len(enrolled()) == 5 and status(client)["status"] == "ready"


ROOM = f"/api/v1/classrooms/{seed.CLASS_STAR}/face-enrollments"


def test_classroom_list_matches_parent_view(client, monkeypatch):
    def listed():
        response = client.get(ROOM, headers=auth(seed.TEACHER))
        assert response.status_code == 200, response.text
        return {i["child_id"]: i for i in response.json()["items"]}
    with transaction() as conn:
        everyone = {str(i) for i in conn.scalars(text("""SELECT id FROM children
            WHERE classroom_id=:room AND withdrawn_at IS NULL"""), {"room": seed.CLASS_STAR})}
    before = listed()
    assert before.keys() == everyone and {(i["status"], i["updated_at"]) for i in before.values()} == {("none", None)}
    queued = []
    with monkeypatch.context() as patch:
        patch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
        assert upload(client).status_code == 202
    for expected, change in (("processing", None), ("ready", lambda: queued[0][0](*queued[0][1])), ("none", revoke)):
        if change:
            change()
        item = listed()[str(seed.CHILD)]
        assert set(item) == {"child_id", "display_name", "status", "updated_at"} and item["status"] == expected
        if expected != "none":
            parent = status(client)
            assert (item["status"], item["updated_at"]) == (parent["status"], parent["updated_at"])
    assert sum(i["status"] != "none" for i in listed().values()) == 0


def test_classroom_list_expires_and_blocks_others(client, monkeypatch):
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda *args: None)
    assert upload(client).status_code == 202
    with transaction() as conn:
        conn.execute(text("""UPDATE events SET created_at=now()-interval '301 seconds'
            WHERE detail->>'feature'='face_enrollment'"""))
    states = {i["child_id"]: i["status"] for i in client.get(ROOM, headers=auth(seed.TEACHER)).json()["items"]}
    assert states[str(seed.CHILD)] == status(client)["status"] == "failed"
    assert status(client)["reason"] == "error"  # 정리 중에 시간이 넘으면 서버가 끝내지 못한 거예요
    assert all(set(i) == {"child_id", "display_name", "status", "updated_at"} for i in client.get(ROOM, headers=auth(seed.TEACHER)).json()["items"])
    for actor in (seed.PARENT, seed.TEACHER_OTHER, seed.TEACHER_AIDE, seed.DIRECTOR):
        response = client.get(ROOM, headers=auth(actor))
        assert response.status_code == 403 and response.json()["error"]["code"] == "FORBIDDEN_ROLE"
    with transaction() as conn:
        logs = conn.execute(text("""SELECT user_id,resource_id,result FROM access_logs
            WHERE resource_type='face_enrollment.classroom' ORDER BY created_at""")).all()
    assert (seed.TEACHER, str(seed.CLASS_STAR), "ok") in [(r.user_id, str(r.resource_id), r.result) for r in logs]
    assert sum(r.result == "denied" for r in logs) == 4
