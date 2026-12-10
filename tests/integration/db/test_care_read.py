"""[TEST] 글로만 온 투약·귀가 요청을 AI가 읽어 빈 칸을 채우는 흐름을 임시 DB에서 검사해요."""

from uuid import uuid4

from sqlalchemy import text

from agents.llm import ModelError
from app.mock import seed
from app.modules.requests import care_read

BASE = "/api/v1"


class Reader:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def json(self, system, user):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def login(client, who):
    result = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"})
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def submit(client, req_type, body, **fields):
    result = client.post(BASE + "/requests", headers=login(client, "parent01"), json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": req_type, "body": body, **fields})
    assert result.status_code == 202, result.text
    return result.json()["request"]["id"]


def listed(client, request_id):
    items = client.get(BASE + "/care-requests", headers=login(client, "teacher01")).json()["items"]
    return next(item for item in items if item["id"] == request_id)


def test_text_only_medication_request_stops_warning_about_what_the_parent_wrote(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")
    assert listed(db_client, rid)["missing_fields"] == ["medication_name", "medication_dose", "medication_time"]
    reader = Reader({"medication_name": "콧물 시럽", "medication_dose": "2.5ml", "medication_time": "점심 먹고"})
    assert care_read.read_care(rid, reader) is True
    assert listed(db_client, rid)["missing_fields"] == [] and listed(db_client, rid)["version"] == 1
    with seeded_db.connect() as connection:  # 어느 칸을 AI가 채웠는지 남아요. 이력(events)은 늘지 않아요
        assert connection.scalar(text("SELECT care_detail->'ai_read_fields' FROM requests WHERE id=:id"), {"id": rid}) == [
            "medication_dose", "medication_name", "medication_time"]
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id"), {"id": rid}) == 1
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert (care["medication_name"], care["medication_dose"], care["medication_time"]) == ("콧물 시럽", "2.5ml", "점심 먹고")
    assert care_read.read_care(rid, reader) is False and reader.calls == 1  # 채울 칸이 없으면 모델을 다시 부르지 않아요


def test_missing_stays_missing_and_made_up_values_are_dropped(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 약은 오늘까지만 먹여 주세요.")
    reader = Reader({"medication_name": "해열제", "medication_dose": "5ml", "medication_time": None})
    assert care_read.read_care(rid, reader) is False
    assert listed(db_client, rid)["missing_fields"] == ["medication_name", "medication_dose", "medication_time"]
    assert care_read.sweep_unread_care() == 0 and reader.calls == 1  # 읽었다는 이력이 있어 되풀이하지 않아요


def test_pickup_relation_is_read_but_unregistered_person_still_needs_checking(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 오늘은 할머니가 데리러 가요.")
    assert care_read.read_care(rid, Reader({"pickup_name": None, "pickup_relation": "할머니"})) is True
    item = listed(db_client, rid)
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert care["pickup_relation"] == "할머니" and care["pickup_name"] is None
    assert item["unregistered_pickup"] is True  # 등록 안 된 인계자 확인(선)은 그대로예요


def test_parent_edit_made_while_the_model_was_reading_wins(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")

    class SlowReader(Reader):
        def json(self, system, user):
            edited = db_client.patch(f"{BASE}/requests/{rid}/care", headers=login(db_client, "parent01"),
                                     json={"version": 1, "medication_name": "[TEST] 해열 시럽"})
            assert edited.status_code == 200, edited.text
            return super().json(system, user)

    assert care_read.read_care(rid, SlowReader({"medication_name": "콧물 시럽"})) is False
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert care["medication_name"] == "[TEST] 해열 시럽"


def test_model_failure_leaves_the_request_for_the_next_sweep(db_client, seeded_db, monkeypatch):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")
    assert care_read.read_care(rid, Reader(ModelError("[TEST] 모델 오류"))) is False
    with seeded_db.connect() as connection:
        assert "ai_read_fields" not in connection.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})
    reader = Reader({"medication_name": "콧물 시럽", "medication_dose": "2.5ml", "medication_time": "점심 먹고"})
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(care_read, "OpenAIModel", lambda role: reader)
    assert care_read.sweep_unread_care() == 1 and listed(db_client, rid)["missing_fields"] == []


def test_request_deleted_while_the_model_was_reading_is_skipped(db_client, seeded_db):
    # QA 초기화·탈퇴로 그새 요청이 지워져도 주기 점검이 통째로 멈추지 않아요(12/10 서버 sweep NoResultFound)
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")

    class VanishingReader(Reader):
        def json(self, system, user):
            with seeded_db.begin() as connection:  # QA 초기화처럼 딸린 행부터 지워요
                refs = connection.execute(text("""
                    SELECT c.relname, a.attname FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
                    JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=k.conkey[1]
                    WHERE k.confrelid='requests'::regclass AND k.contype='f'""")).all()
                for table, column in refs:
                    connection.execute(text(f"DELETE FROM {table} WHERE {column}=:id"), {"id": rid})
                connection.execute(text("DELETE FROM requests WHERE id=:id"), {"id": rid})
            return super().json(system, user)

    assert care_read.read_care(rid, VanishingReader({"medication_name": "콧물 시럽"})) is False
