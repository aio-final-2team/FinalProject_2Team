"""[TEST] 모의 화면에서도 이유는 선택 입력이며 응답·기록에 원문이 없다."""

from app.core.log_policy import fingerprint
from app.mock import store
from tests.integration.api.test_a_review_api import decide, prepare


def test_mock_reason_is_not_echoed(client, teacher):
    private = "[TEST] 비공개 검토 사유"
    rid = prepare()
    assert decide(client, teacher, rid, reason_text=" ").status_code == 422
    response = decide(client, teacher, rid, reason_code="other", reason_text=private)
    assert response.status_code == 200 and private not in response.text
    assert decide(client, teacher, rid).json() == response.json()
    entry, = [e.detail for e in store.state().events if e.detail.get("review_id") == str(rid)]
    assert private not in str(entry) and entry["reason_fingerprint"] == fingerprint(private)
