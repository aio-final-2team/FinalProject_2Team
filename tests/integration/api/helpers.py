"""통합 시험에서 쓰는 요청 도우미."""

from copy import deepcopy
from uuid import UUID, uuid4
from app.mock import seed, store

BASE = "/api/v1"
RULE_TEXT = "[TEST] 답을 더 짧게 써요"


def fake_rule_ai(monkeypatch):
    """[TEST] 기억 AI 대신 답해요. '일회성' 글이 있으면 공통 규칙이 없다고 하고, 나머지는 한 문장을 제안해요."""
    import json

    class Model:
        def __init__(self, role, **options):
            assert role == "MEMORY"

        def json(self, system, user):
            data = json.loads(user)
            if "rejections" not in data:
                return {"unsafe": False, "scope_kept": True} if "candidate" in data else {"candidates": [], "tones": []}
            one_off = any("일회성" in t for t in data["rejections"]["texts"])
            return {"rule": None if one_off else {"rule_text": RULE_TEXT, "rule_json": {}}}

    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    monkeypatch.setattr("agents.ask.OpenAIModel", Model)


def create(client, parent, type="complaint", body="버스가 늦었어요"):
    res = client.post(BASE + "/requests", headers=parent, json={"client_request_id": str(uuid4()),
                      "type": type, "body": body, "child_id": str(seed.CHILD)})
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    card = next(c for c in store.cards_of(UUID(rid)) if c.kind != "director_report")
    return rid, str(card.id)


def decision(client, teacher, card_id, decision="approve", version=1, **extra):
    return client.post(f"{BASE}/cards/{card_id}/decisions", headers=teacher,
                       json={"version": version, "decision": decision, **extra})


def err(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert response.headers["X-Request-ID"] == response.json()["error"]["trace_id"]


def parent_note_content(content, backend_mode):
    """교직원용 알림장 본문을 학부모 출처 공개 제목으로 맞춰요."""
    expected = deepcopy(content)
    for item in expected.get("items", []):
        source = item.get("source", {})
        if source.get("type") != "document" or not source.get("document_id"):
            continue
        source["document_title"] = document_public_title(source["document_id"], backend_mode)
    return expected


def document_public_title(document_id, backend_mode):
    from app.modules.documents.public_title import public_title

    document_id = UUID(str(document_id))
    if backend_mode == "mock":
        document = store.state().documents[document_id]
        doc_type, effective_from = document.doc_type, document.effective_from
    else:
        from sqlalchemy import text
        from app.core.db import transaction

        with transaction() as connection:
            document = connection.execute(text("SELECT doc_type,effective_from FROM documents WHERE id=:id"),
                                          {"id": document_id}).mappings().one()
        doc_type, effective_from = document["doc_type"], document["effective_from"]
    return public_title(doc_type, effective_from)


def make_notifications_due(data_backend, request_id):
    """알림 내용 시험의 조회 시점을 준비한다. 근무 시간 지연은 별도 시험에서 검증한다."""
    if data_backend == "mock":
        for notification in store.state().notifications.values():
            if notification.request_id == UUID(request_id):
                notification.deliver_after = min(notification.deliver_after, store.now())
    else:
        from sqlalchemy import text
        from app.core.db import transaction

        with transaction() as connection:
            connection.execute(text("""
                UPDATE notifications SET deliver_after=least(deliver_after,now()) WHERE request_id=:id
            """), {"id": request_id})



def message_content(rows):
    """같은 대화를 서로 다른 사람이 볼 때 달라지는 작성자 표시만 빼고 원문·역할·시각을 비교해요."""
    return [{key: value for key, value in row.items() if key != "sender_label"} for row in rows]
