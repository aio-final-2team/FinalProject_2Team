"""[TEST] M137(mock): 수정 답장 발송 시 보호자에게 붙일 근거를 골라 뺄 수 있고, 생략하면 기존 근거를 유지한다."""

from uuid import UUID, uuid4

import pytest

from app import backend
from app.mock import cards, card_views, notifications, request_actions, seed, store
from app.mock.records import Evidence
from tests.integration.api.helpers import BASE, err


@pytest.fixture(autouse=True)
def mock_only(monkeypatch):
    for name, module in dict(
        users=store, cards=cards, card_views=card_views, notifications=notifications, request_actions=request_actions
    ).items():
        monkeypatch.setattr(backend, name, module)


def _setup_card_with_two_docs(client, parent, teacher):
    res = client.post(
        BASE + "/requests",
        headers=parent,
        json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "inquiry", "body": "[TEST] 장갑 문의"},
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    listed = client.get(BASE + "/cards", headers=teacher, params={"size": 100}).json()["items"]
    cid = next(r["id"] for r in listed if r["request_id"] == rid and r["kind"] == "reply_draft")
    cid_uuid = UUID(cid)

    state = store.state()
    state.evidence = [e for e in state.evidence if e.card_id != cid_uuid]
    # 공개 문서 청크 2개 연결
    public_chunks = [c for c in state.chunks.values() if state.documents[c.document_id].visibility in ("parents", "all") and state.documents[c.document_id].status == "active"]
    assert len(public_chunks) >= 2
    chunk_a, chunk_b = public_chunks[0], public_chunks[1]
    state.evidence.append(Evidence(cid_uuid, seed.ORG, chunk_a.id, 1, "[TEST] 근거 A"))
    state.evidence.append(Evidence(cid_uuid, seed.ORG, chunk_b.id, 2, "[TEST] 근거 B"))
    return rid, cid, chunk_a.id, chunk_b.id


def test_card_detail_exposes_chunk_id_and_parent_visible(client, parent, teacher):
    _, cid, chunk_a, chunk_b = _setup_card_with_two_docs(client, parent, teacher)
    detail = client.get(f"{BASE}/cards/{cid}", headers=teacher)
    assert detail.status_code == 200, detail.text
    ev = detail.json()["evidence"]
    assert [e["chunk_id"] for e in ev] == [chunk_a, chunk_b]
    assert all(e["parent_visible"] is True for e in ev)


def test_edit_approve_drop_all_evidence_leaves_no_parent_sources(client, parent, teacher):
    rid, cid, _, _ = _setup_card_with_two_docs(client, parent, teacher)
    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 보라색 장갑을 찾았어요", "evidence_chunk_ids": []}},
    )
    assert res.status_code == 200, res.text
    parent_detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert parent_detail["sources"] == []
    assert parent_detail["messages"][-1]["body"] == "[TEST] 보라색 장갑을 찾았어요"


def test_edit_approve_keep_subset_evidence_and_preserve_parent_source_keys(client, parent, teacher):
    rid, cid, chunk_a, _ = _setup_card_with_two_docs(client, parent, teacher)
    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 첫째 규정만 참고", "evidence_chunk_ids": [chunk_a]}},
    )
    assert res.status_code == 200, res.text
    parent_detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert len(parent_detail["sources"]) == 1
    assert set(parent_detail["sources"][0]) == {"document_title", "location", "effective_from"}


def test_edit_approve_without_key_keeps_all_evidence(client, parent, teacher):
    rid, cid, _, _ = _setup_card_with_two_docs(client, parent, teacher)
    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 말투만 다듬음"}},
    )
    assert res.status_code == 200, res.text
    parent_detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert len(parent_detail["sources"]) == 2


@pytest.mark.parametrize("bad_ids", [[999999], "not-a-list", ["1"], [True]])
def test_edit_approve_rejects_invalid_evidence_chunk_ids(client, parent, teacher, bad_ids):
    _, cid, _, _ = _setup_card_with_two_docs(client, parent, teacher)
    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 답장", "evidence_chunk_ids": bad_ids}},
    )
    err(res, 422, "VALIDATION_FAILED")


def test_edit_approve_same_text_drop_evidence_only(client, parent, teacher):
    rid, cid, chunk_a, _ = _setup_card_with_two_docs(client, parent, teacher)
    orig = client.get(f"{BASE}/cards/{cid}", headers=teacher).json()["card"]["draft"]["text"]
    res = client.post(
        f"{BASE}/cards/{cid}/decisions",
        headers=teacher,
        json={"version": 1, "decision": "edit_approve", "edited_content": {"text": orig, "evidence_chunk_ids": [chunk_a]}},
    )
    assert res.status_code == 200, res.text
    parent_detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert len(parent_detail["sources"]) == 1
