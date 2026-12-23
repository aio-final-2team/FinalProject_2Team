"""[TEST] 원이 올린 안내문의 전화번호는 원문 그대로 인용해 답하고, 보호자 글·아이 기록과 주민등록번호는 지금처럼 가린다."""

import json

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.documents import reply_service
from tests.integration.db.test_a_reply import run_all, start
from tests.integration.db.test_a_sources import EVENT, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_fx_fail_care_inquiry import lookup, stored
from tests.integration.db.test_fx_win_staff import URL, inquiry  # noqa: F401 - 교직원 지시 준비물

LINE = "문의는 행정실 031-123-4567 또는 010-2222-3333"
NOTICE = f"{EVENT} {LINE}\n{EVENT} 담당자 900101-1234567"
REPLY = "행정실 031-123-4567이나 010-2222-3333으로 문의해 주세요."
OWN = "010-9999-8888"


def respond(seen):
    def answers(self, system, user):
        data = json.loads(user)
        seen.append(user)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[], answerable=True)
        chunk = next(c for c in data["chunks"] if EVENT in c["content"])
        return dict(text=REPLY, evidence=[dict(chunk_id=chunk["chunk_id"], quote=LINE)], no_evidence=False)
    return answers


def private(seen):
    return OWN not in str(seen) and "900101-1234567" not in str(seen)


@pytest.mark.parametrize("extra", [False, True])
def test_guardian_reply_keeps_the_office_number(seeded_db, monkeypatch, extra):
    upload(NOTICE)
    main, part = "[TEST] 면담을 신청합니다.", f"{EVENT} 문의처를 알려 주세요. 제 번호는 {OWN}이에요."
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation" if extra else "inquiry", f"{main} {part}" if extra else part)
        conn.execute(text("INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body) VALUES (:o,:r,:c,:d,:t,:b)"),
                     dict(o=seed.ORG, r=seed.CLASS_STAR, c=seed.CHILD, d=TODAY, t=seed.TEACHER, b=f"[TEST] 보호자 번호 {OWN}"))
    seen = []
    monkeypatch.setattr(reply_service._Model, "json", respond(seen))
    plan = dict(care_sources=[lookup(EVENT, "documents", doc_type="notice", query=EVENT),
                              lookup("문의처", "child_records", date=str(TODAY))])
    if extra:
        plan["items"] = [dict(quote=main, work_type="consultation", child_info=None),
                         dict(quote=part.replace(OWN, "■" * len(OWN)), work_type="inquiry", child_info=None)]
    run_all(seeded_db, rid, Reader(dict(plan, child_info=None)))
    assert seen and LINE in str(seen) and private(seen)
    with seeded_db.connect() as conn:
        reviewed = conn.scalar(text("""SELECT r.payload->>'text' FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE d.incident_id=:id AND d.work_type='inquiry' AND r.kind='reply_draft'"""), dict(id=rid))
        assert reviewed == REPLY and (extra or stored(conn, rid)["draft"]["text"] == REPLY)


def test_staff_reply_keeps_the_office_number(inquiry, seeded_db, db_client, monkeypatch):  # noqa: F811
    upload(NOTICE)
    seen = []

    class Model:
        def __init__(self, role, **_):
            self.role = role

        json = respond(seen)

    monkeypatch.setattr("agents.ask.OpenAIModel", Model)
    body = f"[TEST] {EVENT} 문의처 {OWN}"
    source = db_client.post(URL, headers=auth(seed.TEACHER), json=inquiry | dict(body=body)).json()["source_id"]
    assert LINE in str(seen) and private(seen)
    items = db_client.get(BASE + "/staff/reviews", headers=auth(seed.TEACHER)).json()["items"]
    assert [r["reason"] for r in items if r["target"]["source_id"] == source] == [REPLY]
