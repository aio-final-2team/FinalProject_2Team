"""[TEST] 임시 DB 사진 메타데이터부터 그래프·저장·HTTP 응답까지 연결해요."""

from db.seeds.pii import seed_text


from dataclasses import replace
from datetime import datetime, timedelta
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from agents import llm
from agents.graphs import daily_note as graph
from agents.graphs import note_gather
from agents.graphs.note_gather import FixtureToolbox
from app.api.schemas.actions import NoteLine
from app.core import users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import runner
from app.modules.daily_notes.note_toolbox import NoteToolbox

BASE = "/api/v1"
DAY = datetime.now(KST).date()


def activity(*ids, title="[TEST] 블록 놀이", text="[TEST] 탑을 쌓았어요.", cover=None):
    return {"title": title, "text": text, "photo_ids": list(ids), "cover_photo_id": cover,
            "sources": ["photo", "teacher"], "confirmed": True}


def toolbox(items, **scope):
    return NoteToolbox(scope.get("org", seed.ORG), scope.get("classroom", seed.CLASS_STAR),
                       scope.get("child", seed.CHILD), DAY, activity_items=items)


@pytest.fixture
def photos(seeded_db):
    count = 0

    def add(*, decision="auto", confirmed=False, child=seed.CHILD, classroom=seed.CLASS_STAR,
            org=seed.ORG, author=seed.TEACHER, day=DAY, status="ready"):
        nonlocal count
        count += 1
        photo_id = uuid4()
        with seeded_db.begin() as connection:
            connection.execute(text("""INSERT INTO class_photos
                (id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status,created_at)
                VALUES (:id,:org,:class,:author,:day,:path,'image/jpeg',1,:sha,:status,:created)"""),
                {"id": photo_id, "org": org, "class": classroom, "author": author, "day": day,
                 "path": f"[TEST]/{photo_id}.jpg", "sha": "0" * 64, "status": status,
                 "created": datetime(2020, 1, 1, tzinfo=KST) + timedelta(seconds=count)})
            connection.execute(text("""INSERT INTO class_photo_faces
                (org_id,photo_id,box,det,decision,child_id,decided_by,decided_at)
                VALUES (:org,:photo,'[1,2,3,4]',1,:decision,:child,:by,:at)"""),
                {"org": org, "photo": photo_id, "decision": decision, "child": child,
                 "by": author if confirmed else None, "at": datetime.now(KST) if confirmed else None})
        return str(photo_id)

    return add


def test_note_toolbox_fixture_contract_and_confirmed_auto_tags(photos):
    confirmed, auto = photos(confirmed=True), photos()
    tb = toolbox([activity(auto, confirmed)])
    assert tb.specs() == FixtureToolbox().specs()[:1]
    result = tb.call("child_photos", {})
    assert result == [
        {"title": "[TEST] 블록 놀이", "content": "[TEST] 탑을 쌓았어요.", "photo_id": pid,
         "tag": tag, "source": {"type": "photo", "photo_id": pid}}
        for pid, tag in ((confirmed, "confirmed"), (auto, "auto"))]
    assert set(result[0]) == set(FixtureToolbox().call("child_photos", {})[0])


@pytest.mark.parametrize("scope", [
    {"decision": "ambiguous"}, {"decision": "unknown", "child": None},
    {"child": seed.demo_id("503")}, {"classroom": seed.CLASS_SUN},
    {"org": seed.NEIGHBORHOOD_ORG, "classroom": seed.NEIGHBORHOOD_CLASS,
     "child": seed.NEIGHBORHOOD_CHILD, "author": seed.NEIGHBORHOOD_PARENT},
    {"day": DAY - timedelta(days=1)}, {"status": "removed"},
])
def test_note_toolbox_excludes_outside_scope_and_uncertain_photos(photos, scope):
    allowed, excluded = photos(), photos(**scope)
    assert [p["photo_id"] for p in toolbox([activity(excluded, allowed)]).call("child_photos", {})] == [allowed]


def test_note_toolbox_returns_only_metadata_even_with_another_face(photos, seeded_db):
    photo_id = photos()
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO class_photo_faces (org_id,photo_id,box,det,decision,child_id)
            VALUES (:org,:photo,'[10,20,30,40]',1,'auto',:child)"""),
            {"org": seed.ORG, "photo": photo_id, "child": seed.demo_id("503")})
    [chunk] = toolbox([activity(photo_id)]).call("child_photos", {})
    assert set(chunk) == {"title", "content", "photo_id", "tag", "source"}
    assert chunk["source"] == {"type": "photo", "photo_id": photo_id}
    serialized = json.dumps(chunk, ensure_ascii=False)
    assert all(value not in serialized for value in ("노을", "storage_path", "http", "box", "embedding", "file_url"))


@pytest.mark.parametrize("args", [{}, {"date": DAY.isoformat()}])
def test_note_toolbox_accepts_only_current_date(photos, args):
    photo_id = photos()
    assert toolbox([activity(photo_id)]).call("child_photos", args)[0]["photo_id"] == photo_id


@pytest.mark.parametrize("name,args", [
    ("child_notes", {}), ("missing", {}), ("child_photos", {"date": "2020-01-01"}),
    ("child_photos", {"date": None}), ("child_photos", {"date": DAY}),
    ("child_photos", {"child_id": str(seed.CHILD_OTHER)}),
    ("child_photos", {"date": DAY.isoformat(), "org_id": str(seed.NEIGHBORHOOD_ORG)}),
    ("child_photos", []), ("child_photos", None),
])
def test_note_toolbox_rejects_invalid_arguments(name, args):
    with pytest.raises(ValueError):
        toolbox([]).call(name, args)


def test_note_toolbox_activity_link_uses_first_item_and_cover(photos):
    linked, cover, unlinked = photos(), photos(), photos()
    chunks = toolbox([activity(linked, cover=cover), activity(linked, title="[TEST] 두 번째")]).call("child_photos", {})
    assert [c["photo_id"] for c in chunks] == [linked, cover]
    assert chunks[0]["title"] == "[TEST] 블록 놀이" and unlinked not in str(chunks)


def test_note_toolbox_does_not_read_activity_from_another_input(photos, seeded_db):
    photo_id = photos()
    with seeded_db.begin() as connection:
        connection.execute(seed_text(connection, """INSERT INTO daily_note_inputs
            (org_id,classroom_id,note_date,activities,author_id,activity_items)
            VALUES (:org,:class,:day,:_pii_activities,:author,CAST(:items AS jsonb))""", writes={'_pii_activities': 'daily_note_inputs.activities', "items": 'daily_note_inputs.activity_items'}, defaults={'_pii_activities': '[TEST] 다른 날짜 입력'}),
            {"org": seed.ORG, "class": seed.CLASS_STAR, "day": DAY - timedelta(days=1),
             "author": seed.TEACHER, "items": json.dumps([activity(photo_id)])})
    assert toolbox([]).call("child_photos", {}) == []


def test_note_toolbox_limits_to_ten_in_created_order(photos):
    ids = [photos() for _ in range(12)]
    assert [p["photo_id"] for p in toolbox([activity(*reversed(ids))]).call("child_photos", {})] == ids[:10]


@pytest.mark.parametrize("status", ["processing", "blurry", "ready", "published"])
def test_note_toolbox_keeps_existing_non_removed_status_rule(photos, status):
    photo_id = photos(status=status)
    assert toolbox([activity(photo_id)]).call("child_photos", {})[0]["photo_id"] == photo_id


@pytest.mark.parametrize("source", [{"type": "photo"}, {"type": "photo", "photo_id": "bad"},
                                   {"type": "document", "document_id": str(seed.MENU), "document_title": "식단"}])
def test_note_toolbox_schema_requires_photo_id_and_preserves_child_source_rules(source):
    with pytest.raises(ValidationError):
        NoteLine(key="child", label="아이 메모", value="[TEST] 놀이", source=source)


@pytest.fixture
def models(monkeypatch):
    seen = {role: [] for role in ("GATHER", "DOCUMENT", "CHECKER")}

    def forbidden(*args, **kwargs):
        pytest.fail("[TEST] 실제 모델 호출 금지")

    monkeypatch.setattr(llm.OpenAIModel, "_call", forbidden)

    class FakeModel:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            value = json.loads(user)
            seen[self.role].append(value)
            if self.role == "GATHER":
                return {"calls": [{"tool": "child_photos", "args": {}}], "done": True}
            if self.role == "CHECKER":
                return {"checks": []}
            found = value.get("found") or []
            return {"child": "[TEST] 블록으로 탑을 쌓았어요.", "requests": [],
                    **({"photo_id": found[0]["photo_id"]} if found else {})}

    monkeypatch.setattr(llm, "OpenAIModel", FakeModel)
    monkeypatch.setattr(note_gather, "OpenAIModel", FakeModel)
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))
    return seen


@pytest.mark.parametrize("confirmed,memo", [(True, True), (False, True), (True, False), (False, False)])
def test_note_toolbox_graph_persists_photo_source_and_api_response(
        db_client, photos, seeded_db, monkeypatch, models, confirmed, memo):
    monkeypatch.setenv("NOTE_GATHER", "1")
    photo_id = photos(confirmed=confirmed)
    teacher = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    response = db_client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": DAY.isoformat(),
        "activity_items": [activity(photo_id)], "supplies": "[TEST] 수건",
        "child_memos": [{"child_id": str(seed.CHILD), "memo": "[TEST] 탑 쌓음"}] if memo else []})
    assert response.status_code == 202, response.text
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher)
    assert status.json()["draft_status"] == "succeeded", status.text
    listed = db_client.get(BASE + "/daily-notes", headers=teacher,
                           params={"date": DAY.isoformat(), "classroom_id": str(seed.CLASS_STAR)})
    assert listed.status_code == 200, listed.text
    target = next(n for n in listed.json()["items"] if n["child_id"] == str(seed.CHILD))
    lines = [line for line in target["content"]["items"] if line["key"] == "child"]
    assert len(lines) == int(memo)  # 메모 없는 아이는 자료 찾기를 건너뛰고 child 줄도 없어요.
    with seeded_db.connect() as connection:
        saved = connection.scalar(seed_text(connection, "SELECT content FROM daily_notes WHERE id=:id", reads=('daily_notes.content',)), {"id": target["id"]})
    stored = [line for line in saved["items"] if line["key"] == "child"]
    assert len(stored) == int(memo)
    if memo:
        assert lines[0]["source"]["type"] == "photo" and lines[0]["source"]["photo_id"] == photo_id
        assert stored[0]["source"] == {"type": "photo", "photo_id": photo_id}
    assert any(c["problem"] == graph.PROBLEM["photo_auto_tag"] for c in target["open_checks"]) is (memo and not confirmed)
    if not memo:
        assert models["GATHER"] == []
        return
    assert models["GATHER"] and any(v.get("found") for v in models["DOCUMENT"])
    assert all(c["photo_id"] == photo_id for v in models["DOCUMENT"] for c in v.get("found", []))
    assert any(v.get("found") for v in models["CHECKER"])


def test_note_toolbox_switch_off_preserves_legacy_graph_output(
        db_client, photos, seeded_db, monkeypatch, models):
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    photo_id = photos()
    def forbidden(*args, **kwargs):
        pytest.fail("[TEST] 꺼진 스위치에서는 도구함을 만들지 않아요")
    monkeypatch.setattr(runner, "NoteToolbox", forbidden)
    payloads = []
    original = graph.draft_daily_notes
    def capture(payload, **kwargs):
        payloads.append(payload)
        assert callable(kwargs["toolbox_for"])
        return original(payload, **kwargs)
    monkeypatch.setattr(graph, "draft_daily_notes", capture)
    teacher = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    response = db_client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": DAY.isoformat(), "activity_items": [activity(photo_id)],
        "supplies": "[TEST] 수건",
        "child_memos": [{"child_id": str(seed.CHILD), "memo": "[TEST] 탑 쌓음"}]})
    assert response.status_code == 202
    assert models["GATHER"] == [] and all("found" not in v for v in models["DOCUMENT"] + models["CHECKER"])
    payload = payloads[0]
    expected = original(payload, writer=llm.OpenAIModel("DOCUMENT"), checker=llm.OpenAIModel("CHECKER"), workers=1)
    with seeded_db.connect() as connection:
        stored = connection.execute(seed_text(connection, "SELECT child_id::text,content FROM daily_notes", reads=('daily_notes.content',))).all()
    assert dict(stored) == {n["child_id"]: n["content"] for n in runner._validated(expected, payload)}
