"""[TEST] 교사 사진 정리의 같은 HTTP 계약을 mock·임시 DB에서 검사해요."""

from dataclasses import replace
from datetime import date
import json
from io import BytesIO
from uuid import UUID, uuid4

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from agents.photos import org_model
from app import backend
from app.core import class_photos as rules, config, jobs, media
from app.core.auth import issue_token
from app.core.constants import CONSENT_VERSION, MAX_PHOTO_BYTES
from app.core.db import transaction
from app.mock import seed, store
from app.modules.daily_notes import notes
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem
from app.modules.photos import ports, review
from tests.integration.api.helpers import err

BASE = "/api/v1"
ROOT = f"{BASE}/classrooms/{seed.CLASS_STAR}/class-photos"
DAY = "2026-11-30"
OTHER = seed.demo_id("503")
PHOTO = seed.profile_photo(seed.CHILD).read_bytes()
VECTORS = np.eye(512)
DETECT = rules.faces.detect


def test_seed_gallery_includes_profile_and_side_for_each_new_sun_child():
    expected = {seed.demo_id(f"55{n:02d}") for n in range(1, 20)}
    rows = [(child, source) for child, source, _ in rules.seed_gallery() if child in expected]
    assert len(rows) == 38
    assert set(rows) == {(child, source) for child in expected for source in ("profile", "side")}


def encoded_photo(kind):
    output = BytesIO()
    with Image.open(BytesIO(PHOTO)) as image:
        image.save(output, kind)
    return output.getvalue()


@pytest.fixture(params=["mock", "db"])
def photo_env(request, monkeypatch, tmp_path):
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.consents import consents
        from app.modules.photos import class_photos
    else:
        store.reset()
        users = store
        from app.mock import consents, class_photos
    for name, module in (("users", users), ("consents", consents), ("class_photos", class_photos)):
        monkeypatch.setattr(backend, name, module)
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0])])
    for child, embedding in ((seed.CHILD, VECTORS[0]), (OTHER, VECTORS[1]), (seed.CHILD_OTHER, VECTORS[2])):
        if request.param == "mock":
            for g in store.state().face_gallery.values():
                if g["child_id"] == child:
                    g["embedding"] = rules.pack(embedding)
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE face_gallery SET embedding=:emb WHERE child_id=:child"),
                                   {"emb": rules.pack(embedding), "child": child})
    from app import main
    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend="mock"))
    with TestClient(main.app) as client:
        yield request.param, client
    org_model.forget(seed.ORG)


def auth(user=seed.TEACHER):
    return {"Authorization": "Bearer " + issue_token(backend.users.get_user(user))}


def upload(env, count=1, data=PHOTO, actor=seed.TEACHER):
    return env[1].post(ROOT, params={"taken_on": DAY}, headers=auth(actor),
                       files=[("files", ("[TEST].jpg", data, "image/jpeg")) for _ in range(count)])


def listing(env):
    response = env[1].get(ROOT, params={"taken_on": DAY}, headers=auth())
    assert response.status_code == 200, response.text
    return response.json()


def created(env):
    response = upload(env)
    assert response.status_code == 201, response.text
    return next(p for p in listing(env)["items"] if p["id"] == response.json()["items"][0]["id"])


def assign(env, photo, child):
    return env[1].patch(f"{BASE}/class-photos/{photo['id']}/faces/{photo['faces'][0]['id']}",
                        json={"child_id": str(child) if child else None}, headers=auth())


def publish(env, photos, day=DAY, actor=seed.TEACHER):
    return env[1].post(ROOT + "/publish", params={"taken_on": day}, headers=auth(actor), json={"photo_ids": photos})


def gallery(env, child=seed.CHILD):
    if env[0] == "mock":
        return [g for g in store.state().face_gallery.values() if g["child_id"] == child]
    with transaction() as connection:
        return [dict(g) for g in connection.execute(text("SELECT * FROM face_gallery WHERE child_id=:child"),
                                                   {"child": child}).mappings()]


def change_face(env, photo, **changes):
    face_id = UUID(photo["faces"][0]["id"])
    if env[0] == "mock":
        store.state().class_photo_faces[face_id].update(changes)
    else:
        columns = [f"{key}=:swap_{key}" for key in changes]
        values = {f"swap_{key}": value for key, value in changes.items()} | {"id": face_id}
        if "candidates" in changes:
            columns = [c.replace(":swap_candidates", "CAST(:swap_candidates AS jsonb)") for c in columns]
            values["swap_candidates"] = json.dumps(changes["candidates"])
        with transaction() as conn:
            conn.execute(text(f"UPDATE class_photo_faces SET {','.join(columns)} WHERE id=:id"), values)


def complete_photo_roster(env):
    if env[0] == "mock":
        for child in store.state().children.values():
            if child.classroom_id == seed.CLASS_STAR and not child.guardian_ids:
                child.guardian_ids.append(seed.PARENT_OTHER)
    else:
        with transaction() as conn:
            conn.execute(text("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                SELECT org_id,id,:parent,'other' FROM children c WHERE classroom_id=:room
                AND NOT EXISTS (SELECT FROM child_guardians g WHERE g.child_id=c.id)"""),
                dict(parent=seed.PARENT_OTHER, room=seed.CLASS_STAR))


def remove_photo_reference(env, child=OTHER):
    if env[0] == "mock":
        state = store.state()
        state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["child_id"] != child}
    else:
        with transaction() as conn:
            conn.execute(text("DELETE FROM face_gallery WHERE child_id=:child"), dict(child=child))


def blocked_faces(env, photo):
    response = publish(env, [photo["id"]])
    err(response, 409, "INVALID_TRANSITION")
    faces = response.json()["error"]["details"]["faces"]
    assert [(f["photo_id"], f["face_id"]) for f in faces] == [(photo["id"], photo["faces"][0]["id"])]
    return faces


def test_publish_review_missing_reference_tag_and_candidate(photo_env):
    complete_photo_roster(photo_env)
    photos = [created(photo_env), created(photo_env)]
    remove_photo_reference(photo_env)
    change_face(photo_env, photos[0], child_id=OTHER)
    assert blocked_faces(photo_env, photos[0])[0]["reason"] == "FACE_REFERENCE_MISSING"
    change_face(photo_env, photos[1], child_id=None, decision="ambiguous",
                candidates=[dict(child_id=str(seed.CHILD), percent=44)])
    if photo_env[0] == "mock":
        store.state().consents.pop((seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION))
    else:
        revoke("child_face")
    assert blocked_faces(photo_env, photos[1])[0]["reason"] == "FACE_REFERENCE_MISSING"


def test_publish_review_ambiguous_and_incomplete_automatic_tags(photo_env):
    complete_photo_roster(photo_env)
    ambiguous, automatic = created(photo_env), created(photo_env)
    change_face(photo_env, ambiguous, child_id=None, decision="ambiguous",
                candidates=[dict(child_id=str(seed.CHILD), percent=44)])
    assert blocked_faces(photo_env, ambiguous)[0]["reason"] == "FACE_AUTO_UNCERTAIN"
    change_face(photo_env, automatic, candidates=[])
    remove_photo_reference(photo_env)
    assert blocked_faces(photo_env, automatic)[0]["reason"] == "FACE_AUTO_UNCERTAIN"


def test_publish_review_only_class_teacher_assignment_clears_check(photo_env):
    photo = created(photo_env)
    for actor in (seed.TEACHER_OTHER, seed.DIRECTOR):
        change_face(photo_env, photo, decided_by=actor)
        blocked_faces(photo_env, photo)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photo["id"]]).status_code == 200
    change_face(photo_env, photo, decided_by=None)
    assert publish(photo_env, [photo["id"]]).status_code == 200
    unknown = created(photo_env)
    assert assign(photo_env, unknown, None).status_code == 200
    assert publish(photo_env, [unknown["id"]]).status_code == 200


def test_publish_review_trusted_automatic_and_no_faces_still_publish(photo_env, monkeypatch):
    complete_photo_roster(photo_env)
    photo = created(photo_env)
    if photo_env[0] == "mock":
        store.state().consents.pop((seed.ORG, seed.PARENT, "ai_processing", CONSENT_VERSION))
    else:
        revoke("ai_processing")
    assert publish(photo_env, [photo["id"]]).status_code == 200
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    empty = created(photo_env)
    assert empty["faces"] == []
    assert publish(photo_env, [empty["id"]]).status_code == 200


def test_publish_review_wrong_child_never_appears_in_parent_album(photo_env):
    photo = created(photo_env)
    change_face(photo_env, photo, child_id=OTHER)
    blocked_faces(photo_env, photo)
    client = photo_env[1]
    assert client.get(BASE + "/class-photos", headers=auth(seed.PARENT_OTHER)).json() == {"items": []}
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photo["id"]]).status_code == 200
    assert client.get(BASE + "/class-photos", headers=auth(seed.PARENT_OTHER)).json() == {"items": []}
    assert [p["id"] for p in client.get(BASE + "/class-photos", headers=auth(seed.PARENT)).json()["items"]] == [photo["id"]]


def test_publish_review_mixed_batch_is_atomic_and_can_exclude_blocked(photo_env):
    safe, unsafe, second = created(photo_env), created(photo_env), created(photo_env)
    assert assign(photo_env, safe, seed.CHILD).status_code == 200
    response = publish(photo_env, [safe["id"], unsafe["id"], second["id"]])
    err(response, 409, "INVALID_TRANSITION")
    assert {f["photo_id"] for f in response.json()["error"]["details"]["faces"]} == {unsafe["id"], second["id"]}
    assert all(p["status"] != "published" for p in listing(photo_env)["items"])
    assert publish(photo_env, [safe["id"]]).status_code == 200
    blocked_faces(photo_env, unsafe)


def test_class_photo_upload_runs_and_groups_before_teacher_publish(photo_env):
    response = upload(photo_env)
    assert response.status_code == 201 and response.json()["items"][0]["status"] == "processing"
    day = listing(photo_env)
    assert day["items"][0]["faces"][0]["child_id"] == str(seed.CHILD)
    assert day["children"] == [{"child_id": str(seed.CHILD), "photo_ids": [day["items"][0]["id"]]}]
    assert photo_env[1].get(BASE + "/class-photos", headers=auth(seed.PARENT)).json() == {"items": []}
    err(photo_env[1].get(day["items"][0]["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")


def test_class_photo_upload_stores_metadata_free_jpeg_and_reports_clean_size(photo_env):
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 274: 6, 34853: {1: "N", 2: (37., 30., 0.)}})
    output = BytesIO()
    Image.new("RGB", (16, 12), "blue").save(output, "JPEG", exif=exif)
    original = output.getvalue()
    response = upload(photo_env, data=original)
    assert response.status_code == 201, response.text
    photo = response.json()["items"][0]
    saved = backend.class_photos.file(backend.users.get_user(seed.TEACHER), UUID(photo["id"]))
    data = media.path(saved["storage_path"]).read_bytes()
    assert dict(Image.open(BytesIO(data)).getexif()) == {274: 6}
    assert data == media.strip_metadata(original) and len(data) < len(original)
    assert photo["size_bytes"] == saved["size_bytes"] == len(data)
    assert saved["sha256"] == media.inspect(data)["sha256"]
    assert photo_env[1].get(photo["file_url"], headers=auth()).content == data


def test_class_photo_review_confirm_retrains_next_photo(photo_env, monkeypatch):
    embedding = .35 * VECTORS[0] + .3 * VECTORS[1] + np.sqrt(1 - .35**2 - .3**2) * VECTORS[3]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, embedding)])
    photo = created(photo_env)
    review = listing(photo_env)["review"]
    assert review and review[0]["candidates"][0]["child_id"] == str(seed.CHILD)
    assert 0 <= review[0]["candidates"][0]["percent"] <= 100
    face = photo["faces"][0]
    assert face["decision"] == "ambiguous" and face["child_id"] is None
    assert stored_embedding(photo_env, face["id"]) is None
    before = len(gallery(photo_env))
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert stored_embedding(photo_env, face["id"]) == rules.pack(embedding)
    learned = [g for g in gallery(photo_env) if g["source_face_id"] == UUID(face["id"])]
    assert [bytes(g["embedding"]) for g in learned] == [rules.pack(embedding)]
    assert len(gallery(photo_env)) == before + 1
    next_photo = created(photo_env)
    assert next_photo["faces"][0]["decision"] == "auto"
    assert next_photo["faces"][0]["child_id"] == str(seed.CHILD)


def test_class_photo_correction_removes_confirmed_training_and_family_access(photo_env):
    photo = created(photo_env)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photo["id"]]).status_code == 200
    assert photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT)).status_code == 200
    assert assign(photo_env, photo, None).status_code == 200
    assert not any(g["source"] == "confirmed" for g in gallery(photo_env))
    err(photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")
    if photo_env[0] == "mock":
        events = [e.detail for e in store.state().events if e.action == "class_photo_face_decided"]
    else:
        with transaction() as connection:
            events = list(connection.scalars(text("SELECT detail FROM events WHERE action='class_photo_face_decided' ORDER BY id")))
    assert events[-1]["before"] == str(seed.CHILD) and events[-1]["child_id"] is None


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_class_photo_parent_gets_original_with_other_and_unknown_faces(photo_env, monkeypatch, kind):
    data = encoded_photo(kind)
    boxes = [[10, 10, 100, 100], [150, 10, 260, 100], [10, 170, 120, 280]]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face(box, .99, VECTORS[i]) for i, box in zip((0, 1, 3), boxes)])
    response = upload(photo_env, data=data)
    assert response.status_code == 201, response.text
    photo = next(p for p in listing(photo_env)["items"] if p["id"] == response.json()["items"][0]["id"])
    own_face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
    assert assign(photo_env, {**photo, "faces": [own_face]}, OTHER).status_code == 409
    for face in photo["faces"]:
        if face["child_id"]:
            assert assign(photo_env, {**photo, "faces": [face]}, face["child_id"]).status_code == 200
    assert publish(photo_env, [photo["id"]], actor=seed.DIRECTOR).status_code == 200
    response = photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT))
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    assert response.content == data
    assert response.headers["content-type"] == f"image/{kind.lower()}"
    assert int(response.headers["content-length"]) == len(data)
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == "inline"
    for actor in (seed.PARENT, seed.PARENT_OTHER, seed.TEACHER, seed.DIRECTOR):
        response = photo_env[1].get(photo["file_url"], headers=auth(actor))
        assert response.status_code == 200 and response.content == data
    family = photo_env[1].get(BASE + "/class-photos", headers=auth(seed.PARENT)).json()["items"]
    assert len(family) == 1 and "faces" not in family[0] and "storage_path" not in family[0]


def test_class_photo_permissions_cover_every_read_and_write(photo_env):
    photo = created(photo_env)
    client = photo_env[1]
    assert upload(photo_env, actor=seed.PARENT).status_code == 403
    assert upload(photo_env, actor=seed.TEACHER_OTHER).status_code == 404
    assert client.get(ROOT, params={"taken_on": DAY}, headers=auth(seed.PARENT)).status_code == 403
    assert client.get(ROOT, params={"taken_on": DAY}, headers=auth(seed.TEACHER_OTHER)).status_code == 404
    assert publish(photo_env, [photo["id"]], actor=seed.TEACHER_OTHER).status_code == 404
    face_url = f"{BASE}/class-photos/{photo['id']}/faces/{photo['faces'][0]['id']}"
    for actor, expected in ((seed.PARENT, 403), (seed.TEACHER_OTHER, 404)):
        assert client.patch(face_url, headers=auth(actor), json={"child_id": None}).status_code == expected
    assert client.get(photo["file_url"], headers=auth(seed.TEACHER_OTHER)).status_code == 404
    assert client.get(photo["file_url"]).status_code == 401
    foreign = seed.ORG
    if photo_env[0] == "mock":
        foreign = uuid4()
        store.state().users[seed.DIRECTOR].org_id = foreign
    else:
        # 같은 원의 자료가 있어도 다른 원 토큰에는 404예요.
        foreign = uuid4()
        with transaction() as connection:
            connection.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"), {"id": foreign})
            connection.execute(text("INSERT INTO users(id,org_id,role,login_id,display_name,password_hash) "
                                    "VALUES (:id,:org,'director',:login,'[TEST] 원장','unused')"),
                               {"id": foreign, "org": foreign, "login": str(foreign)})
    assert client.get(photo["file_url"], headers=auth(seed.DIRECTOR if photo_env[0] == "mock" else foreign)).status_code == 404


def test_class_photo_consent_and_classroom_exclude_faces_and_manual_tags(photo_env):
    if photo_env[0] == "mock":
        store.state().consents.pop((seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION))
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM user_consents WHERE user_id=:id AND item='child_face'"), {"id": seed.PARENT})
    photo = created(photo_env)
    assert all(c["child_id"] != str(seed.CHILD) for f in photo["faces"] for c in f["candidates"])
    assert photo["faces"][0]["child_id"] != str(seed.CHILD)
    assert assign(photo_env, photo, seed.CHILD).status_code == 422
    assert assign(photo_env, photo, seed.CHILD_OTHER).status_code == 422


def test_class_photo_upload_checks_entire_batch_and_twenty_photo_limit(photo_env):
    for count, data in ((21, PHOTO), (1, b"pretend.jpg"), (1, b"\xff\xd8\xffbroken"),
                        (1, PHOTO + b"x" * MAX_PHOTO_BYTES)):
        assert upload(photo_env, count=count, data=data).status_code == 422
        assert listing(photo_env)["items"] == []
    assert photo_env[1].post(ROOT, params={"taken_on": DAY}, headers=auth()).status_code == 422
    assert len(upload(photo_env, count=20).json()["items"]) == 20


def test_class_photo_publish_is_atomic_and_wrong_day_is_not_visible(photo_env):
    photo = created(photo_env)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photo["id"], str(uuid4())]).status_code == 404
    assert listing(photo_env)["items"][0]["status"] != "published"
    assert publish(photo_env, [photo["id"]], day="2026-11-29").status_code == 404
    assert publish(photo_env, [photo["id"]]).status_code == 200


def test_class_photo_queue_uses_ids_and_repeated_job_does_not_duplicate_faces(photo_env, monkeypatch):
    photo = created(photo_env)
    backend.class_photos.run(UUID(photo["id"]))
    assert len(listing(photo_env)["items"][0]["faces"]) == 1
    from fastapi import BackgroundTasks
    tasks = BackgroundTasks()
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
    jobs.dispatch("class_photo", UUID(photo["id"]), tasks)
    assert len(tasks.tasks) == 1 and tasks.tasks[0].args == ("class_photo", UUID(photo["id"]))
    from app import worker
    queued = []
    monkeypatch.setattr(worker.class_photo, "apply_async", lambda **kw: queued.append(kw))
    jobs.publish("class_photo", UUID(photo["id"]))
    assert queued == [{"args": [photo["id"]], "retry": False}]
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    analyze = rules.analyze
    def fail(*args):
        raise RuntimeError("[TEST] 정리 실패")
    monkeypatch.setattr(rules, "analyze", fail)
    response = upload(photo_env)
    assert response.status_code == 201
    pending_id = response.json()["items"][0]["id"]
    assert publish(photo_env, [pending_id]).status_code == 409
    monkeypatch.setattr(rules, "analyze", analyze)
    if photo_env[0] == "db":
        # 방금 올린 사진은 첫 전달이 맡아요. 5분이 지나야 주기 점검이 다시 보내고, 하루 넘게 실패한 사진은 더 안 보내요
        assert UUID(pending_id) not in backend.class_photos.pending()
        for age, listed in (("6 minutes", True), ("25 hours", False), ("6 minutes", True)):
            with transaction() as connection:
                connection.execute(text("UPDATE class_photos SET created_at=now()-CAST(:age AS interval) WHERE id=:id"),
                                   {"age": age, "id": pending_id})
            assert (UUID(pending_id) in backend.class_photos.pending()) is listed
    backend.class_photos.run(UUID(pending_id))
    assert next(p for p in listing(photo_env)["items"] if p["id"] == pending_id)["status"] != "processing"


@pytest.mark.parametrize("changed", [None, "consent", "gallery"])
def test_class_photo_is_judged_again_only_when_something_changed_meanwhile(photo_env, monkeypatch, changed):
    if photo_env[0] == "mock":
        pytest.skip("앞 판정을 다시 쓰는 건 DB 경로뿐이에요.")
    from app.modules.photos import class_photos

    judged, analyze, status = [], rules.analyze, class_photos.photo_status
    monkeypatch.setattr(rules, "analyze", lambda *args, **kwargs: judged.append(1) or analyze(*args, **kwargs))

    def meanwhile(*args, **kwargs):
        # 첫 판정이 끝나고 저장하기 전이에요
        with transaction() as connection:
            if changed == "consent":
                connection.execute(text("""DELETE FROM user_consents WHERE item='child_face' AND user_id IN
                    (SELECT user_id FROM child_guardians WHERE child_id=:child)"""), {"child": seed.CHILD})
            if changed == "gallery":
                connection.execute(text("DELETE FROM face_gallery WHERE child_id=:child"), {"child": seed.CHILD})
        return status(*args, **kwargs)

    monkeypatch.setattr(class_photos, "photo_status", meanwhile)
    face, = created(photo_env)["faces"]
    assert len(judged) == (2 if changed else 1)
    assert (face["child_id"], face["decision"] == "auto") == ((None, False) if changed else (str(seed.CHILD), True))


def test_class_photo_withdraw_erases_gallery_tags_candidates_and_cached_model(photo_env):
    photo = created(photo_env)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photo["id"]]).status_code == 200
    created(photo_env)
    assert seed.ORG in org_model._cache
    if photo_env[0] == "mock":
        backend.class_photos.withdraw(seed.CHILD)
    else:
        from app.maintenance.withdraw_child import withdraw
        withdraw(seed.CHILD, apply=True)
        from db.seeds.demo import seed_demo
        with transaction() as connection:
            seed_demo(connection)
    assert not gallery(photo_env) and seed.ORG not in org_model._cache
    assert all(f["child_id"] != str(seed.CHILD) for p in listing(photo_env)["items"] for f in p["faces"])
    err(photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")
    assert assign(photo_env, photo, OTHER).status_code == 409
    if photo_env[0] == "db":
        # 지운 얼굴의 표시를 해제했다가 다른 아이로 붙여 공개하는 것도 막는다.
        assert assign(photo_env, photo, None).status_code == 409
        err(publish(photo_env, [photo["id"]]), 409, "INVALID_TRANSITION")


def stored_embedding(env, face_id):
    if env[0] == "mock":
        value = next(f for f in store.state().class_photo_faces.values() if f["id"] == UUID(face_id))["embedding"]
    else:
        with transaction() as connection:
            value = connection.scalar(text("SELECT embedding FROM class_photo_faces WHERE id=:id"), {"id": UUID(face_id)})
    return None if value is None else bytes(value)


def test_class_photo_unknown_face_keeps_no_embedding_until_teacher_names_the_child(photo_env, monkeypatch):
    # 동의한 아이 누구와도 닮지 않은 얼굴(동의하지 않은 아이·어른일 수 있다)은 견줘 보기만 하고 특징값을 남기지 않는다.
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[9])])
    photo = created(photo_env)
    face = photo["faces"][0]
    assert face["child_id"] is None and stored_embedding(photo_env, face["id"]) is None
    # 선생님이 아이로 정하면 그 사진에서 그 얼굴만 다시 읽어 남긴다.
    assert assign(photo_env, photo, OTHER).status_code == 200
    assert stored_embedding(photo_env, face["id"]) == rules.pack(VECTORS[9])
    assert [g for g in gallery(photo_env, OTHER) if g["source_face_id"] == UUID(face["id"])]
    # 정한 것을 풀면 다시 지운다.
    assert assign(photo_env, photo, None).status_code == 200
    assert stored_embedding(photo_env, face["id"]) is None
    assert not [g for g in gallery(photo_env, OTHER) if g["source_face_id"] == UUID(face["id"])]
    # 사진에서 그 얼굴을 다시 못 찾으면 정하지 않는다.
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([300, 300, 380, 380], .99, VECTORS[8])])
    assert assign(photo_env, photo, OTHER).status_code == 409 and stored_embedding(photo_env, face["id"]) is None


def test_class_photo_off_backend_leaves_blur_and_unclassified_only(photo_env, monkeypatch):
    monkeypatch.setenv("PHOTO_AI_BACKEND", "off")
    monkeypatch.setattr(rules.faces, "detect", DETECT)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 80)
    photo = created(photo_env)
    assert photo["status"] == "blurry" and listing(photo_env)["blurry"] == [photo["id"]]
    assert photo["faces"] == [] and listing(photo_env)["review"] == []
    assert listing(photo_env)["unclassified"] == [photo["id"]]
    assert publish(photo_env, [photo["id"]]).status_code == 200
    assert photo_env[1].get(BASE + "/class-photos", headers=auth(seed.PARENT)).json() == {"items": []}


def test_0028_class_photo_migration_roundtrip_constraints_and_seed_isolation(db_engine, alembic_config):
    from alembic import command
    from sqlalchemy.exc import IntegrityError
    from db.seeds.demo import seed_demo
    from db.seeds.photos import seed_photos
    from tests.integration.db.test_migrations import schema_dump
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0027")
    before = schema_dump()
    with db_engine.begin() as connection:
        seed_demo(connection, write_media=False)
        connection.execute(text("UPDATE children SET photo_scope='org' WHERE id=:id"), {"id": seed.CHILD})
        legacy = connection.scalar(text("INSERT INTO events(org_id,actor_type,action,detail) "
            "VALUES (:org,'system','photo_scope_changed','{\"before\":\"family\",\"after\":\"org\"}') RETURNING id"),
            {"org": seed.ORG})
    command.upgrade(alembic_config, "0028")
    with db_engine.begin() as connection:
        assert not connection.scalar(text("SELECT EXISTS(SELECT 1 FROM information_schema.columns "
                                          "WHERE table_name='children' AND column_name='photo_scope')"))
        assert connection.scalar(text("SELECT count(*) FROM events WHERE id=:id"), {"id": legacy}) == 1
        connection.execute(text("TRUNCATE organizations CASCADE"))
        seed_demo(connection, write_media=False)
        original = connection.scalar(text("SELECT count(*) FROM face_gallery"))
        seed_photos(connection, write_media=False)
        assert original == 80 == connection.scalar(text("SELECT count(*) FROM face_gallery"))
        foreign = connection.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        for statement, params in (
            ("UPDATE face_gallery SET org_id=:value", {"value": foreign}),
            ("UPDATE face_gallery SET embedding=:value", {"value": b"bad"}),
            ("UPDATE face_gallery SET source=:value", {"value": "unapproved"}),
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text(statement), params)
        connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','class_photo_uploaded')"),
                           {"org": seed.ORG})
        preserved = ["consultation_mode_changed", "consultation_joined", "neighborhood_shared",
                     "neighborhood_unshared", "feed_liked", "feed_unliked", "feed_comment_created", "feed_comment_deleted"]
        for action in preserved:
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action)"),
                               {"org": seed.ORG, "action": action})
        notice = connection.scalar(text("INSERT INTO notifications(org_id,recipient_id,kind,title,subject_type,subject_id,dedupe_key) "
            "VALUES (:org,:user,'feed_comment','[TEST] 댓글','feed_post',:post,'[TEST] preserve-comment') RETURNING id"),
            {"org": seed.ORG, "user": seed.PARENT, "post": seed.demo_id("e05")})
    command.downgrade(alembic_config, "0027")
    assert schema_dump() == before
    with db_engine.begin() as connection:
        assert set(connection.scalars(text("SELECT action FROM events WHERE action=ANY(:actions)"),
                                      {"actions": preserved})) == set(preserved)
        assert connection.scalar(text("SELECT subject_type FROM notifications WHERE id=:id"), {"id": notice}) == "feed_post"
        assert set(connection.scalars(text("SELECT photo_scope FROM children"))) == {"family"}
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("UPDATE children SET photo_scope='public'"))
    command.upgrade(alembic_config, "head")


def test_face_search_runs_outside_the_org_photo_lock(photo_env, monkeypatch):
    # 12/10 점검: 얼굴 찾기 동안 원 잠금을 쥐고 있으면 20장을 정리하는 내내 같은 원의 아이 지정·사진 보내기가 멈춰요
    if photo_env[0] != "db":
        pytest.skip("원 잠금은 DB에만 있어요")
    from app.modules.photos import class_photos
    held = []

    def detect(data):
        with transaction() as other:
            held.append(not other.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
                                         {"key": f"photos:{seed.ORG}"}))
        return [Face([20, 20, 130, 150], .99, VECTORS[0])]

    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    photo = created(photo_env)
    with transaction() as connection:
        connection.execute(text("DELETE FROM class_photo_faces WHERE photo_id=:id"), {"id": photo["id"]})
        connection.execute(text("UPDATE class_photos SET status='processing' WHERE id=:id"), {"id": photo["id"]})
    monkeypatch.setattr(rules.faces, "detect", detect)
    class_photos.run(UUID(photo["id"]))
    assert held == [False]
    assert len(next(p for p in listing(photo_env)["items"] if p["id"] == photo["id"])["faces"]) == 1


def test_photo_deleted_while_faces_were_searched_is_left_alone(photo_env, monkeypatch, caplog):
    if photo_env[0] != "db":
        pytest.skip("DB 실행 순서만 시험해요")
    from app.modules.photos import class_photos
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    photo = created(photo_env)
    with transaction() as connection:
        connection.execute(text("UPDATE class_photos SET status='processing' WHERE id=:id"), {"id": photo["id"]})

    def vanish(data):
        with transaction() as connection:
            connection.execute(text("DELETE FROM class_photo_faces WHERE photo_id=:id"), {"id": photo["id"]})
            connection.execute(text("DELETE FROM class_photos WHERE id=:id"), {"id": photo["id"]})
        return [Face([20, 20, 130, 150], .99, VECTORS[0])]

    monkeypatch.setattr(rules.faces, "detect", vanish)
    class_photos.run(UUID(photo["id"]))
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM class_photo_faces WHERE photo_id=:id"), {"id": photo["id"]}) == 0
    assert "사진 정리 실패" not in caplog.text


@pytest.fixture
def queued_photos(seeded_db, monkeypatch, tmp_path):
    # 같은 접수 시각이라 ID가 순서를 결정해요. 별빛반 이틀과 햇님반 하루를 각 두 장씩 넣어요.
    rooms = [seed.CLASS_STAR, seed.CLASS_SUN, seed.CLASS_STAR]
    with seeded_db.begin() as conn:
        for i in range(6):
            conn.execute(text("""INSERT INTO class_photos
                (id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256)
                VALUES (:id,:org,:room,:user,CAST(:day AS date),:path,'image/jpeg',1,:sha)"""),
                dict(id=UUID(int=i+1), org=seed.ORG, room=rooms[i//2], user=seed.DIRECTOR,
                     day=DAY if i < 4 else "2026-12-01", path=str(i+1), sha="0"*64))
            (tmp_path / str(i+1)).write_bytes(bytes([i+1]))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    # 앞 시험에서 실패한 사진 기록이 남지 않게 비워요
    from app.modules.photos import class_photos
    monkeypatch.setattr(class_photos, "_failed", {})
    seen = []

    def detect(data):
        seen.append(data[0])
        return 200, []

    monkeypatch.setattr(rules, "detect", detect)
    return seen


def test_photo_turns_by_room_and_day_and_no_repeat(queued_photos):
    from app.modules.photos import class_photos
    with transaction() as conn:
        other = conn.scalar(text("""INSERT INTO class_photos
            (org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,created_at)
            VALUES (:org,:room,:user,'2026-11-30','other','image/jpeg',1,:sha,now()-interval '1 hour')
            RETURNING id"""), dict(org=seed.NEIGHBORHOOD_ORG, room=seed.NEIGHBORHOOD_CLASS,
                                   user=seed.NEIGHBORHOOD_PARENT, sha="0"*64))
    class_photos.run(uuid4())
    assert queued_photos == []
    for i in range(1, 7):
        class_photos.run(str(UUID(int=i)))
    class_photos.run(UUID(int=1))
    assert queued_photos == [1, 3, 5, 2, 4, 6]
    with transaction() as conn:
        assert conn.scalar(text("SELECT count(*) FROM class_photos WHERE status='ready'")) == 6
        assert conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), {"id": other}) == "processing"


def test_photo_picker_skips_locked_row_and_active_detection(queued_photos, monkeypatch):
    from app.modules.photos import class_photos
    detect = rules.detect

    def during_detection(data):
        result = detect(data)
        if data == bytes([3]):
            # 첫 실행이 행 잠금을 놓고 검출하는 동안 같은 ID를 다른 연결로 또 받아요.
            class_photos.run(UUID(int=1))
        return result

    monkeypatch.setattr(rules, "detect", during_detection)
    with transaction() as other:
        other.execute(text("SELECT id FROM class_photos WHERE id=:id FOR UPDATE"), {"id": UUID(int=1)})
        class_photos.run(UUID(int=1))
        assert queued_photos == [3, 5]
    class_photos.run(UUID(int=1))
    assert queued_photos == [3, 5, 1]


def test_photos_sorted_at_the_same_time_are_detected_once(queued_photos, monkeypatch, caplog):
    """MEDIA_WORKER_CONCURRENCY를 올려 네 장을 같이 정리해도 같은 사진을 두 번 읽거나 빠뜨리지 않아요."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.modules.photos import class_photos
    detect, together = rules.detect, Barrier(4, timeout=20)

    def overlapping(data):
        result = detect(data)
        if len(queued_photos) <= 4:
            together.wait()  # 네 장이 실제로 동시에 검출 중일 때만 지나가요
        return result

    monkeypatch.setattr(rules, "detect", overlapping)
    with ThreadPoolExecutor(4) as pool:
        # 같은 전달이 두 번씩 와도 결과는 사진마다 한 번이에요
        list(pool.map(class_photos.run, [UUID(int=i % 6 + 1) for i in range(12)]))
    assert sorted(queued_photos) == [1, 2, 3, 4, 5, 6]
    assert class_photos._failed == {} and "실패" not in caplog.text
    with transaction() as conn:
        assert conn.scalar(text("SELECT count(*) FROM class_photos WHERE status='ready'")) == 6


def test_photo_turns_are_ranked_once_however_many_are_sorted_together(queued_photos, monkeypatch, seeded_db):
    """동시에 정리하는 장수가 늘어도 순번은 한 장에 한 번만 세요. 순서도 그대로예요."""
    from sqlalchemy import event
    from app.modules.photos import class_photos
    ranked, detect = [], rules.detect

    def count(conn, cursor, statement, *_):
        if "row_number()" in statement:
            ranked.append(statement)

    def nested(data):
        # 앞 사진을 잡은 채로 다음 실행이 들어와요. 마지막 실행은 앞의 다섯 장이 모두 잡힌 상태에서 골라요.
        result = detect(data)
        if len(queued_photos) < 6:
            class_photos.run(UUID(int=1))
        return result

    monkeypatch.setattr(rules, "detect", nested)
    with transaction() as conn:
        engine = conn.engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        class_photos.run(UUID(int=1))
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert queued_photos == [1, 3, 5, 2, 4, 6]
    assert len(ranked) == 6


def test_photo_picker_goes_past_a_full_list_of_taken_photos(queued_photos, monkeypatch):
    """한 번에 뽑은 순번을 남이 모두 잡고 있으면 다음 묶음을 뽑아요."""
    from app.modules.photos import class_photos
    monkeypatch.setattr(class_photos, "TURNS", 2)
    with transaction() as other:
        for i in (1, 3, 5, 2):
            assert other.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
                                {"key": f"photo:{UUID(int=i)}"})
        class_photos.run(UUID(int=1))
        class_photos.run(UUID(int=1))
        class_photos.run(UUID(int=1))  # 남은 네 장은 다 잡혀 있어서 그냥 끝나요
    assert queued_photos == [4, 6]
    class_photos.run(UUID(int=1))
    assert queued_photos == [4, 6, 1]


def test_failure_list_survives_changes_from_other_threads(monkeypatch):
    from app.modules.photos import class_photos

    class Key(str):
        def __ne__(self, other):
            class_photos._failed["later"] = 0  # 목록을 도는 사이 다른 스레드가 실패를 더 적는 상황
            return str.__ne__(self, other)

        __hash__ = str.__hash__

    now = class_photos.time.monotonic()
    monkeypatch.setattr(class_photos, "_failed", {"old": now - class_photos.FAILED_SKIP_SECONDS - 1, Key("a"): now, Key("b"): now})
    assert class_photos._recent_failures("b") == ["a"]
    assert "old" not in class_photos._failed


def test_consent_held_photo_does_not_block_its_org(queued_photos, monkeypatch):
    """동의 검사로 보류한 사진을 유지하며 같은 원의 다음 사진을 정리해요."""
    from app.modules.photos import class_photos
    run_photo = class_photos._run
    selected = []

    def hold_first(photo_id, transaction):
        selected.append(photo_id)
        # 동의 검사에서 저장 없이 돌아오는 상황을 재현해요.
        if photo_id == UUID(int=1):
            return
        run_photo(photo_id, transaction)

    monkeypatch.setattr(class_photos, "_run", hold_first)
    class_photos.run(UUID(int=1))
    assert selected == [UUID(int=1), UUID(int=3)]
    assert queued_photos == [3]
    assert class_photos._failed == {}
    with transaction() as conn:
        photos = conn.execute(text(
            "SELECT id, org_id, status, blur_score FROM class_photos ORDER BY id"
        )).mappings().all()
        assert all(photo["org_id"] == seed.ORG for photo in photos)
        assert [photo["status"] for photo in photos] == [
            "processing", "processing", "ready", "processing", "processing", "processing"
        ]
        assert photos[0]["blur_score"] is None
        assert conn.scalar(text("SELECT count(*) FROM class_photo_faces WHERE photo_id=:id"),
                           {"id": UUID(int=1)}) == 0


def test_failing_photo_does_not_block_its_org(queued_photos, monkeypatch):
    # 맨 앞 순번 사진이 계속 실패해도 같은 원의 다른 사진은 정리돼요.
    from app.modules.photos import class_photos
    detect = rules.detect

    def broken_first(data):
        if data == bytes([1]):
            raise OSError("broken")
        return detect(data)

    monkeypatch.setattr(rules, "detect", broken_first)
    class_photos.run(UUID(int=1))
    class_photos.run(UUID(int=2))
    assert queued_photos == [3]
    with transaction() as conn:
        assert conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), {"id": UUID(int=1)}) == "processing"
    # 그 사진 자신의 다시 전달에서는 건너뛰지 않고 바로 다시 정리해요.
    monkeypatch.setattr(rules, "detect", detect)
    class_photos.run(UUID(int=1))
    assert queued_photos == [3, 1]


def test_0034_keeps_embeddings_only_for_named_faces(db_engine, alembic_config):
    from alembic import command
    from db.seeds.demo import seed_demo
    from db.seeds.photos import seed_photos
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0033")
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE organizations CASCADE"))
        seed_demo(connection, write_media=False)
        seed_photos(connection, write_media=False)
        unknown, named, candidate = uuid4(), uuid4(), uuid4()
        value = rules.pack(VECTORS[0])
        hint = json.dumps([{"child_id": str(seed.CHILD), "score": 0.4}])
        for face, child, candidates in ((unknown, None, "[]"), (named, seed.CHILD, "[]"), (candidate, None, hint)):
            connection.execute(text("""INSERT INTO class_photo_faces(id,org_id,feed_photo_id,box,det,embedding,decision,candidates,child_id)
                VALUES (:id,:org,:photo,'[0,0,1,1]',1,:e,:decision,CAST(:candidates AS jsonb),:child)"""),
                {"decision": "auto" if child else "ambiguous" if candidates == hint else "unknown",
                 "id": face, "org": seed.ORG, "photo": seed.demo_id("f02"), "e": value, "candidates": candidates, "child": child})
    command.upgrade(alembic_config, "0034")
    with db_engine.begin() as connection:
        kept = dict(connection.execute(text("SELECT id, embedding IS NOT NULL FROM class_photo_faces WHERE id=ANY(:ids)"),
                                       {"ids": [unknown, named, candidate]}).all())
        assert kept == {unknown: False, named: True, candidate: False}
    command.upgrade(alembic_config, "head")


def revoke(item, user=seed.PARENT):
    with transaction() as conn:
        assert conn.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item=:item AND terms_version=:v"),
                            dict(user=user, item=item, v=CONSENT_VERSION)).rowcount == 1


def reviews_of(photo):
    with transaction() as conn:
        return conn.execute(text("""
            SELECT r.kind,r.payload,r.input_version,r.card_id,d.status,h.code,h.evidence
            FROM agent_reviews r JOIN agent_dispatch d ON r.dispatch_id=d.id
            LEFT JOIN agent_holds h ON h.dispatch_id=d.id
            WHERE d.source_kind='photo' AND d.source_id=:id ORDER BY r.input_version,r.kind
        """), dict(id=photo["id"])).mappings().all()


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
class TestPhotoReview:
    @pytest.fixture(autouse=True)
    def design_a(self, monkeypatch):
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))

    def test_blurry_duplicate_and_reclassification(self, photo_env, monkeypatch):
        monkeypatch.setattr(rules.quality, "blur_score", lambda _: 80)
        photo = created(photo_env)
        assert photo["status"] == "blurry"
        backend.class_photos.run(UUID(photo["id"]))
        row, = reviews_of(photo)
        assert (row.kind, row.input_version, row.status, row.card_id) == ("needs_info", 1, "done", None)
        assert set(row.payload) == {"text", "evidence_ids"} and "흐림" in row.payload["text"]
        assert row.payload["evidence_ids"] == [photo["id"]] and "공개 가능 후보" not in row.payload["text"]
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
        assert assign(photo_env, photo, OTHER).status_code == 200
        first, second = reviews_of(photo)
        assert first == row and second.input_version > 1 and second.kind == "needs_info"
        assert listing(photo_env)["items"][0]["status"] == "blurry"

    def test_ambiguous_faces_need_teacher_not_hold(self, photo_env, monkeypatch):
        monkeypatch.setattr(rules, "decide", lambda found, *args: [
            dict(face=f, decision="ambiguous", child_id=None, candidates=[dict(child_id=seed.CHILD, percent=44)])
            for f in found])
        photo = created(photo_env)
        row, = reviews_of(photo)
        assert "얼굴 인식 불확실" in row.payload["text"] and "선생님" in row.payload["text"]
        assert row.code is None and row.status == "done" and str(seed.CHILD) not in str(row.payload)
        assert stored_embedding(photo_env, photo["faces"][0]["id"]) is None

    def test_h4_rechecks_published_face_and_reports_once(self, photo_env):
        complete_photo_roster(photo_env)
        photo = created(photo_env)
        assert publish(photo_env, [photo["id"]]).status_code == 200
        revoke("child_face")
        with transaction() as conn:
            saved = conn.execute(text("SELECT * FROM class_photos WHERE id=:id"), dict(id=photo["id"])).mappings().one()
            for _ in range(2):
                review.finish(conn, saved, seed.TEACHER, 2)
        _, human, card = reviews_of(photo)
        assert (human.kind, card.kind, card.code, card.status) == ("director_report", "needs_info", "H4", "escalated")
        assert "공개 중단" in card.payload["text"] and "공개 동의" in human.payload["summary"]
        assert card.evidence == [photo["id"]] and human.card_id is None
        assert listing(photo_env)["items"][0]["status"] == "published"

    @pytest.mark.parametrize("actor", [seed.PARENT, seed.TEACHER])
    def test_no_detection_without_ai_consent(self, photo_env, monkeypatch, actor):
        original = backend.class_photos.run
        monkeypatch.setattr(backend.class_photos, "run", lambda pid: None)
        photo = created(photo_env)
        revoke("ai_processing", actor)
        monkeypatch.setattr(rules, "detect", lambda data: pytest.fail("[TEST] 동의 없는 탐지"))
        original(UUID(photo["id"]))
        assert listing(photo_env)["items"][0]["status"] == "processing"
        assert not reviews_of(photo)

    def test_consent_changes_during_detection_discard_result(self, photo_env, monkeypatch):
        def detect(data):
            revoke("ai_processing")
            return 180, [Face([1, 2, 3, 4], .99, VECTORS[0])]

        monkeypatch.setattr(rules, "detect", detect)
        photo = created(photo_env)
        assert photo["status"] == "processing" and not photo["faces"] and not reviews_of(photo)

    def test_save_analysis_refuses_foreign_face_and_candidate(self, photo_env, monkeypatch):
        from app.core.errors import ApiError

        monkeypatch.setattr(backend.class_photos, "run", lambda pid: None)
        photo = created(photo_env)
        pid = UUID(photo["id"])
        face = dict(id=uuid4(), org_id=seed.ORG, photo_id=pid, child_id=seed.CHILD_OTHER, candidates=[])
        with transaction() as conn:
            for invalid in (face, dict(face, child_id=None, candidates=[{"child_id": str(seed.CHILD_OTHER)}])):
                with pytest.raises(ApiError, match="VALIDATION_FAILED"):
                    ports.save_analysis(conn, seed.ORG, pid, 150, [invalid])
        assert listing(photo_env)["items"][0]["status"] == "processing" and not reviews_of(photo)

    def test_metadata_is_read_only_and_child_scoped(self, photo_env, monkeypatch):
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
        monkeypatch.setattr(rules.quality, "blur_score", lambda _: 200)
        photo = created(photo_env)
        scope = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, date.fromisoformat(DAY), seed.TEACHER, seed.CHILD)
        with transaction() as conn:
            status = ports.photo_status(conn, seed.ORG, scope, scope.today)
            assert status["photo_count"] == status["publishable_count"] == 1
            assert all(isinstance(value, int) for value in status.values())
            assert ports.day_status(conn, seed.ORG, scope, scope.today)["ready_photo_ids"] == [UUID(photo["id"])]
            child, = ports.child_photos(conn, seed.ORG, scope, scope.today)
            assert child == dict(id=UUID(photo["id"]), confirmed=False, status="ready")
            assert not ports.child_photos(conn, seed.ORG, replace(scope, child_id=OTHER), scope.today)
            with pytest.raises(PermissionError):
                ports.photo_status(conn, seed.ORG, replace(scope, guardian_id=seed.PARENT), scope.today)
            with pytest.raises(PermissionError):
                ports.photo_results(conn, uuid4(), scope, (UUID(photo["id"]),))
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
        assert assign(photo_env, photo, OTHER).status_code == 200
        assert not reviews_of(photo)

    def test_server_batch_has_one_review_with_only_selected_evidence(self, photo_env):
        first, second, _ = [created(photo_env) for _ in range(3)]
        ids = UUID(first["id"]), UUID(second["id"])
        scope = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, date.fromisoformat(DAY), seed.TEACHER)
        event = Incident(seed.ORG, uuid4(), "photo", ids[0], 2, None, scope, "[TEST]")
        tools = ports.PhotoTools()
        with transaction() as conn:
            tools.photo_results(conn, seed.ORG, scope, (*ids, ids[0]))
            card, = tools.review_photos(conn, seed.ORG, event, WorkItem(1, "photo")).cards
            assert card.payload["evidence_ids"] == list(map(str, ids))
            assert len(card.payload["text"].splitlines()) == 2
            tools.photo_results(conn, seed.ORG, scope, ids)
            with pytest.raises(PermissionError):
                tools.review_photos(conn, seed.ORG, replace(event, scope=replace(scope, child_id=OTHER)), WorkItem(1, "photo"))


def leave(env, how):
    """하늘이 집만 동의를 철회하거나 퇴소해요."""
    if how == "revoked" and env[0] == "db":
        revoke("child_face")
    elif how == "revoked":
        del store.state().consents[(seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION)]
    elif env[0] == "db":
        from app.maintenance.withdraw_child import withdraw
        withdraw(seed.CHILD, apply=True)
    else:
        backend.class_photos.withdraw(seed.CHILD)


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("how", ["revoked", "withdrawn"])
def test_group_photo_stays_in_other_family_album(photo_env, monkeypatch, design, how):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.setattr(rules.faces, "detect", lambda data: [
        Face([0, 0, 20, 20], .99, VECTORS[0]), Face([30, 0, 50, 20], .99, VECTORS[1])])
    client = photo_env[1]
    shared, pending = created(photo_env), created(photo_env)
    for photo in (shared, pending):
        assert {f["child_id"] for f in photo["faces"]} == {str(seed.CHILD), str(OTHER)}
        for face in photo["faces"]:
            assert assign(photo_env, {**photo, "faces": [face]}, face["child_id"]).status_code == 200
    assert publish(photo_env, [shared["id"]]).status_code == 200
    for actor in (seed.PARENT, seed.PARENT_OTHER):
        assert client.get(shared["file_url"], headers=auth(actor)).status_code == 200
    leave(photo_env, how)
    # 아직 안 보낸 사진도 남은 아이 집으로 보낼 수 있어요.
    assert publish(photo_env, [pending["id"]]).status_code == 200
    original = client.get(shared["file_url"], headers=auth()).content
    for actor, expected in ((seed.PARENT, set()), (seed.PARENT_OTHER, {shared["id"], pending["id"]})):
        items = client.get(BASE + "/class-photos", headers=auth(actor)).json()["items"]
        assert {p["id"] for p in items} == expected
        for photo in (shared, pending):
            response = client.get(photo["file_url"], headers=auth(actor))
            if expected:
                assert response.status_code == 200 and response.content == original
            else:
                err(response, 404, "NOT_FOUND")


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
def test_sent_cover_hides_only_from_revoked_family(photo_env, monkeypatch):
    # 못 알아본 얼굴이 있는 단체 사진이라 반 모든 집 알림장에 표지가 가요(지혜 12/24). 하늘만 나온 사진은 하늘 집에만.
    alone = created(photo_env)
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0]),
                                                             Face([200, 20, 310, 150], .99, VECTORS[300])])
    photo = created(photo_env)
    values = dict(org=seed.ORG, room=seed.CLASS_STAR, day=DAY, author=seed.TEACHER,
                  items=json.dumps([{"title": "[TEST] 산책", "cover_photo_id": photo["id"]},
                                    {"title": "[TEST] 혼자", "cover_photo_id": alone["id"]}]))
    with transaction() as conn:
        values["input"] = conn.scalar(text("""
            INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,activity_items)
            VALUES (:org,:room,:day,:author,CAST(:items AS jsonb)) RETURNING id
        """), values)
        for child in (seed.CHILD, OTHER):
            conn.execute(text("""
                INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,confirmed_by,confirmed_at,sent_at)
                VALUES (:org,:input,:child,:day,'sent',:author,now(),now())
            """), dict(values, child=child))

    def covers():
        with transaction() as conn:
            rows = [dict(id=c, input_id=values["input"], child_id=c) for c in (seed.CHILD, OTHER)]
            shown = notes.photos_by_note(conn, seed.ORG, rows)
        return [len(shown[c]) for c in (seed.CHILD, OTHER)]

    assert covers() == [2, 1]
    err(photo_env[1].get(alone["file_url"], headers=auth(seed.PARENT_OTHER)), 404, "NOT_FOUND")
    for actor in (seed.PARENT, seed.PARENT_OTHER):
        assert photo_env[1].get(photo["file_url"], headers=auth(actor)).status_code == 200
    revoke("child_face")
    assert covers() == [0, 1]
    for enabled in (True, False):
        monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=enabled))
        err(photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")
        assert photo_env[1].get(photo["file_url"], headers=auth(seed.PARENT_OTHER)).status_code == 200


def test_teacher_takes_down_one_sent_photo(photo_env):
    client = photo_env[1]
    kept, photo = created(photo_env), created(photo_env)
    url = f"{BASE}/class-photos/{photo['id']}"
    for item in (kept, photo):
        assert assign(photo_env, item, seed.CHILD).status_code == 200
    assert publish(photo_env, [kept["id"], photo["id"]]).status_code == 200
    err(client.delete(url, headers=auth(seed.PARENT)), 403, "FORBIDDEN_ROLE")
    err(client.delete(url, headers=auth(seed.TEACHER_OTHER)), 404, "NOT_FOUND")
    assert client.get(photo["file_url"], headers=auth(seed.PARENT)).status_code == 200
    for actor in (seed.TEACHER, seed.DIRECTOR):  # 다시 눌러도 같아요.
        assert client.delete(url, headers=auth(actor)).status_code == 204
    assert [p["id"] for p in client.get(BASE + "/class-photos", headers=auth(seed.PARENT)).json()["items"]] == [kept["id"]]
    assert [p["id"] for p in listing(photo_env)["items"]] == [kept["id"]]
    for actor in (seed.PARENT, seed.TEACHER):
        err(client.get(photo["file_url"], headers=auth(actor)), 404, "NOT_FOUND")
    err(publish(photo_env, [photo["id"]]), 404, "NOT_FOUND")
    if photo_env[0] == "mock":
        events = [e.detail for e in store.state().events if e.action == "photo_scope_changed"]
    else:
        from app.maintenance import media_sweep
        with transaction() as connection:
            events = connection.scalars(text("SELECT detail FROM events WHERE action='photo_scope_changed'")).all()
            path = connection.scalar(text("SELECT storage_path FROM class_photos WHERE id=:id"), {"id": photo["id"]})
            assert media_sweep.orphans(connection, min_age=0) == [path]
    assert [(e["photo_id"], e["removed"], e["before"]) for e in events] == [(photo["id"], True, "published")]


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
def test_taking_down_last_processing_photo_finishes_batch_review(photo_env, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "dispatch", lambda *_: None)
    photos = upload(photo_env, 2).json()["items"]
    backend.class_photos.run(UUID(photos[0]["id"]))
    by_status = {p["status"]: p for p in listing(photo_env)["items"]}
    assert set(by_status) == {"ready", "processing"} and not any(reviews_of(p) for p in photos)
    url = f"{BASE}/class-photos/{by_status['processing']['id']}"
    assert photo_env[1].delete(url, headers=auth()).status_code == 204
    row, = [r for p in photos for r in reviews_of(p)]
    assert row["payload"]["evidence_ids"] == [by_status["ready"]["id"]]


def test_mixed_upload_names_broken_file_and_saves_nothing(photo_env):
    response = photo_env[1].post(ROOT, params={"taken_on": DAY}, headers=auth(), files=[
        ("files", ("good.jpg", PHOTO, "image/jpeg")),
        ("files", ("broken.jpg", b"\xff\xd8\xffbroken", "image/jpeg")),
    ])
    err(response, 422, "VALIDATION_FAILED")
    details = response.json()["error"]["details"]
    assert details["filename"] == "broken.jpg"
    assert details["problem"]
    assert listing(photo_env)["items"] == []
    assert upload(photo_env).status_code == 201
