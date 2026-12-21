"""[TEST] A의 예보·법령은 검증된 조회를 거쳐 실제 문서 조각으로만 회신에 인용한다."""

from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json


from app.modules.documents import public_sources, reply_service
from tests.integration.db.test_a_reply import model, run, run_all, start
from tests.integration.db.test_a_sources import EVENT, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import BODY, intake, lookup, stored
from tests.integration.db.test_public_sources_t52 import LAW_TEXT, FakeLaw, FakeWeather

WEATHER = "강수확률 최대 60%, 비 15시"
POLICY = "복귀 서류는 확인서"
TOMORROW = TODAY + timedelta(days=1)


@pytest.fixture
def upstream(monkeypatch):
    for cls in (FakeLaw, FakeWeather):
        monkeypatch.setattr(cls, "fail", False)
        monkeypatch.setattr(cls, "held", [])
        monkeypatch.setattr(cls, "calls", 0)
    monkeypatch.setattr(public_sources, "WeatherClient", FakeWeather)
    monkeypatch.setattr("tools.public_apis.law.LawClient", FakeLaw)
    draft = Mock(wraps=reply_service.draft_answer)
    monkeypatch.setattr(reply_service, "draft_answer", draft)
    return draft


def citations(conn, card):
    rows = conn.execute(pii_json("""
        SELECT d.doc_type,d.source_url,c.id,c.location,c.content,e.quote FROM card_evidence e
        JOIN document_chunks c ON (c.org_id,c.id)=(e.org_id,e.chunk_id)
        JOIN documents d ON (d.org_id,d.id)=(c.org_id,c.document_id)
        WHERE e.card_id=:card
    """, reads=('documents.source_url', 'document_chunks.location', 'card_evidence.quote', 'document_chunks.content')), dict(card=card["id"])).mappings().all()
    assert rows and all(r["id"] > 0 and r["quote"] in r["content"] for r in rows)
    return {r["doc_type"]: r for r in rows}


def test_forecast_with_pickup_and_notice(seeded_db, monkeypatch, upstream):
    question = f"[TEST] 오늘 귀가 신청 시각과 오늘 비 예보, {EVENT} 준비물도 알려 주세요."
    with seeded_db.begin() as conn:
        target = intake(conn, day=TODAY)
        rid = start(conn, body=question)
    upload(f"{EVENT} 준비물은 물통")
    calls = [lookup("오늘 귀가 신청", date=str(TODAY)), lookup("오늘 비 예보", "forecast", date=str(TODAY)),
             lookup(EVENT, "documents", doc_type="notice", query=EVENT)]
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        rain = next((c for c in seen if WEATHER in c["content"]), None)
        doc = next((c for c in seen if "준비물은 물통" in c["content"]), None)
        if not rain or not doc:
            return dict(text="", evidence=[], no_evidence=True)
        return dict(text="귀가 신청은 오후 두 시예요. 비는 15시, 강수확률은 최대 60%예요. 물통을 챙겨 주세요.", evidence=[
            dict(chunk_id=rain["chunk_id"], quote=WEATHER), dict(chunk_id=doc["chunk_id"], quote="준비물은 물통"),
            dict(chunk_id=None, source="care_request", request_id=str(target), quote=BODY)])

    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": calls}))
    assert FakeWeather.held == [0] and not FakeLaw.calls
    assert not result.holds and not result.reports
    assert any(c.get("forecast_date") == str(TODAY) for c in upstream.call_args.args[-1])
    with seeded_db.connect() as conn:
        card = stored(conn, rid)
        assert card["draft"]["care_evidence"][0]["request_id"] == str(target)
        refs = citations(conn, card)
        assert refs.keys() == {"notice", "public_data"}
        assert refs["public_data"]["location"] == str(TODAY)
        assert refs["public_data"]["source_url"] == "https://apis.data.go.kr/test"
        assert refs["public_data"]["quote"] == WEATHER


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_school_policy_and_law_pass_the_owner_boundary(seeded_db, monkeypatch, upstream, kind):
    question = "[TEST] 감염병 등교 중지 법령과 우리 원 복귀 서류를 알려 주세요."
    with seeded_db.begin() as conn:
        rid = start(conn, kind, question)
    upload(POLICY, kind="policy")
    calls = [lookup("감염병 등교 중지 법령", "law_article", key="infection"),
             lookup("복귀 서류", "documents", doc_type="policy", query="복귀 서류")]
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        evidence = [dict(chunk_id=c["chunk_id"], quote=q)
                    for c in data["chunks"] for q in (POLICY, LAW_TEXT) if q in c["content"]]
        law = "학교보건법 제8조에 학교의 장이 등교 중지를 명할 수 있다고 나와요. " if len(evidence) == 2 else ""
        return dict(text=law + "복귀 서류는 확인서예요.", evidence=evidence, partial=not law,
                    no_evidence=not law, unanswered=["감염병 등교 중지 법령"] if not law else [],
                    facts=[dict(text="복귀 서류는 확인서예요.", evidence=evidence)] if not law else [])

    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": calls}))
    assert FakeLaw.held == [0] and not FakeWeather.calls
    sources = upstream.call_args.args[-1]
    assert any(c.get("doc_type") == "law" and LAW_TEXT in c["content"] for c in sources)
    assert any(POLICY in c.get("content", "") for c in sources)
    assert not result.holds
    with seeded_db.connect() as conn:
        refs = citations(conn, stored(conn, rid))
        assert refs["policy"]["quote"] == POLICY
        # 문의의 law 후보 허용은 답변 서비스 소유다. 실제로 받은 경우에만 인용 가능하다.
        received = any(LAW_TEXT in c["content"] for c in seen)
        print(f"[TEST] {kind} law at owner=True writer={received} card={'law' in refs}")
        assert ("law" in refs) == received
        if kind == "complaint" or received:
            assert refs["law"]["source_url"] == "https://www.law.go.kr/test"
            assert refs["law"]["quote"] == LAW_TEXT


@pytest.mark.parametrize("mode", ["timeout", "missing", "complaint", "wrong_day", "bad_key", "other_family"])
def test_public_limits_and_failures(seeded_db, monkeypatch, upstream, mode):
    question = "[TEST] 내일 비 예보가 궁금해요."
    with seeded_db.begin() as conn:
        rid = start(conn, "complaint" if mode == "complaint" else "inquiry", question)
    weather = Mock(return_value=None, side_effect=TimeoutError if mode == "timeout" else None)
    monkeypatch.setattr(public_sources, "fetch_forecast", weather)
    call = lookup(question, "forecast", date=str(TODAY if mode == "wrong_day" else TOMORROW))
    if mode == "bad_key":
        call = lookup(question, "law_article", key="invalid")
    proposal = dict(care_sources=[call, call])
    if mode == "other_family":
        proposal["out_of_scope_kind"] = "other_family"
    model(monkeypatch, lambda data: dict(text="", evidence=[], no_evidence=True))
    result, = run(seeded_db, rid, Reader(proposal))
    assert not FakeLaw.calls
    assert [c.args[0] for c in weather.call_args_list] == [TOMORROW] * {"timeout": 2, "missing": 1}.get(mode, 0)
    assert [h.code for h in result.holds] == [{"timeout": "H2", "other_family": "H7"}.get(mode, "H3")]
    if mode in ("timeout", "other_family"):
        assert not result.cards and not upstream.called
    else:
        assert not result.cards[0].payload["evidence"]


def test_inquiry_assigned_alongside_consultation(seeded_db, monkeypatch, upstream):
    from tests.integration.db.test_pr2fix_d import add_record

    main = "[TEST] 면담을 신청합니다."
    part = "오늘 만든 것과 내일 비 예보도 알려 주세요."
    with seeded_db.begin() as conn:
        record = add_record(conn, TODAY)
        rid = start(conn, "consultation", f"{main} {part}")
    calls = [lookup("오늘 만든 것", "child_records", date=str(TODAY)),
             lookup("내일 비 예보", "forecast", date=str(TOMORROW))]
    items = [dict(quote=main, work_type="consultation"), dict(quote=part, work_type="inquiry")]

    def write(data):
        rain = next((c for c in data["chunks"] if WEATHER in c["content"]), None)
        if not rain:
            return dict(text="", evidence=[], no_evidence=True)
        return dict(text="블록 놀이를 했어요. 내일은 15시 비 예보가 있어요.", evidence=[
            dict(chunk_id=None, source="daily_record", record_id=str(record), quote="블록 놀이"),
            dict(chunk_id=rain["chunk_id"], quote=WEATHER)])

    model(monkeypatch, write)
    run_all(seeded_db, rid, Reader(dict(items=items, care_sources=calls)))
    with seeded_db.connect() as conn:
        # 한 글의 문의 부분은 상담과 따로 실행되고, 부가 답변은 공개 카드 없이 검토 안으로만 남는다.
        reply, = conn.execute(pii_json("""
            SELECT r.kind,r.card_id,r.payload,
                   (SELECT count(*) FROM agent_holds h WHERE h.dispatch_id=d.id AND h.released_at IS NULL) AS holds
            FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.incident_id=:id AND d.work_type='inquiry'
        """, reads=('agent_reviews.payload',)), dict(id=rid)).all()
        assert FakeWeather.calls == 1 and reply.kind == "reply_draft" and reply.card_id is None and not reply.holds
        assert len(reply.payload["evidence_ids"]) == 2 and "비 예보" in reply.payload["text"]
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id AND kind='reply_draft'"),
                               dict(id=rid))
