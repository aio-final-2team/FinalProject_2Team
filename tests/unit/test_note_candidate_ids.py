"""[TEST] AI가 쓴 번호는 쓰지 않고 허용된 후보마다 서버가 새 번호를 붙인다."""
from uuid import UUID, uuid4

from app.core import note_activities as rules


def test_candidate_ids_are_server_owned_and_new_for_every_list(monkeypatch):
    monkeypatch.setattr(rules.note_audit, "candidates", lambda *args: None)
    photos = [str(uuid4()), str(uuid4())]
    answer = {"activities": [dict(candidate_id="[TEST] AI가 지은 번호", title="바깥 놀이", text="[TEST] 활동",
              photo_ids=[p], cover_photo_id=p, sources=["photo"], confirmed=False) for p in photos]}
    payload = dict(photo_ids=photos, teacher_text="", daily_records=[])
    first = rules.normalize_suggestions(answer, payload).activities
    second = rules.normalize_suggestions(answer, payload).activities
    ids = [str(item.candidate_id) for item in first + second]
    assert len(set(ids)) == 4
    assert all(str(UUID(value)) == value for value in ids)
    assert [str(item.photo_ids[0]) for item in first] == photos
    assert "candidate_id" not in rules.ActivityItem.model_fields
    assert all("candidate_id" not in item for item in rules.activity_evidence([i.model_dump() for i in first]))
