"""[TEST] 예약 없는 대본과 초안은 모의 담임에게만 보인다."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from agents import consultations
from app.core import config, consultation_notes
from app.mock import seed, store
from tests.integration.api.helpers import BASE


def test_mock_private_summary(client, teacher, teacher_other, director, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    url = BASE + "/staff/instructions"
    script = consultations.registered((consultations.FIXTURES / "consult-02.mp3").read_bytes())
    data = dict(classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD), work_type="consult_summary",
                client_request_id=str(uuid4()), body="[TEST] 면담 대본으로 요약해 주세요",
                transcript="\n".join(f"{role}: {line}" for role, line in script["lines"]))
    assert client.post(url, json=data, headers=director).status_code == 403
    response = client.post(url, json=data, headers=teacher)
    assert response.status_code == 200, response.text
    assert client.post(url, json=data, headers=teacher).json() == response.json()
    key = response.json()["source_id"]
    path = f"{url}/{key}/summary"
    assert client.get(path, headers=teacher).json()["content"] == script["summary_stub"]
    assert client.get(path, headers=teacher_other).status_code == 404
    assert client.get(path, headers=director).status_code == 403
    row, = [r for r in store.state().agent_reviews.values() if r["source_id"] == key]
    assert row["kind"] == "consult_summary" and not row["payload"]
    assert str(row["consultation_note_id"]) == key
    store.state().consultation_notes[row["consultation_note_id"]]["created_at"] -= timedelta(days=8)
    consultation_notes.expire_unconfirmed()
    assert client.get(path, headers=teacher).status_code == 404


def test_staff_consultation_schema(client):
    spec = client.get("/openapi.json").json()
    url = BASE + "/staff/instructions/{source_id}"
    enabled = config.settings.agent_design == "a"
    for endpoint in (url + "/preparation", url + "/summary"):
        assert (endpoint in spec["paths"]) == enabled
    schemas = spec["components"]["schemas"]
    assert ("PreparationMemo" in schemas) == ("SummaryDraft" in schemas) == enabled
    if enabled:
        fields = schemas["StaffInstruction"]["properties"]
        assert "transcript" in fields
        assert set(fields["work_type"]["anyOf"][0]["enum"]) == {"inquiry", "consult_prep", "consult_summary"}
        assert set(schemas["SummaryDraft"]["properties"]) == {"status", "content"}
