"""[TEST] M137(mock) 검토 지적(6번): 교직원용 근거 보존, 법령 parent_visible, partial 유지."""

from uuid import UUID, uuid4

import pytest

from app import backend
from app.mock import cards, card_views, documents, notifications, request_actions, seed, store
from app.mock.records import Chunk, Document, Evidence
from tests.integration.api.helpers import BASE


@pytest.fixture(autouse=True)
def mock_only(monkeypatch):
    for name, module in dict(
        users=store, cards=cards, card_views=card_views, documents=documents,
        notifications=notifications, request_actions=request_actions,
    ).items():
        monkeypatch.setattr(backend, name, module)


def _new_card(client, parent, teacher):
    res = client.post(
        BASE + "/requests",
        headers=parent,
        json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "inquiry", "body": "[TEST] 근거 테스트"},
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    listed = client.get(BASE + "/cards", headers=teacher, params={"size": 100}).json()["items"]
    cid = next(r["id"] for r in listed if r["request_id"] == rid and r["kind"] == "reply_draft")
    return rid, cid, UUID(cid)


def _add_doc_chunk(title, *, doc_type="notice", visibility="all", source="uploaded"):
    state = store.state()
    doc = Document(
        uuid4(), seed.ORG, title, doc_type, visibility, uuid4().hex,
        store.now().date(), store.now(), source=source, ingest_status="succeeded",
    )
    state.documents[doc.id] = doc
    chunk = Chunk(state.next_int(), seed.ORG, doc.id, 0, "1쪽", f"[TEST] {title}")
    state.chunks[chunk.id] = chunk
    return chunk.id


def test_mock_edit_approve_preserves_staff_evidence_and_partial(client, parent, teacher):
    rid, cid, cid_uuid = _new_card(client, parent, teacher)
    state = store.state()
    state.evidence = [e for e in state.evidence if e.card_id != cid_uuid]
    pub_a = _add_doc_chunk("공개 A", visibility="all")
    pub_b = _add_doc_chunk("공개 B", visibility="parents")
    staff_s = _add_doc_chunk("교직원 전용", visibility="staff")
    law_uncited = _add_doc_chunk("유아교육법 제10조", doc_type="law", visibility="all", source="public_api")
    for rank, chunk_id in enumerate((pub_a, pub_b, staff_s, law_uncited), 1):
        state.evidence.append(Evidence(cid_uuid, seed.ORG, chunk_id, rank, f"[TEST] 근거 {rank}"))
    card_obj = state.cards[cid_uuid]
    card_obj.draft = {"text": "[TEST] 나머지는 확인 후 알려 드릴게요.", "partial": True}

    ev = {e["chunk_id"]: e["parent_visible"] for e in client.get(f"{BASE}/cards/{cid}", headers=teacher).json()["evidence"]}
    assert ev == {pub_a: True, pub_b: True, staff_s: False, law_uncited: False}

    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 나머지는 확인 후 알려 드릴게요.", "evidence_chunk_ids": [pub_a]}},
    )
    assert res.status_code == 200, res.text
    kept = [e.chunk_id for e in state.evidence if e.card_id == cid_uuid]
    assert kept == [pub_a, staff_s, law_uncited]
    assert card_obj.draft.get("partial") is True
