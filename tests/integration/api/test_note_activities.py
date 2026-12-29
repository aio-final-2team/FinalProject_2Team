"""[TEST] 활동 묶음 초안·사진 검사·재생성을 mock·DB 같은 HTTP로 확인해요."""

from datetime import date, timedelta
from dataclasses import replace
from io import BytesIO
import base64
import json
import sys
from threading import Event
from types import SimpleNamespace
from uuid import UUID, uuid4

from PIL import Image
import pytest
from sqlalchemy import text

from agents import llm
from app import backend
from app.core import media, note_activities as rules
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_daily_notes import batch, confirm_all, note_backend as note_backend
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
    expected_text = "\n".join(i["text"] for i in items)  # 제목은 학부모 글에 넣지 않아요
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
    assert inputs(note_backend)[0]["activities"] == "\n".join(i["text"] for i in items)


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


@pytest.fixture
def suggest_env(note_backend, monkeypatch, tmp_path):
    monkeypatch.delenv("PHOTO_ACTIVITY_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return note_backend


def suggest_photo(mode, **changes):
    key = photo(mode, **changes)
    path = f"[TEST]/{key}.jpg"
    if mode == "mock":
        store.state().class_photos[next(p for p in store.state().class_photos if str(p) == key)]["storage_path"] = path
    output = BytesIO()
    exif = Image.Exif()
    exif[270] = "[TEST] private location"
    exif[274] = 6
    exif[34853] = {1: "N", 3: "E"}
    Image.new("RGB", (1600, 800), (40, 120, 60)).save(output, "JPEG", exif=exif, comment=b"[TEST] private comment")
    media.path(path).parent.mkdir(parents=True, exist_ok=True)
    media.path(path).write_bytes(output.getvalue())
    return key


def confirmed_photo(mode, **changes):
    """아이가 없는 단색 사진을 담당 교사가 확인한 뒤 제안에 써요."""
    if mode == "mock":
        from app.mock import class_photos
    else:
        from app.modules.photos import class_photos
    key = suggest_photo(mode, **changes)
    class_photos.confirm_no_children(backend.users.get_user(seed.TEACHER), UUID(key), True)
    return key


def suggest(client, teacher, ids, *, classroom_id=seed.CLASS_STAR, **changes):
    return client.post(f"{BASE}/classrooms/{classroom_id}/note-activities/suggest", headers=teacher,
                       json={"note_date": batch()["note_date"], "photo_ids": ids, **changes})


def suggestion_events(mode):
    if mode == "mock":
        return [e.detail for e in store.state().events if e.action == "note_activities_suggested"]
    with transaction() as connection:
        return list(connection.scalars(text("SELECT detail FROM events WHERE action='note_activities_suggested'")))


def suggestion_content(response):
    result = response.json()
    ids = [str(UUID(row.pop("candidate_id"))) for row in result["activities"]]
    assert len(set(ids)) == len(ids)
    return result


def model_answer(ids, **changes):
    return {"activities": [{"title": f"[TEST] 활동 {i}", "text": "[TEST] 활동 장면이에요.",
                            "photo_ids": ids, "cover_photo_id": ids[0] if ids else None,
                            "sources": ["photo"], "confirmed": False, **changes} for i in range(3)],
            "unused_photo_ids": []}


def fake_openai(monkeypatch, answer, *, fail=None):
    seen = {"calls": 0}

    def create(**options):
        seen.update(options)
        seen["calls"] += 1
        if fail is not None:
            raise fail
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])

    def factory(**options):
        seen["client"] = options
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    import openai
    monkeypatch.setattr(openai, "OpenAI", factory)
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    return seen


@pytest.mark.parametrize("count", [1, 10])
def test_note_activity_suggest_mock_is_deterministic_and_audits_only_counts(client, teacher, suggest_env, count):
    ids = [confirmed_photo(suggest_env, status="published" if i % 2 else "ready") for i in range(count)]
    first = suggest(client, teacher, ids, teacher_text="[TEST] 블록으로 탑을 쌓았어요.")
    assert first.status_code == 200, first.text
    second = suggest(client, teacher, ids, teacher_text="[TEST] 블록으로 탑을 쌓았어요.").json()
    first_rows, second_rows = first.json()["activities"], second["activities"]
    assert {row["candidate_id"] for row in first_rows}.isdisjoint(row["candidate_id"] for row in second_rows)
    assert [{k: v for k, v in row.items() if k != "candidate_id"} for row in first_rows] == [
        {k: v for k, v in row.items() if k != "candidate_id"} for row in second_rows]
    rows = first.json()["activities"]
    # 적은 활동이 하나면 사진이 몇 장이든 후보도 하나예요. 사진을 돌려 써서 개수를 채우지 않아요.
    assert [(row["text"], row["photo_ids"]) for row in rows] == [("[TEST] 블록으로 탑을 쌓았어요.", ids)]
    assert rows[0]["confirmed"] is True and rows[0]["sources"] == ["teacher_text"] and rows[0]["check_note"] is None
    assert first.json()["unused_photo_ids"] == []
    events = suggestion_events(suggest_env)
    assert len(events) == 2
    assert all({k: v for k, v in event.items() if k != "trace_id"} == {
        "photo_count": count, "activity_count": len(rows), "provider": "mock"} for event in events)
    # 글이 없으면 사진에서 짐작한 후보 하나예요. 글은 학부모에게 그대로 가서 선생님에게 하는 말은 확인 안내 칸으로 나눠요.
    row, = suggest(client, teacher, ids).json()["activities"]
    assert (row["confirmed"], row["sources"], row["photo_ids"]) == (False, ["photo"], ids)
    assert row["check_note"] == rules.CHECK_NOTE and "확인해 주세요" not in row["text"]


@pytest.fixture(autouse=True)
def activity_login_backend(note_backend, monkeypatch):
    if note_backend == "db":
        from app.modules.accounts import accounts
        from app.modules.consents import consents
    else:
        from app.mock import accounts, consents
    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "consents", consents)


@pytest.fixture
def consent_suggest_env(suggest_env, monkeypatch):
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    calls = []
    monkeypatch.setattr(rules, "bounded_openai", lambda payload, photos: calls.append(payload) or
                        model_answer(payload["photo_ids"]))
    return suggest_env, calls


@pytest.mark.parametrize("actor,uid", [("teacher", seed.TEACHER), ("director", seed.DIRECTOR)])
def test_note_activity_suggest_requires_current_consent_before_provider(
        client, request, consent_suggest_env, monkeypatch, actor, uid):
    from tests.integration.api.test_consents import expire

    mode, calls = consent_suggest_env
    headers = request.getfixturevalue(actor)
    ids = [confirmed_photo(mode)]
    expire(mode, uid)
    assert client.get(BASE + "/consents", headers=headers).json()["complete"] is False
    reads = []
    original = media.path
    monkeypatch.setattr(media, "path", lambda *args: reads.append(args) or original(*args))
    err(suggest(client, headers, ids), 403, "CONSENT_REQUIRED")
    assert calls == reads == [] and suggestion_events(mode) == []
    # 사진 유효성 확인보다도 동의가 먼저예요.
    err(suggest(client, headers, [str(uuid4())]), 403, "CONSENT_REQUIRED")
    assert calls == reads == []


@pytest.mark.parametrize("missing", ["ai_processing", "child_info", "unknown", None])
def test_suggest_checks_every_face_before_openai(client, teacher, consent_suggest_env, missing):
    mode, calls = consent_suggest_env
    ids = [confirmed_photo(mode), suggest_photo(mode)]
    child = None if missing == "unknown" else seed.CHILD
    face = {"id": uuid4(), "photo_id": UUID(ids[1]), "child_id": child, "org_id": seed.ORG,
            "decision": "auto" if child else "unknown", "decided_by": seed.TEACHER if child else None,
            "decided_at": store.now() if child else None}
    if mode == "mock":
        state = store.state()
        state.class_photo_faces[face["id"]] = face
        if child and missing:
            state.consents.pop((seed.ORG, seed.PARENT, missing, CONSENT_VERSION))
    else:
        with transaction() as connection:
            connection.execute(text("""INSERT INTO class_photo_faces
                (id,org_id,photo_id,child_id,box,det,decision,decided_by,decided_at)
                VALUES (:id,:org_id,:photo_id,:child_id,'[0,0,10,10]',0.99,:decision,:decided_by,:decided_at)"""), face)
            if child and missing:
                assert connection.execute(text("""DELETE FROM user_consents
                    WHERE org_id=:org AND user_id=:user AND item=:item AND terms_version=:version"""),
                    {"org": seed.ORG, "user": seed.PARENT, "item": missing, "version": CONSENT_VERSION}).rowcount == 1
    response = suggest(client, teacher, ids)
    if missing is None:
        assert response.status_code == 200 and len(calls) == 1 and calls[0]["photo_ids"] == ids
        return
    assert response.status_code == 200, response.text
    assert response.json()["skipped_photo_count"] == 1
    assert response.json()["skipped_photos"] == [{
        "photo_id": ids[1], "reason": "교사가 사진 속 모든 얼굴을 확인하고 보호자 동의가 있는 사진을 골라 주세요."}]
    assert len(calls) == 1 and calls[0]["photo_ids"] == ids[:1]
    assert len(suggestion_events(mode)) == 1


def test_note_activity_suggest_current_consent_keeps_provider_result(client, teacher, consent_suggest_env):
    mode, calls = consent_suggest_env
    ids = [confirmed_photo(mode)]
    assert client.get(BASE + "/consents", headers=teacher).json()["complete"] is True
    response = suggest(client, teacher, ids)
    assert response.status_code == 200, response.text
    assert len(calls) == 1 and calls[0]["photo_ids"] == ids
    assert suggestion_content(response) == {"activities": [{**row, "check_note": rules.CHECK_NOTE} for row in model_answer(ids)["activities"]],
                               "unused_photo_ids": [], "skipped_photos": [], "skipped_photo_count": 0}
    assert len(suggestion_events(mode)) == 1


@pytest.mark.parametrize("actor,status", [("teacher_other", 403), ("parent", 403), ("director", 200)])
def test_note_activity_suggest_requires_own_homeroom_or_director(client, suggest_env, request, actor, status):
    headers = request.getfixturevalue(actor)
    response = suggest(client, headers, [confirmed_photo(suggest_env)])
    assert response.status_code == status, response.text


@pytest.mark.parametrize("assignment", ["assistant", "expired", "future", "today"])
def test_note_activity_suggest_checks_homeroom_period_today(client, teacher, suggest_env, assignment):
    today = store.now().date()
    yesterday = today - timedelta(days=1)
    key = confirmed_photo(suggest_env, taken_on=yesterday)
    start = today + timedelta(days=1) if assignment == "future" else today - timedelta(days=2)
    end = start if assignment == "future" else today - timedelta(days=1) if assignment == "expired" else today
    if suggest_env == "mock":
        row = next(s for s in store.state().classroom_staff if s.user_id == seed.TEACHER)
        row.is_homeroom, row.valid_from, row.valid_to = assignment != "assistant", start, end
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE classroom_staff SET is_homeroom=:home,valid_from=:start,valid_to=:end "
                                    "WHERE user_id=:id AND classroom_id=:class"),
                               {"home": assignment != "assistant", "start": start, "end": end,
                                "id": seed.TEACHER, "class": seed.CLASS_STAR})
    # 사진 날짜가 과거여도 배정은 오늘을 기준으로 검사해요.
    response = suggest(client, teacher, [key], note_date=str(yesterday))
    assert response.status_code == (200 if assignment == "today" else 403), response.text


def test_note_activity_suggest_other_org_and_missing_class_return_404(client, director, suggest_env):
    for classroom in (seed.NEIGHBORHOOD_CLASS, uuid4()):
        err(suggest(client, director, [str(uuid4())], classroom_id=classroom), 404, "NOT_FOUND")


def test_note_activity_suggest_real_org(client, teacher, suggest_env):
    if suggest_env == "mock":
        store.state().organizations[seed.ORG]["is_virtual"] = False
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE organizations SET is_virtual=false WHERE id=:id"), {"id": seed.ORG})
    response = suggest(client, teacher, [confirmed_photo(suggest_env)])
    assert response.status_code == 200, response.text
    assert response.json()["activities"] and len(suggestion_events(suggest_env)) == 1


@pytest.mark.parametrize("kind", ["other_class", "other_date", "other_org", "blurry", "processing", "removed", "missing"])
def test_note_activity_suggest_rejects_out_of_scope_and_unready_photos(client, teacher, suggest_env, monkeypatch, kind):
    changes = {"other_class": {"classroom_id": seed.CLASS_SUN},
               "other_date": {"taken_on": store.now().date() - timedelta(days=1)},
               "other_org": {"org_id": seed.NEIGHBORHOOD_ORG, "classroom_id": seed.NEIGHBORHOOD_CLASS},
               "blurry": {"status": "blurry"}, "processing": {"status": "processing"},
               "removed": {"status": "removed"}, "missing": {}}[kind]
    key = str(uuid4()) if kind == "missing" else photo(suggest_env, **changes)
    monkeypatch.setattr(rules, "suggest", lambda *args: pytest.fail("[TEST] 사진 검사 뒤에만 공급자를 불러요"))
    response = suggest(client, teacher, [confirmed_photo(suggest_env), key])
    err(response, 422, "VALIDATION_FAILED")
    assert response.json()["error"]["details"]["photo_id"] == key
    assert suggestion_events(suggest_env) == []


@pytest.mark.parametrize("kind", ["empty", "eleven", "duplicate", "bad_id", "future", "long_text"])
def test_note_activity_suggest_validates_request(client, teacher, suggest_env, kind):
    key = str(uuid4())
    ids = {"empty": [], "eleven": [str(uuid4()) for _ in range(11)], "duplicate": [key, key],
           "bad_id": ["bad"], "future": [key], "long_text": [key]}[kind]
    changes = {"note_date": str(store.now().date() + timedelta(days=1))} if kind == "future" else {}
    if kind == "long_text":
        changes["teacher_text"] = "가" * 1001
    err(suggest(client, teacher, ids, **changes), 422, "VALIDATION_FAILED")
    assert suggestion_events(suggest_env) == []


def test_note_activity_suggest_openai_resizes_strips_metadata_masks_text_and_filters_ids(
        client, teacher, suggest_env, monkeypatch):
    ids = [confirmed_photo(suggest_env) for _ in range(2)]
    before = {p.name: p.read_bytes() for p in media.path("[TEST]").iterdir()}
    answer = model_answer([ids[0], str(uuid4()), "invalid-id"], sources=["photo"], confirmed=True)
    answer["activities"][0]["cover_photo_id"] = str(uuid4())
    seen = fake_openai(monkeypatch, json.dumps(answer))
    monkeypatch.setenv("LLM_MODEL_PHOTO", "[TEST] photo-model")
    name = store.state().children[seed.CHILD].display_name
    record_body = f"[TEST] {name}와 블록 놀이, 연락 010-1234-5678, test@example.org"
    if suggest_env == "mock":
        records = store.state().daily_records
        key = uuid4()
        records[key] = {"id": key, "org_id": seed.ORG, "classroom_id": seed.CLASS_STAR, "child_id": seed.CHILD,
                        "note_date": store.now().date(), "body": record_body, "deleted_at": None, "created_at": store.now()}
        records[uuid4()] = {**records[key], "body": "[TEST] 우리 반 건강 기록"}
        records[uuid4()] = {**records[key], "body": "[TEST] 삭제된 비밀 기록", "deleted_at": store.now()}
        records[uuid4()] = {**records[key], "body": "[TEST] 다른 날짜 비밀 기록", "note_date": date(2020, 1, 1)}
        records[uuid4()] = {**records[key], "body": "[TEST] 다른 반 비밀 기록", "classroom_id": seed.CLASS_SUN}
    else:
        with transaction() as connection:
            for classroom, child, day, body, deleted in [
                (seed.CLASS_STAR, seed.CHILD, store.now().date(), record_body, None),
                (seed.CLASS_STAR, seed.CHILD, store.now().date(), "[TEST] 우리 반 건강 기록", None),
                (seed.CLASS_STAR, seed.CHILD, store.now().date(), "[TEST] 삭제된 비밀 기록", store.now()),
                (seed.CLASS_STAR, seed.CHILD, date(2020, 1, 1), "[TEST] 다른 날짜 비밀 기록", None),
                (seed.CLASS_SUN, seed.CHILD_OTHER, store.now().date(), "[TEST] 다른 반 비밀 기록", None)]:
                connection.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id,deleted_at)
                    VALUES (:org,:class,:child,:day,:body,:author,:deleted)"""),
                    {"org": seed.ORG, "class": classroom, "child": child, "day": day, "body": body,
                     "author": seed.TEACHER, "deleted": deleted})
    response = suggest(client, teacher, ids, teacher_text=record_body)
    assert response.status_code == 200, response.text
    assert seen["calls"] == 1 and seen["client"] == {"timeout": 30.0, "max_retries": 0}
    assert seen["model"] == "[TEST] photo-model" and seen["response_format"] == {"type": "json_object"}
    content = seen["messages"][1]["content"]
    payload = json.loads(content[0]["text"])
    # 반 공통 글이라 아이별 관찰 기록은 하나도 보내지 않아요(자리는 비워 두고 입력 모양은 그대로).
    assert payload["photo_ids"] == ids and payload["daily_records"] == []
    assert name not in content[0]["text"] and "010-1234-5678" not in content[0]["text"]
    assert "test@example.org" not in content[0]["text"] and "[TEST] 우리 반 건강 기록" not in content[0]["text"]
    assert "○○" in payload["teacher_text"]
    images = [part for part in content if part["type"] == "image_url"]
    assert len(images) == 2
    for part in images:
        prefix, encoded = part["image_url"]["url"].split(",", 1)
        assert prefix == "data:image/jpeg;base64"
        with Image.open(BytesIO(base64.b64decode(encoded))) as image:
            assert image.format == "JPEG" and image.size == (512, 1024)
            assert not image.getexif() and not image.info.get("comment") and "icc_profile" not in image.info
    assert {p.name: p.read_bytes() for p in media.path("[TEST]").iterdir()} == before
    result = response.json()
    assert all(row["photo_ids"] == [ids[0]] and row["confirmed"] is False for row in result["activities"])
    assert result["activities"][0]["cover_photo_id"] is None
    assert result["unused_photo_ids"] == [ids[1]]
    assert suggestion_events(suggest_env)[0]["provider"] == "openai"


@pytest.mark.parametrize("failure", ["missing_key", "timeout", "invalid_json", "invalid_shape", "unsupported_provider"])
def test_note_activity_suggest_provider_failures_are_503_without_success_event(
        client, teacher, suggest_env, monkeypatch, failure):
    key = confirmed_photo(suggest_env)
    if failure == "missing_key":
        monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    elif failure == "unsupported_provider":
        monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "bad")
    else:
        fake_openai(monkeypatch, "broken" if failure == "invalid_json" else "{}",
                    fail=TimeoutError("[TEST] private error") if failure == "timeout" else None)
    response = suggest(client, teacher, [key])
    err(response, 503, "AI_UNAVAILABLE")
    assert response.json()["error"]["message"] == "지금은 활동 글을 제안하지 못해요. 직접 적어 주세요."
    assert response.json()["error"]["details"] == {} and suggestion_events(suggest_env) == []


@pytest.mark.parametrize("count", [1, 2, 4, 6, 7, 8])
def test_note_activity_suggest_accepts_short_answers_and_keeps_first_six(
        client, teacher, suggest_env, monkeypatch, count):
    ids = [confirmed_photo(suggest_env) for _ in range(2)]
    template = model_answer(ids[:1])["activities"][0]
    answer = {"activities": [{**template, "title": f"[TEST] 활동 {i}",
                              "photo_ids": ids[1:] if i > 5 else ids[:1],
                              "cover_photo_id": ids[1] if i > 5 else ids[0]} for i in range(count)]}
    seen = fake_openai(monkeypatch, json.dumps(answer))
    response = suggest(client, teacher, ids)
    assert response.status_code == 200, response.text
    result = response.json()
    assert len({row["candidate_id"] for row in result["activities"]}) == min(count, 6)
    assert [{k: v for k, v in row.items() if k != "candidate_id"} for row in result["activities"]] == [
        {**row, "check_note": rules.CHECK_NOTE} for row in answer["activities"][:6]]
    assert result["unused_photo_ids"] == ids[1:]
    assert seen["calls"] == 1
    event = suggestion_events(suggest_env)[0]
    if suggest_env == "db":
        assert event.pop("elapsed_ms") >= 0  # DB 판은 사진 모델을 부른 사건에 걸린 시간 칸이 더 붙어요
    assert {k: v for k, v in event.items() if k != "trace_id"} == {
        "photo_count": 2, "activity_count": min(count, 6), "provider": "openai"}


@pytest.mark.parametrize("kind", ["empty", "long_title", "long_text", "bad_source", "bad_confirmed", "bad_photo_ids",
                                 "missing_field", "not_object"])
def test_note_activity_suggest_keeps_valid_items(client, teacher, suggest_env, monkeypatch, kind):
    ids = [confirmed_photo(suggest_env) for _ in range(2)]
    answer = model_answer(ids[:1])
    answer["activities"] = answer["activities"][:1]
    if kind == "empty":
        answer["activities"] = []
    elif kind == "missing_field":
        del answer["activities"][0]["title"]
    elif kind == "not_object":
        answer["activities"][0] = None
    else:
        changes = {"long_title": {"title": "[TEST] " + "가" * 51}, "long_text": {"text": "[TEST] " + "가" * 501},
                   "bad_source": {"sources": ["teacher"]}, "bad_confirmed": {"confirmed": "true"},
                   "bad_photo_ids": {"photo_ids": ids[0]}}[kind]
        answer["activities"][0].update(changes)
    valid = model_answer(ids[1:])["activities"][0]
    if kind != "empty":
        answer["activities"].append(valid)
    fake_openai(monkeypatch, json.dumps(answer))
    response = suggest(client, teacher, ids)
    if kind == "empty":
        err(response, 503, "AI_UNAVAILABLE")
        assert suggestion_events(suggest_env) == []
        return
    assert response.status_code == 200, response.text
    assert suggestion_content(response) == {"activities": [{**valid, "check_note": rules.CHECK_NOTE}], "unused_photo_ids": ids[:1],
                               "skipped_photos": [], "skipped_photo_count": 0}
    assert suggestion_events(suggest_env)[0]["activity_count"] == 1


def test_note_activity_suggest_all_invalid_items_are_503(client, teacher, suggest_env, monkeypatch):
    key = confirmed_photo(suggest_env)
    fake_openai(monkeypatch, json.dumps({"activities": [None, {"title": "[TEST] 잘못된 활동"}]}))
    err(suggest(client, teacher, [key]), 503, "AI_UNAVAILABLE")
    assert suggestion_events(suggest_env) == []


def test_note_activity_suggest_text_evidence_keeps_confirmation_without_inventing_sources(
        client, teacher, suggest_env, monkeypatch):
    key = confirmed_photo(suggest_env)
    answer = model_answer([key], sources=["teacher_text", "daily_record", "photo", "photo"], confirmed=True)
    fake_openai(monkeypatch, json.dumps(answer))
    result = suggest(client, teacher, [key], teacher_text="[TEST] 블록으로 탑을 쌓았어요.")
    assert result.status_code == 200, result.text
    assert all(row["confirmed"] is True and row["sources"] == ["teacher_text", "photo"]
               for row in result.json()["activities"])
    result = suggest(client, teacher, [key])
    assert result.status_code == 200, result.text
    assert all(row["confirmed"] is False and row["sources"] == ["photo"] for row in result.json()["activities"])


@pytest.mark.parametrize("note,confirmed,expected", [
    ("[TEST] 블록이 보여서 짐작했어요.", False, "[TEST] 블록이 보여서 짐작했어요."),
    ("  ", False, None), (None, False, None), ("[TEST] 안내", True, "confirmed"),
])
def test_note_activity_suggest_check_note_only_on_unconfirmed(client, teacher, suggest_env, monkeypatch,
                                                              note, confirmed, expected):
    key = confirmed_photo(suggest_env)
    sources = ["teacher_text", "photo"] if confirmed else ["photo"]
    fake_openai(monkeypatch, json.dumps(model_answer([key], check_note=note, sources=sources, confirmed=confirmed)))
    result = suggest(client, teacher, [key], teacher_text="[TEST] 블록으로 탑을 쌓았어요." if confirmed else None)
    assert result.status_code == 200, result.text
    want = None if expected == "confirmed" else (expected or rules.CHECK_NOTE)
    assert all(row["check_note"] == want and row["confirmed"] is confirmed for row in result.json()["activities"])


def test_note_activity_suggest_rejects_long_check_note(client, teacher, suggest_env, monkeypatch):
    key = confirmed_photo(suggest_env)
    fake_openai(monkeypatch, json.dumps(model_answer([key], check_note="가" * 201)))
    err(suggest(client, teacher, [key]), 503, "AI_UNAVAILABLE")


def test_note_draft_ignores_check_note_from_screen(client, teacher, note_backend):
    """화면이 후보를 그대로 돌려보내도 확인 안내는 알림장 글에 안 들어가요."""
    item = {"title": "[TEST] 그림", "text": "[TEST] 이젤에 그림을 그렸어요.", "sources": ["photo", "teacher"],
            "confirmed": True, "check_note": "[TEST] 맞는지 확인해 주세요."}
    from app.api.schemas.actions import NoteDraftIn
    body = NoteDraftIn(classroom_id="00000000-0000-4000-8000-000000000101", note_date="2026-12-01",
                            supplies="", activity_items=[item])
    assert body.activities == "[TEST] 이젤에 그림을 그렸어요."
    assert "check_note" not in body.activity_items[0].model_dump()


def test_note_activity_suggest_deadline_stops_waiting_without_retry_or_late_event(client, teacher, suggest_env, monkeypatch):
    key = confirmed_photo(suggest_env)
    entered, release, finished = Event(), Event(), Event()

    def slow(*args):
        entered.set()
        release.wait(2)
        finished.set()
        return model_answer([key])

    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    monkeypatch.setattr(rules, "openai_suggest", slow)
    monkeypatch.setattr(llm, "TIMEOUT_SECONDS", .02)
    try:
        err(suggest(client, teacher, [key]), 503, "AI_UNAVAILABLE")
        assert entered.is_set() and not finished.is_set()
    finally:
        release.set()
        assert finished.wait(1)
    assert suggestion_events(suggest_env) == []


def test_note_activity_suggest_traces_names_only_and_uses_default_model(client, teacher, suggest_env, monkeypatch):
    key = confirmed_photo(suggest_env)
    seen = fake_openai(monkeypatch, json.dumps(model_answer([key])))
    monkeypatch.delenv("LLM_MODEL_PHOTO", raising=False)
    monkeypatch.setenv("LLM_MODEL_DEFAULT", "[TEST] default-model")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "[TEST] fake-key")
    traces = []

    def traceable(**options):
        traces.append(options)
        return lambda func: func

    monkeypatch.setitem(sys.modules, "langsmith", SimpleNamespace(traceable=traceable))
    monkeypatch.setattr(llm, "traced", lambda *args: pytest.fail("[TEST] 사진·본문 추적을 감싸면 안 돼요"))
    assert suggest(client, teacher, [key], teacher_text="[TEST] 비밀 본문").status_code == 200
    assert seen["model"] == "[TEST] default-model" and len(traces) == 1
    assert traces[0]["process_inputs"]({"text": "[TEST] 비밀", "images": ["[TEST] 사진"]}) == {}
    assert traces[0]["process_outputs"]({"output": "[TEST] 비밀 답"}) == {}


@pytest.fixture
def note_photo_env(suggest_env, monkeypatch):
    if suggest_env == "mock":
        from app.mock import class_photos
    else:
        from app.modules.photos import class_photos
    monkeypatch.setattr(backend, "class_photos", class_photos)
    return suggest_env


def file_photo(mode, **changes):
    key = suggest_photo(mode, **changes)
    metadata = media.inspect(media.path(f"[TEST]/{key}.jpg").read_bytes())
    if mode == "mock":
        store.state().class_photos[UUID(key)].update(metadata, created_at=store.now())
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE class_photos SET media_type=:media_type,size_bytes=:size_bytes,sha256=:sha256 "
                                    "WHERE id=:id"), {**metadata, "id": UUID(key)})
    return key


def unlink_guardian(mode, child, guardian):
    if mode == "mock":
        store.state().children[child].guardian_ids.remove(guardian)
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM child_guardians WHERE child_id=:child AND user_id=:user"),
                               {"child": child, "user": guardian})


def test_note_activity_photos_shared_in_order_only_after_own_child_sent(
        client, teacher, director, parent, parent_other, note_photo_env):
    first, second, unused = [file_photo(note_photo_env) for _ in range(3)]
    items = [item(title="[TEST] 첫 활동", cover_photo_id=second, photo_ids=[first, second, unused]),
             item(title="[TEST] 다음 활동", cover_photo_id=first),
             item(title="[TEST] 같은 사진", cover_photo_id=second)]
    expected = [{"photo_id": key, "file_url": f"{BASE}/class-photos/{key}/file", "caption": title}
                for key, title in ((second, "[TEST] 첫 활동"), (first, "[TEST] 다음 활동"))]
    assert submit(client, teacher, activity_items=items).status_code == 202
    listed = note_list(client, teacher).json()["items"]
    assert len(listed) == 20 and all(note["photos"] == expected for note in listed)
    assert all(note["photos"] == expected for note in note_list(client, director).json()["items"])
    detail = client.patch(f"{BASE}/daily-notes/{listed[0]['id']}", headers=teacher, json={})
    assert detail.status_code == 200 and detail.json()["note"]["photos"] == expected
    public_params = {"date": batch()["note_date"]}
    assert client.get(BASE + "/daily-notes", headers=parent, params=public_params).json()["items"] == []
    for photo in expected:
        err(client.get(photo["file_url"], headers=parent), 404, "NOT_FOUND")
    confirm_all(client, teacher, listed)
    sent = client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200 and sent.json()["sent_count"] == 20
    public = client.get(BASE + "/daily-notes", headers=parent, params=public_params).json()["items"]
    assert len(public) == 1 and public[0]["photos"] == expected and public[0]["status"] == "sent"
    # 다른 아이도 같은 반 발송 묶음이면 같은 대표 사진을 받아요.
    assert client.get(expected[0]["file_url"], headers=parent_other).status_code == 200
    for photo in expected:
        response = client.get(photo["file_url"], headers=parent)
        original = media.path(f"[TEST]/{photo['photo_id']}.jpg").read_bytes()
        assert response.status_code == 200 and response.content == original
        assert response.headers["cache-control"] == "private, no-store"
        assert int(response.headers["content-length"]) == len(original)
    err(client.get(f"{BASE}/class-photos/{unused}/file", headers=parent), 404, "NOT_FOUND")
    # 대표 사진을 발송해도 가정 공개 목록·사진 상태는 바뀌지 않아요.
    gallery = client.get(BASE + "/class-photos", headers=parent)
    assert gallery.status_code == 200 and gallery.json()["items"] == []
    # 같은 반의 다른 아이에게 보냈어도 내 아이가 미발송이면 파일을 열 수 없어요.
    own_note = public[0]
    for status in ("ready", "sent"):
        if note_photo_env == "mock":
            store.state().notes[UUID(own_note["id"])].status = status
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE daily_notes SET status=:status WHERE id=:id"),
                                   {"status": status, "id": UUID(own_note["id"])})
        response = client.get(expected[0]["file_url"], headers=parent)
        if status == "ready":
            err(response, 404, "NOT_FOUND")
        else:
            assert response.status_code == 200
    unlink_guardian(note_photo_env, seed.demo_id("503"), seed.PARENT_OTHER)
    err(client.get(expected[0]["file_url"], headers=parent_other), 404, "NOT_FOUND")
    assert client.get(BASE + "/daily-notes", headers=parent_other, params=public_params).json()["items"] == []
    unlink_guardian(note_photo_env, seed.CHILD, seed.PARENT)
    err(client.get(expected[0]["file_url"], headers=parent), 404, "NOT_FOUND")
    assert client.get(BASE + "/daily-notes", headers=parent, params=public_params).json()["items"] == []


@pytest.mark.parametrize("change", ["removed", "other_date", "other_class"])
def test_note_activity_photos_drop_deleted_or_out_of_scope_covers_after_send(
        client, teacher, parent, note_photo_env, change):
    key = file_photo(note_photo_env)
    assert submit(client, teacher, activity_items=[item(cover_photo_id=key)]).status_code == 202
    confirm_all(client, teacher, note_list(client, teacher).json()["items"])
    assert client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).status_code == 200
    field, value = {"removed": ("status", "removed"),
                    "other_date": ("taken_on", date(2020, 1, 1)),
                    "other_class": ("classroom_id", seed.CLASS_SUN)}[change]
    before = [n["content"] for n in note_list(client, teacher).json()["items"]]
    if change == "removed":
        assert client.delete(f"{BASE}/class-photos/{key}", headers=teacher).status_code == 204
    elif note_photo_env == "mock":
        store.state().class_photos[UUID(key)][field] = value
    else:
        with transaction() as connection:
            connection.execute(text(f"UPDATE class_photos SET {field}=:value WHERE id=:id"),
                               {"value": value, "id": UUID(key)})
    after = note_list(client, teacher).json()["items"]
    assert all(note["photos"] == [] for note in after) and [n["content"] for n in after] == before
    public = client.get(BASE + "/daily-notes", headers=parent, params={"date": batch()["note_date"]}).json()["items"]
    assert len(public) == 1 and public[0]["photos"] == []
    err(client.get(f"{BASE}/class-photos/{key}/file", headers=parent), 404, "NOT_FOUND")


def test_note_activity_legacy_notes_have_empty_photos(client, teacher, note_photo_env):
    assert submit(client, teacher, activities="[TEST] 사진 없는 알림장").status_code == 202
    assert all(note["photos"] == [] for note in note_list(client, teacher).json()["items"])
