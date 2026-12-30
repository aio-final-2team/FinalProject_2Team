"""[TEST] 여러 보호자 글에 걸친 상담 인용도 함께 적은 질문·케어를 보존해요."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.modules.consultations import ports as slots
from app.modules.requests import supervisor
from app.modules.requests.requests import mixed_items
from tests.integration.db.test_a_reply import model
from tests.integration.db.test_carry_unsplit import _post, _run, _start
from tests.integration.db.test_reply_carry import _write
from tests.fake_supervisor import preference_response

ASK, QUESTION, WHEN = "상담 부탁드려요", "내일 준비물은 뭐예요?", "화요일 2시요"
DOSE = "[TEST] 오늘 2시에 해열제 5ml 먹여 주세요."
BASE = dict(intent="ask", urgency="normal", risk_level="normal", topic_key="other", out_of_scope_kind=None,
            child_info=None)


def part(kind, quote, **fields):
    return dict(BASE, work_type=kind, quote=quote, **fields)


def dialogue(*messages):
    return supervisor.Dialogue([dict(id=i, body=body) for i, body in enumerate(messages, 1)], divided=0, reread=True)


def exercise(client, engine, monkeypatch, messages, parts):
    model(monkeypatch, _write)
    wished = []
    read_wish = slots.read_wish

    def read(org, scope, day, rid, wanted=None, fallback=None):
        wished.append(wanted)
        return read_wish(org, scope, day, rid, wanted, fallback)

    monkeypatch.setattr(slots, "read_wish", read)
    rid = _start(engine, messages[0], "consultation")
    for message in messages[1:]:
        _post(client, rid, message)
    answer = dict(BASE, items=parts)

    def respond(system, user):
        import json
        data = json.loads(user)
        if "text" in data:
            return preference_response(data, {WHEN: dict(weekdays=[1], after="14:00", before="14:30"),
                "[TEST] 동생 상담은 따로 부탁드려요": {}})
        assert data["body"] == "\n".join(messages)
        return deepcopy(answer)

    _run(engine, rid, SimpleNamespace(json=respond))
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT d.work_type,d.evidence_start,d.evidence_end,COALESCE(c.kind,r.kind) AS kind,
            r.assignee_id,c.id AS card_id
            FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id LEFT JOIN cards c ON c.id=r.card_id
            WHERE d.incident_id=:rid AND d.seq IS NOT NULL AND r.status<>'rejected'
              AND (c.id IS NULL OR c.status<>'rejected')
            ORDER BY d.seq"""), dict(rid=rid)).mappings().all()
    return rid, rows, wished


def test_cross_message_consultation_keeps_question_and_time(db_client, seeded_db, monkeypatch):
    _, rows, wished = exercise(db_client, seeded_db, monkeypatch, [ASK, QUESTION, WHEN], [
        part("consultation", f"{ASK}\n{WHEN}", continues=True, slot_quote=WHEN), part("inquiry", QUESTION)])
    assert [(r["work_type"], r["kind"]) for r in rows] == [
        ("consultation", "consult_slots"), ("inquiry", "reply_draft")]
    assert all(r["assignee_id"] for r in rows)
    assert rows[0]["card_id"] is not None
    assert wished == [WHEN]
    assert "\n".join([ASK, QUESTION, WHEN])[slice(rows[1]["evidence_start"], rows[1]["evidence_end"])] == QUESTION


@pytest.mark.parametrize("messages", [(ASK, QUESTION, ASK, WHEN), (f"{ASK} {ASK}", QUESTION, WHEN),
                                      (ASK, QUESTION, "없는 줄")])
def test_ambiguous_or_missing_line_keeps_existing_fallback(messages):
    body = dialogue(*messages)
    proposal = dict(BASE, items=[part("consultation", f"{ASK}\n{WHEN}", continues=True, slot_quote=WHEN),
                                part("inquiry", QUESTION)])
    before = deepcopy(proposal)
    assert mixed_items("consultation", body, proposal)[1] == []
    assert proposal == before
    assert supervisor.message_items(body, proposal["items"]) is proposal["items"]
    for kind in ("medication", "pickup", "inquiry", "complaint"):
        parts = [part(kind, f"{ASK}\n{WHEN}")]
        assert supervisor.message_items(dialogue(ASK, WHEN), parts) is parts


def test_multiline_quote_within_one_message_keeps_existing_parts():
    from datetime import date
    from app.modules.orchestration.entry import _Run

    quote = f"{ASK}\n{WHEN}"
    body = dialogue(quote, QUESTION)
    proposal = dict(BASE, items=[part("consultation", quote, continues=False, slot_quote=WHEN), part("inquiry", QUESTION)])
    before = deepcopy(proposal)
    assert supervisor.message_items(body, proposal["items"]) is proposal["items"]
    _, pieces = mixed_items("consultation", body, proposal)
    assert [(job, body[slice(*span)]) for job, span, _ in pieces] == [("consultation", quote), ("inquiry", QUESTION)]
    assert pieces[0][2]["continues"] is False and proposal == before

    body = dialogue(ASK, QUESTION, WHEN)
    for continues in (True, False):
        item = part("consultation", quote, continues=continues, slot_quote=WHEN)
        parts = [item, part("inquiry", QUESTION)]
        normalized = supervisor.message_items(body, parts)
        assert normalized == [dict(item, quote=ASK, slot_quote=None), parts[1],
                              dict(item, quote=WHEN, continues=True)]
        assert supervisor.message_items(body, normalized) is normalized
        _, pieces = mixed_items("consultation", body, dict(BASE, items=parts))
        run = SimpleNamespace(body=body, event=SimpleNamespace(scope=SimpleNamespace(today=date(2026, 12, 29))))
        grouped, _, wanted = _Run.group_consultations(run, pieces, dict(BASE, items=normalized))
        assert [job for job, *_ in grouped] == ["consultation", "inquiry"]
        assert list(wanted.values()) == [WHEN]
        assert item["quote"] == quote and item["continues"] is continues

    second = "[TEST] 두 번째 상담은 따로요"
    body = dialogue(ASK, QUESTION, WHEN, second)
    parts = [part("consultation", quote, continues=False, slot_quote=WHEN), part("inquiry", QUESTION),
             part("consultation", second, continues=False, slot_quote=None)]
    normalized = supervisor.message_items(body, parts)
    _, pieces = mixed_items("consultation", body, dict(BASE, items=parts))
    run.body = body
    grouped, _, wanted = _Run.group_consultations(run, pieces, dict(BASE, items=normalized))
    assert [job for job, *_ in grouped] == ["consultation", "inquiry", "consultation"]
    assert list(wanted.values()) == [WHEN, second]

    multiline = f"{ASK}\n[TEST] 이야기 나누고 싶어요"
    body = dialogue(multiline, QUESTION, WHEN)
    normalized = supervisor.message_items(body, [part("consultation", f"{multiline}\n{WHEN}")])
    assert [p["quote"] for p in normalized] == [multiline, WHEN]


def test_care_between_consultation_fragments_stays_care(db_client, seeded_db, monkeypatch):
    rid, rows, wished = exercise(db_client, seeded_db, monkeypatch, [ASK, DOSE, WHEN], [
        part("consultation", f"{ASK}\n{WHEN}", continues=True, slot_quote=WHEN),
        part("medication", DOSE, medication_name="해열제", medication_dose="5ml", medication_time="2시")])
    assert [r["kind"] for r in rows if r["work_type"] == "consultation"] == ["consult_slots"]
    assert wished == [WHEN]
    with seeded_db.begin() as conn:
        bodies = conn.scalars(text("""SELECT m.body FROM requests r JOIN request_messages m ON m.request_id=r.id
            WHERE r.type='medication' AND m.body=:body"""), dict(body=DOSE)).all()
        assert bodies == [DOSE]


def test_two_separate_consultations_stay_separate(db_client, seeded_db, monkeypatch):
    second = "[TEST] 동생 상담은 따로 부탁드려요"
    _, rows, wished = exercise(db_client, seeded_db, monkeypatch, [ASK, QUESTION, WHEN, second], [
        part("consultation", f"{ASK}\n{WHEN}", continues=False, slot_quote=WHEN),
        part("inquiry", QUESTION), part("consultation", second, continues=False, slot_quote=None)])
    assert [r["work_type"] for r in rows].count("consultation") == 2
    assert [r["work_type"] for r in rows].count("inquiry") == 1
    assert sorted(wished) == sorted([WHEN, second])
