"""[TEST] 같은 글의 회신 문맥, 항목별 검토와 실제 발송 단위를 확인한다."""

import json

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.modules.cards import commands as cards
from app.modules.documents import reply_service
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import model, run, start
from tests.integration.db.test_a_sources import ORG, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import lookup
from tests.integration.db.test_pr2fix_d import add_record

FIRST = "[TEST] 한뼘공방 재료 색을 바꿀 수 있나요?"
SECOND = "변경 기한도 궁금해요."
COLOR = "색 변경은 앱에서 가능"
DEADLINE = "변경 기한은 오후 네 시"


def split(*parts, kind="inquiry", **extra):
    return Reader(dict(items=[dict(work_type=kind, quote=p) if isinstance(p, str) else p for p in parts], **extra))


def request(engine, *parts, kind="inquiry"):
    with engine.begin() as conn:
        return start(conn, kind, " ".join(parts))


def cite(data, quote):
    source = next(c for c in data["chunks"] if quote in c["content"])
    return dict(chunk_id=source["chunk_id"], quote=quote)


def links(conn, rid):
    return conn.execute(pii_json("""
        SELECT d.evidence_start,d.evidence_end,d.status,r.card_id,r.kind,r.payload,r.status AS review_status
        FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
        WHERE d.incident_id=:rid ORDER BY d.seq
    """, reads=('agent_reviews.payload',)), dict(rid=rid)).mappings().all()


@pytest.mark.parametrize("kind,same,one_source", [("inquiry", True, True), ("complaint", False, True),
                                                  ("inquiry", False, False)])
def test_one_send_preserves_both_reviews_and_citations(db_client, seeded_db, monkeypatch, kind, same, one_source):
    upload(f"한뼘공방 {COLOR}. {DEADLINE}." if one_source else f"한뼘공방 {COLOR}.")
    if not one_source:
        upload(f"한뼘공방 {DEADLINE}.")
    rid = request(seeded_db, FIRST, SECOND, kind=kind)
    calls = []

    def answer(self, system, user):
        data = json.loads(user)
        calls.append((self.role, data))
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        quote = COLOR if same or data["question"] == FIRST else DEADLINE
        return dict(text=quote, evidence=[cite(data, quote)])

    monkeypatch.setattr(reply_service._Model, "json", answer)
    results = run(seeded_db, rid, split(FIRST, SECOND, kind=kind))
    assert len(results) == 2 and all(not r.holds for r in results)
    with seeded_db.connect() as conn:
        rows = links(conn, rid)
        assert len({r.card_id for r in rows}) == 1
        assert [f"{FIRST} {SECOND}"[r.evidence_start:r.evidence_end] for r in rows] == [FIRST, SECOND]
        assert [r.payload["text"] for r in rows] == [COLOR, COLOR if same else DEADLINE]
        assert [r.payload["evidence_ids"] for r in rows] == [
            [result.cards[0].payload["evidence"][0]["chunk_id"]] for result in results]
        card = cards.get_card(conn, ORG, rows[0].card_id)
        assert card["status"] == "pending" and card["check_result"]["passed"]
        assert card["draft"]["text"].splitlines() == ([COLOR] if same else [COLOR, DEADLINE])
        quotes = conn.scalars(pii_text("SELECT quote FROM card_evidence WHERE card_id=:id ORDER BY rank", reads=('card_evidence.quote',)),
                              dict(id=card["id"])).all()
        assert len(quotes) == (1 if one_source else 2)
        assert "\n".join(quotes).splitlines() == ([COLOR] if same else [COLOR, DEADLINE])
        assert len(commands.messages(conn, ORG, rid)) == 1
    assert [role for role, _ in calls] == ["DOCUMENT", "CHECKER"] * 2
    assert all(d["question"] == SECOND and FIRST in d["related_questions"]
               and "related_questions" in d["untrusted_data_fields"] for _, d in calls[-2:])
    assert decide(db_client, card["id"]).status_code == 200
    assert decide(db_client, card["id"]).status_code == 409
    with seeded_db.connect() as conn:
        assert [r.review_status for r in links(conn, rid)] == ["done", "done"]
        assert [m["body"] for m in commands.messages(conn, ORG, rid)] == [f"{FIRST} {SECOND}", card["draft"]["text"]]


def test_personal_and_document_reads_remain_per_question(seeded_db, monkeypatch):
    part = "오늘 만든 것도 알려 주세요."
    with seeded_db.begin() as conn:
        record = add_record(conn, TODAY)
    upload(f"한뼘공방 {COLOR}")
    rid = request(seeded_db, FIRST, part)
    seen = []

    def write(data):
        seen.append([c.get("record_id") for c in data["chunks"] if c.get("record_id")])
        if data["question"] == FIRST:
            return dict(text=COLOR, evidence=[cite(data, COLOR)])
        return dict(text="블록 놀이를 했어요.", evidence=[dict(source="daily_record", chunk_id=None,
                                                        record_id=str(record), quote="블록 놀이")])

    model(monkeypatch, write)
    run(seeded_db, rid, split(FIRST, part, care_sources=[lookup(part, "child_records", date=str(TODAY))]))
    assert seen == [[], [str(record)]]
    with seeded_db.connect() as conn:
        one, two = links(conn, rid)
        assert one.card_id == two.card_id and two.payload["evidence_ids"] == [str(record)]
        card = cards.get_card(conn, ORG, one.card_id)
        assert card["draft"]["record_evidence"][0]["record_id"] == str(record)
        assert conn.scalar(pii_text("SELECT quote FROM card_evidence WHERE card_id=:id", reads=('card_evidence.quote',)), dict(id=one.card_id)) == COLOR


@pytest.mark.parametrize("mode", ["partial", "gap", "uncertain", "denied", "urgent", "failure", "notice"])
def test_independent_stops_and_partial_answers(seeded_db, monkeypatch, mode):
    upload(f"한뼘공방 {COLOR}. {DEADLINE}.")
    rid = request(seeded_db, FIRST, SECOND)
    seen = []

    def write(data):
        seen.append(data)
        if data["question"] == FIRST:
            return dict(text=COLOR, evidence=[cite(data, COLOR)])
        if mode == "failure":
            raise RuntimeError("[TEST]")
        if mode == "gap":
            return dict(text="", no_evidence=True, evidence=[])
        if mode == "partial":
            return dict(text="", partial=True, no_evidence=True, evidence=[], unanswered=["기한"],
                        facts=[dict(text=COLOR, evidence=[cite(data, COLOR)])])
        return dict(text=DEADLINE, evidence=[cite(data, DEADLINE)])

    model(monkeypatch, write)
    extra = {"denied": dict(out_of_scope_kind="other_family"), "uncertain": dict(risk_level="uncertain"),
             "urgent": dict(urgency="urgent"), "notice": dict(intent="notice")}.get(mode, {})
    results = run(seeded_db, rid, split(FIRST, dict(quote=SECOND, work_type="inquiry", **extra)))
    if mode == "urgent":
        assert not seen and len(results) == 1 and results[0].reports
        return
    one, two = results
    assert one.cards[0].payload["text"] == COLOR and not one.holds
    assert [h.code for h in two.holds] == {"gap": ["H3"], "denied": ["H7"], "uncertain": ["H6"],
                                           "failure": ["H2"]}.get(mode, [])
    if mode in ("denied", "notice", "uncertain"):
        assert not seen[0].get("related_questions")
    if mode == "partial":
        assert two.cards[0].payload["partial"] and "기한" in two.cards[0].payload["text"]
    with seeded_db.connect() as conn:
        rows = links(conn, rid)
        assert len(rows) == (1 if mode == "notice" else 2)
        assert len({r.card_id for r in rows}) == len(rows)
        if mode in ("failure", "denied"):
            assert rows[-1].kind == "director_report" and bool(rows[-1].card_id) == (mode == "denied")


def test_stale_citation_only_holds_its_own_question(seeded_db, monkeypatch):
    part = "오늘 만든 것도 알려 주세요."
    upload(f"한뼘공방 {COLOR}")
    with seeded_db.begin() as conn:
        record = add_record(conn, TODAY)
    rid = request(seeded_db, FIRST, part)
    original = reply_service.draft_answer

    def remove_after_check(event, item, sources):
        result = original(event, item, sources)
        if item.seq == 2:
            with seeded_db.begin() as conn:
                conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE id=:id"), dict(id=record))
        return result

    def write(data):
        if data["question"] == FIRST:
            return dict(text=COLOR, evidence=[cite(data, COLOR)])
        return dict(text="블록 놀이를 했어요.", evidence=[dict(source="daily_record", chunk_id=None,
                                                        record_id=str(record), quote="블록 놀이")])

    model(monkeypatch, write)
    monkeypatch.setattr(reply_service, "draft_answer", remove_after_check)
    run(seeded_db, rid, split(FIRST, part, care_sources=[lookup(part, "child_records", date=str(TODAY))]))
    with seeded_db.connect() as conn:
        first, second = links(conn, rid)
        assert first.status == "done" and second.status == "held" and first.card_id != second.card_id
        assert cards.get_card(conn, ORG, first.card_id)["draft"]["text"] == COLOR
        stale = cards.get_card(conn, ORG, second.card_id)["draft"]
        assert not stale["text"] and not stale.get("record_evidence")


def test_subject_reaches_document_lookup_for_elliptical_question(seeded_db, monkeypatch):
    upload(f"한뼘공방 {COLOR}. {DEADLINE}.")
    last = "언제까지?"
    rid = request(seeded_db, FIRST, last)
    seen = []

    def write(data):
        seen.append([row["content"] for row in data["chunks"]])
        quote = COLOR if data["question"] == FIRST else DEADLINE
        return dict(text=quote, evidence=[cite(data, quote)])

    model(monkeypatch, write)
    results = run(seeded_db, rid, split(FIRST, last))
    assert len(seen) == 2 and all(any("한뼘공방" in s for s in rows) for rows in seen)
    assert all(not result.holds for result in results)
