"""[TEST] 사진 검토 1·2·6·9·10(나) 백엔드 회귀 시험(mock·DB 공통)."""

from dataclasses import replace
from datetime import date, datetime, timezone
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from agents.photos import org_model
from agents.photos.faces import Face
from app import backend
from app.core import class_photos as rules, jobs, media
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed, store
from app.mock.records import Note, NoteInput
from tests.integration.api.helpers import BASE, err
from tests.integration.db.test_class_photos import (
    DAY, OTHER, VECTORS, assign, auth, change_face, complete_photo_roster, created, listing, publish,
)


@pytest.fixture(params=["mock", "db"])
def full_env(request, monkeypatch, tmp_path):
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.consents import consents
        from app.modules.feed import feed, growth_videos as gv_store
        from app.modules.notifications import notifications
        from app.modules.photos import class_photos
    else:
        store.reset()
        users = store
        from app.mock import consents, class_photos, feed, growth_videos as gv_store, notifications
    for name, module in (
        ("users", users),
        ("consents", consents),
        ("class_photos", class_photos),
        ("feed", feed),
        ("growth_videos", gv_store),
        ("notifications", notifications),
    ):
        monkeypatch.setattr(backend, name, module)
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0])])
    for child, embedding in ((seed.CHILD, VECTORS[0]), (OTHER, VECTORS[1]), (seed.CHILD_OTHER, VECTORS[2])):
        if request.param == "mock":
            for g in store.state().face_gallery.values():
                if g["child_id"] == child:
                    g["embedding"] = rules.pack(embedding)
        else:
            with transaction() as connection:
                connection.execute(
                    text("UPDATE face_gallery SET embedding=:emb WHERE child_id=:child"),
                    {"emb": rules.pack(embedding), "child": child},
                )
    from app import main
    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend="mock"))
    with TestClient(main.app) as client:
        yield request.param, client
    org_model.forget(seed.ORG)


def add_child(env, name, *, guardian_id=None, classroom_id=seed.CLASS_STAR, consent_face=True, vector=None):
    child_id = uuid4()
    if guardian_id is None:
        guardian_id = uuid4()
        new_parent = True
    else:
        new_parent = False
    if env[0] == "mock":
        state = store.state()
        if new_parent:
            state.users[guardian_id] = store.User(
                guardian_id, seed.ORG, "parent", f"p-{child_id.hex[:8]}", "pw", f"[TEST] {name} 보호자",
            )
            for item in ("terms", "privacy", "ai_processing", "child_info", "child_health", "neighborhood_share"):
                state.consents[(seed.ORG, guardian_id, item, CONSENT_VERSION)] = store.now()
            if consent_face:
                state.consents[(seed.ORG, guardian_id, "child_face", CONSENT_VERSION)] = store.now()
        state.children[child_id] = store.Child(child_id, seed.ORG, classroom_id, name, [guardian_id])
        if vector is not None:
            gid = uuid4()
            state.face_gallery[gid] = {
                "id": gid, "org_id": seed.ORG, "child_id": child_id,
                "embedding": rules.pack(vector), "source": "profile", "source_face_id": None,
            }
    else:
        with transaction() as conn:
            if new_parent:
                conn.execute(
                    text("""INSERT INTO users(id,org_id,role,login_id,password_hash,display_name,is_active)
                            VALUES (:id,:org,'parent',:login,'x',:name,true)"""),
                    {"id": guardian_id, "org": seed.ORG, "login": f"p-{child_id.hex[:8]}", "name": f"[TEST] {name} 보호자"},
                )
                items = ["terms", "privacy", "ai_processing", "child_info", "child_health", "neighborhood_share"]
                if consent_face:
                    items.append("child_face")
                for item in items:
                    conn.execute(
                        text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
                                VALUES (:org,:uid,:item,:ver) ON CONFLICT DO NOTHING"""),
                        {"org": seed.ORG, "uid": guardian_id, "item": item, "ver": CONSENT_VERSION},
                    )
            conn.execute(
                text("INSERT INTO children(id,org_id,classroom_id,display_name) VALUES (:id,:org,:room,:name)"),
                {"id": child_id, "org": seed.ORG, "room": classroom_id, "name": name},
            )
            conn.execute(
                text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:cid,:uid,'mother')"),
                {"org": seed.ORG, "cid": child_id, "uid": guardian_id},
            )
            if vector is not None:
                conn.execute(
                    text("""INSERT INTO face_gallery(org_id,child_id,embedding,source)
                            VALUES (:org,:cid,:emb,'profile')"""),
                    {"org": seed.ORG, "cid": child_id, "emb": rules.pack(vector)},
                )
    return child_id, guardian_id


def parent_photos(client, actor):
    res = client.get(f"{BASE}/class-photos", headers=auth(actor))
    assert res.status_code == 200, res.text
    return res.json()["items"]


def test_item1_assign_reports_remaining_feed_posts_and_growth_videos(full_env, monkeypatch):
    """[TEST] 1번: 소식(원 소식·우리 반 소식)과 성장 영상에 남은 복사본은 자동 삭제하지 않고 정한 순간 사실대로 돌려준다."""
    client = full_env[1]
    complete_photo_roster(full_env)
    photo = created(full_env)
    assert publish(full_env, [photo["id"]]).status_code == 200

    # 처음에는 소식에 올린 복사본이 없다
    clean_res = assign(full_env, photo, OTHER)
    assert clean_res.status_code == 200, clean_res.text
    clean_body = clean_res.json()
    assert clean_body["remaining_copies"] == {"org_posts": [], "class_post_count": 0, "growth_video_count": 0}
    assert assign(full_env, photo, seed.CHILD).status_code == 200

    # 같은 반 사진 파일을 원 소식(담임)과 우리 반 소식(보호자)에 올리고, 그 사진으로 성장 영상을 만든다
    raw = client.get(photo["file_url"], headers=auth(seed.TEACHER)).content
    org_res = client.post(
        f"{BASE}/organizations/{seed.ORG}/posts",
        headers=auth(seed.TEACHER),
        files=[("files", ("[TEST]org.jpg", raw, "image/jpeg"))],
        data={"body": "[TEST] 원 소식에 올린 사진", "child_ids": json.dumps([[str(seed.CHILD)]])},
    )
    assert org_res.status_code == 201, org_res.text
    org_post = org_res.json()["post"]

    class_res = client.post(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/posts",
        headers=auth(seed.PARENT),
        files=[("files", ("[TEST]class.jpg", raw, "image/jpeg"))],
        data={"body": "[TEST] 우리 반에 올린 사진", "child_ids": json.dumps([[str(seed.CHILD)]])},
    )
    assert class_res.status_code == 201, class_res.text
    class_post = class_res.json()["post"]

    # 시드 사진 2장(f02·f04) + 위 소식 사진이 있어 성장 영상을 만들 수 있다
    monkeypatch.setattr(jobs, "dispatch", lambda *a, **kw: None)
    gv_res = client.post(f"{BASE}/children/{seed.CHILD}/growth-videos", headers=auth(seed.PARENT))
    assert gv_res.status_code == 202, gv_res.text
    gv_id = gv_res.json()["id"]

    # 이제 반 사진에서 아이를 다른 아이(OTHER)로 바꾼다
    retag = assign(full_env, photo, OTHER)
    assert retag.status_code == 200, retag.text
    body = retag.json()
    rem = body["remaining_copies"]
    assert [p["post_id"] for p in rem["org_posts"]] == [org_post["id"]]
    assert rem["org_posts"][0]["lane"] == "org"
    assert rem["org_posts"][0]["created_at"]
    # 반 소식은 글 ID를 교사에게 노출하지 않고 개수만 알려 준다
    assert rem["class_post_count"] == 1
    assert class_post["id"] not in json.dumps(body)
    assert rem["growth_video_count"] == 1
    assert gv_id not in json.dumps(body)

    # 원 소식·반 소식·성장 영상은 자동으로 지워지지 않고 남아 있다
    assert client.get(f"{BASE}/posts/{org_post['id']}", headers=auth(seed.TEACHER)).status_code == 200
    assert client.get(f"{BASE}/posts/{class_post['id']}", headers=auth(seed.PARENT)).status_code == 200
    assert client.get(f"{BASE}/growth-videos/{gv_id}", headers=auth(seed.PARENT)).json()["status"] == "queued"

    # 담임이 원 소식 글을 직접 삭제한 뒤 다시 바꾸면 org_posts에서 사라진다
    assert client.delete(f"{BASE}/posts/{org_post['id']}", headers=auth(seed.TEACHER)).status_code == 204
    after_del = assign(full_env, photo, None)
    assert after_del.status_code == 200
    assert after_del.json()["remaining_copies"]["org_posts"] == []
    assert after_del.json()["remaining_copies"]["class_post_count"] == 1
    assert after_del.json()["sent_audience_count"] == 0


def test_item2_reassign_with_unsettled_face_does_not_widen_to_new_children(full_env, monkeypatch):
    """[TEST] 2번: 모르는 얼굴이 남은 채 이미 보낸 사진의 다른 얼굴을 바꿔도 보낸 뒤 새로 들어온 아이에게 보이지 않는다."""
    client = full_env[1]
    complete_photo_roster(full_env)
    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[0]), Face([160, 20, 260, 140], .99, VECTORS[300])],
    )
    photo = created(full_env)
    known_face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
    unknown_face = next(f for f in photo["faces"] if f["child_id"] is None)
    assert unknown_face["decision"] == "unknown" and unknown_face["decided_by"] is None

    # 월요일 발송 → 당시 반 아이(하늘·노을)에게만 sent_audience 저장
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(seed.CHILD)},
        headers=auth(),
    ).status_code == 200
    assert publish(full_env, [photo["id"]]).status_code == 200

    # 수요일 새 원아 두 명(신입1·신입2) 입학
    new_child_1, new_parent_1 = add_child(full_env, "신입일", vector=VECTORS[10])
    new_child_2, new_parent_2 = add_child(full_env, "신입이", vector=VECTORS[11])
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent_1)}
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent_2)}

    # 목요일: 담임이 known_face를 하늘 → 노을로 바꿈(unknown_face는 여전히 미확정)
    r1 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(OTHER)},
        headers=auth(),
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["has_unsettled_faces"] is True
    # 보낸 뒤 새로 들어온 신입1·신입2는 여전히 못 본다!
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent_1)}
    err(client.get(photo["file_url"], headers=auth(new_parent_1)), 404, "NOT_FOUND")
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent_2)}
    err(client.get(photo["file_url"], headers=auth(new_parent_2)), 404, "NOT_FOUND")
    # 원래 반 전체(하늘·노을)는 모르는 얼굴이 남아 계속 본다
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT)}
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}

    # known_face를 신입1로 지정하면 신입1 집만 더해지고, 신입2 집은 여전히 못 본다
    r2 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(new_child_1)},
        headers=auth(),
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["has_unsettled_faces"] is True
    assert photo["id"] in {p["id"] for p in parent_photos(client, new_parent_1)}
    assert client.get(photo["file_url"], headers=auth(new_parent_1)).status_code == 200
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent_2)}
    err(client.get(photo["file_url"], headers=auth(new_parent_2)), 404, "NOT_FOUND")

    # 이제 남은 unknown_face를 '반 아이 아님'으로 확정하면 비로소 신입1 집만 남고 하늘·노을 집에서 빠진다
    r3 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{unknown_face['id']}",
        json={"child_id": None},
        headers=auth(),
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["has_unsettled_faces"] is False
    assert r3.json()["sent_audience_count"] == 1
    assert photo["id"] in {p["id"] for p in parent_photos(client, new_parent_1)}
    assert photo["id"] not in {p["id"] for p in parent_photos(client, seed.PARENT)}
    assert photo["id"] not in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}
    err(client.get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")
    err(client.get(photo["file_url"], headers=auth(seed.PARENT_OTHER)), 404, "NOT_FOUND")


def test_item6_parent_class_photos_only_exposes_own_child_ids(full_env, monkeypatch):
    """[TEST] 6번: 보호자 반 사진 목록 응답에는 이 보호자 자녀 중 해당 사진을 받는 아이 번호만 나가고, 다른 집 아이 번호는 나가지 않는다."""
    client = full_env[1]
    # seed.PARENT의 둘째(같은 별빛반 형제) 추가
    sibling, _ = add_child(full_env, "하늘동생", guardian_id=seed.PARENT, vector=VECTORS[12])

    # 사진 A: 둘째 + 다른 집 아이(OTHER)
    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[12]), Face([160, 20, 260, 140], .99, VECTORS[1])],
    )
    photo_a = created(full_env)
    # 사진 B: 첫째(CHILD) + 둘째(sibling)
    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[0]), Face([160, 20, 260, 140], .99, VECTORS[12])],
    )
    photo_b = created(full_env)
    # 사진 C: 다른 집 아이(OTHER) + 모르는 얼굴(반 단체)
    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[1]), Face([160, 20, 260, 140], .99, VECTORS[300])],
    )
    photo_c = created(full_env)
    # 사진 A·B·C의 자동 붙은 얼굴을 확정하고 발송(사진 C의 모르는 얼굴은 미확정 유지)
    for ph in (photo_a, photo_b, photo_c):
        for f in ph["faces"]:
            if f["child_id"]:
                assert client.patch(
                    f"{BASE}/class-photos/{ph['id']}/faces/{f['id']}",
                    json={"child_id": f["child_id"]},
                    headers=auth(),
                ).status_code == 200
    assert publish(full_env, [photo_a["id"], photo_b["id"], photo_c["id"]]).status_code == 200

    p1_by_id = {p["id"]: p for p in parent_photos(client, seed.PARENT)}
    # 사진 A에는 둘째만(형 CHILD도, 남의 집 아이 OTHER도 없음!)
    assert p1_by_id[photo_a["id"]]["child_ids"] == [str(sibling)]
    assert str(OTHER) not in p1_by_id[photo_a["id"]]["child_ids"]
    # 사진 B에는 형제 둘 다
    assert set(p1_by_id[photo_b["id"]]["child_ids"]) == {str(seed.CHILD), str(sibling)}
    # 사진 C(단체)에는 이 집 형제 둘 다 들어가되, 남의 집 아이 OTHER는 절대 포함되지 않는다
    assert set(p1_by_id[photo_c["id"]]["child_ids"]) == {str(seed.CHILD), str(sibling)}
    assert str(OTHER) not in p1_by_id[photo_c["id"]]["child_ids"]

    p2_by_id = {p["id"]: p for p in parent_photos(client, seed.PARENT_OTHER)}
    assert p2_by_id[photo_a["id"]]["child_ids"] == [str(OTHER)]
    assert photo_b["id"] not in p2_by_id
    assert p2_by_id[photo_c["id"]]["child_ids"] == [str(OTHER)]


def test_item9_erased_face_rejected_for_none_in_both_mock_and_db(full_env):
    """[TEST] 9번: 퇴소·동의 철회로 지워진 얼굴은 mock·DB 모두 '반 아이 아님'(None) 확정까지 409로 막는다."""
    photo = created(full_env)
    change_face(
        full_env, photo,
        child_id=None, decision="unknown", embedding=None,
        decided_by=None, decided_at=datetime.now(timezone.utc),
    )
    err(assign(full_env, photo, OTHER), 409, "INVALID_TRANSITION")
    err(assign(full_env, photo, None), 409, "INVALID_TRANSITION")


def test_item10b_unpublished_cover_photo_reports_sent_in_note(full_env):
    """[TEST] 10(나): 미발송(ready) 사진이라도 이미 보낸 알림장 대표 사진에 쓰였으면 목록·변경 응답에 sent_in_note=True를 알린다."""
    cover = created(full_env)
    plain = created(full_env)
    assert cover["status"] == "ready" and plain["status"] == "ready"

    items_payload = [{"title": "[TEST] 산책", "text": "[TEST] 걸었어요", "photo_ids": [cover["id"]], "cover_photo_id": cover["id"], "sources": ["photo"], "confirmed": True}]
    if full_env[0] == "mock":
        state = store.state()
        in_id = uuid4()
        note_date = date.fromisoformat(DAY)
        state.note_inputs[in_id] = NoteInput(
            in_id, seed.ORG, seed.CLASS_STAR, note_date, "[TEST] 산책", "", seed.TEACHER, "succeeded",
            activity_items=items_payload,
        )
        nid = uuid4()
        state.notes[nid] = Note(
            nid, seed.ORG, in_id, seed.CHILD, note_date, {"items": []}, status="sent",
            confirmed_by=seed.TEACHER, confirmed_at=store.now(), sent_at=store.now(),
        )
    else:
        with transaction() as conn:
            in_id = conn.scalar(
                text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,activity_items)
                        VALUES (:org,:room,:day,:author,CAST(:items AS jsonb)) RETURNING id"""),
                {"org": seed.ORG, "room": seed.CLASS_STAR, "day": DAY, "author": seed.TEACHER, "items": json.dumps(items_payload)},
            )
            conn.execute(
                text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,confirmed_by,confirmed_at,sent_at)
                        VALUES (:org,:input,:child,:day,'sent',:author,now(),now())"""),
                {"org": seed.ORG, "input": in_id, "child": seed.CHILD, "day": DAY, "author": seed.TEACHER},
            )

    day_items = {p["id"]: p for p in listing(full_env)["items"]}
    assert day_items[cover["id"]]["sent_in_note"] is True
    assert day_items[plain["id"]]["sent_in_note"] is False

    res_cover = assign(full_env, cover, OTHER)
    assert res_cover.status_code == 200 and res_cover.json()["sent_in_note"] is True
    res_plain = assign(full_env, plain, OTHER)
    assert res_plain.status_code == 200 and res_plain.json()["sent_in_note"] is False


def test_remaining_video_reference_survives_hidden_source_posts(full_env, monkeypatch):
    """[TEST] 숨긴 글에서도 아직 만료되지 않은 성장영상 참조 개수는 사라지지 않아요."""
    client = full_env[1]
    complete_photo_roster(full_env)
    photo = created(full_env)
    raw = client.get(photo["file_url"], headers=auth()).content
    response = client.post(
        f"{BASE}/organizations/{seed.ORG}/posts", headers=auth(),
        files=[("files", ("[TEST]copy.jpg", raw, "image/jpeg"))],
        data={"body": "[TEST] 같은 원본", "child_ids": json.dumps([[str(seed.CHILD)]])},
    )
    assert response.status_code == 201, response.text
    post_id = response.json()["post"]["id"]
    monkeypatch.setattr(jobs, "dispatch", lambda *a, **kw: None)
    video = client.post(f"{BASE}/children/{seed.CHILD}/growth-videos", headers=auth(seed.PARENT))
    assert video.status_code == 202, video.text
    assert client.patch(f"{BASE}/posts/{post_id}", headers=auth(seed.DIRECTOR), json={"status": "hidden"}).status_code == 200
    result = assign(full_env, photo, OTHER).json()["remaining_copies"]
    assert result["org_posts"] == []
    assert result["growth_video_count"] == 1
    # 실제 원본 권한을 다시 확인하면 만료되고 다음 정정 응답에서는 0이에요.
    expired = client.get(f"{BASE}/growth-videos/{video.json()['id']}", headers=auth(seed.PARENT)).json()
    assert expired["status"] == "expired" and expired["photos"] == []
    assert assign(full_env, photo, OTHER).json()["remaining_copies"]["growth_video_count"] == 0
