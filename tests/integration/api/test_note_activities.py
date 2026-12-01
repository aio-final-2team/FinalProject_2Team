"""[TEST] 활동 묶음 초안·사진 검사·재생성을 mock·DB 같은 HTTP로 확인해요."""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_daily_notes import batch, note_backend as note_backend
from tests.integration.api.test_resources import note_list


def item(**changes):
    return {"title": "[TEST] 블록 놀이", "text": "[TEST] 블록으로 탑을 쌓았어요.",
            "sources": ["teacher_text", "daily_record", "photo", "teacher"], "confirmed": True, **changes}


def submit(client, teacher, **changes):
    return client.post(BASE + "/daily-notes/drafts", headers=teacher,
                       json={**batch(), "supplies": "[TEST] 수건", **changes})


def inputs(mode):
    if mode == "mock":
        return [{**entry.__dict__} for entry in store.state().note_inputs.values()]
    with transaction() as connection:
        return [dict(r) for r in connection.execute(text("SELECT * FROM daily_note_inputs")).mappings()]


def photo(mode, *, classroom_id=seed.CLASS_STAR, org_id=seed.ORG, taken_on=None, status="ready"):
    row = {"id": uuid4(), "org_id": org_id, "classroom_id": classroom_id,
           "taken_on": taken_on or date.fromisoformat(batch()["note_date"]), "status": status,
           "uploaded_by": seed.TEACHER if org_id == seed.ORG else seed.NEIGHBORHOOD_PARENT}
    if mode == "mock":
        store.state().class_photos[row["id"]] = row
    else:
        with transaction() as connection:
            connection.execute(text("""
                INSERT INTO class_photos
                    (id,org_id,classroom_id,taken_on,status,uploaded_by,storage_path,media_type,size_bytes,sha256)
                VALUES (:id,:org_id,:classroom_id,:taken_on,:status,:uploaded_by,:path,'image/jpeg',1,:sha)
            """), {**row, "path": f"[TEST]/{row['id']}.jpg", "sha": "0" * 64})
    return str(row["id"])


def test_note_activity_items_build_text_take_precedence_and_survive_regenerate(client, teacher, note_backend):
    cover = photo(note_backend)
    items = [item(cover_photo_id=cover, photo_ids=[cover]),
             item(title="[TEST] 책 읽기", text="[TEST] 그림책을 읽었어요.", sources=["teacher"])]
    response = submit(client, teacher, activities="[TEST] 사용하지 않을 옛 글", activity_items=items)
    assert response.status_code == 202, response.text
    saved = inputs(note_backend)[0]
    expected_text = "\n".join(f"{i['title']}: {i['text']}" for i in items)
    assert saved["activities"] == expected_text
    expected_items = [items[0], {**items[1], "cover_photo_id": None, "photo_ids": []}]
    assert saved["activity_items"] == expected_items
    notes = note_list(client, teacher).json()["items"]
    assert len(notes) == 20
    assert all(next(line for line in n["content"]["items"] if line["key"] == "day")["value"] == expected_text
               for n in notes)
    response = client.post(f"{BASE}/daily-notes/drafts/{saved['id']}/regenerate", headers=teacher)
    assert response.status_code == 202, response.text
    after = inputs(note_backend)[0]
    assert after["activity_items"] == expected_items and after["activities"] == expected_text
    assert note_list(client, teacher).json()["items"][0]["content"] == notes[0]["content"]
    # 같은 날 재접수는 기존 입력을 덮어쓰지 않아요.
    assert submit(client, teacher, activity_items=[item(text="[TEST] 바꾸지 않아요")]).status_code == 200
    assert inputs(note_backend)[0]["activity_items"] == expected_items


@pytest.mark.parametrize("extra", [{}, {"activity_items": []}])
def test_note_activity_legacy_text_defaults_to_empty_items(client, teacher, note_backend, extra):
    assert submit(client, teacher, activities="[TEST] 기존 활동 글", **extra).status_code == 202
    assert inputs(note_backend)[0]["activity_items"] == []
    assert inputs(note_backend)[0]["activities"] == "[TEST] 기존 활동 글"


def test_note_activity_items_without_legacy_text_accept_six_full_items(client, teacher, note_backend):
    items = [item(title="가" * 50, text="나" * 500) for _ in range(6)]
    response = submit(client, teacher, activity_items=items)
    assert response.status_code == 202, response.text
    assert inputs(note_backend)[0]["activities"] == "\n".join(f"{i['title']}: {i['text']}" for i in items)


@pytest.mark.parametrize("body", [
    {}, {"activity_items": []}, {"activities": None}, {"activities": "   "},
    {"activity_items": [item()] * 7}, {"activity_items": [item(title="가" * 51)]},
    {"activity_items": [item(title=" ")]}, {"activity_items": [item(text="나" * 501)]},
    {"activity_items": [item(text=" ")]}, {"activity_items": [item(sources=["unknown"])]},
    {"activity_items": [item(cover_photo_id="bad")]}, {"activity_items": [item(photo_ids=["bad"])]},
    {"activity_items": [{k: v for k, v in item().items() if k != "confirmed"}]},
])
def test_note_activity_schema_rejects_invalid_inputs_without_saving(client, teacher, note_backend, body):
    err(submit(client, teacher, **body), 422, "VALIDATION_FAILED")
    assert inputs(note_backend) == []


def test_note_activity_unconfirmed_has_specific_error_and_no_writes(client, teacher, note_backend):
    response = submit(client, teacher, activity_items=[item(), item(confirmed=False)])
    err(response, 422, "ACTIVITY_UNCONFIRMED")
    assert response.json()["error"]["message"] == "확인 안 한 활동이 있어요. 확인하거나 빼 주세요."
    assert inputs(note_backend) == []


def test_note_activity_three_distinct_covers_can_repeat_across_six_items(client, teacher, note_backend):
    covers = [photo(note_backend) for _ in range(3)]
    items = [item(cover_photo_id=cover) for cover in covers * 2]
    assert submit(client, teacher, activity_items=items).status_code == 202
    assert [i["cover_photo_id"] for i in inputs(note_backend)[0]["activity_items"]] == covers * 2


def test_note_activity_four_distinct_covers_rejected_without_saving(client, teacher, note_backend):
    items = [item(cover_photo_id=photo(note_backend)) for _ in range(4)]
    err(submit(client, teacher, activity_items=items), 422, "VALIDATION_FAILED")
    assert inputs(note_backend) == []


@pytest.mark.parametrize("status", ["processing", "blurry", "ready", "published"])
def test_note_activity_cover_accepts_every_nonremoved_status(client, teacher, note_backend, status):
    cover = photo(note_backend, status=status)
    assert submit(client, teacher, activity_items=[item(cover_photo_id=cover)]).status_code == 202
    assert inputs(note_backend)[0]["activity_items"][0]["cover_photo_id"] == cover


@pytest.mark.parametrize("kind", ["other_class", "other_date", "other_org", "removed", "missing"])
def test_note_activity_cover_scope_and_removal_rejected_with_photo_id(client, teacher, note_backend, kind):
    changes = {"other_class": {"classroom_id": seed.CLASS_SUN},
               "other_date": {"taken_on": date.fromisoformat(batch()["note_date"]) - timedelta(days=1)},
               "other_org": {"org_id": seed.NEIGHBORHOOD_ORG, "classroom_id": seed.NEIGHBORHOOD_CLASS},
               "removed": {"status": "removed"}, "missing": {}}[kind]
    cover = str(uuid4()) if kind == "missing" else photo(note_backend, **changes)
    response = submit(client, teacher, activity_items=[item(cover_photo_id=cover)])
    err(response, 422, "VALIDATION_FAILED")
    assert response.json()["error"]["details"]["photo_id"] == cover
    assert inputs(note_backend) == []
