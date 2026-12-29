"""[TEST] 문서 주인의 실제 조회·저장과 외부 도구 오류, 문서판별 배정 경계를 확인한다."""

import json
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from urllib.error import URLError
from uuid import uuid4

import pytest
from sqlalchemy import exc, text

from app.core import config, users
from app.core.db import transaction
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import calendar, ingest, ports, public_sources, search, staff_ask
from app.modules.orchestration.interfaces import Scope
from tests.integration.api.test_staff_ask import Model
from tests.integration.db.test_public_sources_t52 import FakeLaw, FakeWeather
from tools.public_apis import common

TODAY = datetime.now(KST).date()
ORG = seed.ORG
ROOM = seed.CLASS_STAR
STAFF = Scope(ORG, ROOM, seed.TEACHER, TODAY, teacher_id=seed.TEACHER)
PARENT = Scope(ORG, ROOM, seed.PARENT, TODAY, guardian_id=seed.PARENT, child_id=seed.CHILD)
EVENT = "별빛나들이"


@pytest.fixture
def pending(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    jobs = []

    def enqueue(conn, org_id, incident):
        assert conn.in_transaction() and org_id == incident.org_id == ORG
        jobs.append(incident)
        return uuid4()

    monkeypatch.setattr("app.modules.orchestration.store.enqueue", enqueue)  # 자료 읽기 배정은 그대로 둔다
    return jobs


def upload(body, rooms=(ROOM,), *, kind="notice", visibility="all", old=None, comparing=False):
    """다른 자료와 맞춰 보기까지 끝난 자료. comparing이면 맞춰 보는 중이라 답에 아직 안 쓴다."""
    doc, created = ingest.upload(users.get_user(seed.DIRECTOR), "[TEST] 안내.txt", body.encode(), kind, visibility,
                                 rooms, TODAY, old)
    if not comparing:
        compared(doc["id"])
    return doc, created


def compared(doc):
    with transaction() as conn:
        conn.execute(text("UPDATE agent_dispatch SET status='done' WHERE source_kind='doc_compare' AND source_id=:doc"),
                     dict(doc=str(doc)))


def test_active_sources_and_parent_visibility(seeded_db, pending):
    old, _ = upload(f"{EVENT} 이전")
    current, _ = upload(f"{EVENT} 현재", old=old["id"])
    upload(f"{EVENT} 교직원", visibility="staff")
    expired, _ = upload(f"{EVENT} 만료")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET effective_from=NULL, effective_to=:end WHERE id=:id"),
                     dict(end=TODAY - timedelta(days=1), id=expired["id"]))
        rows = ports.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)
        assert [r["content"] for r in rows] == [f"{EVENT} 현재"]
        assert [r["document_id"] for r in ports.event_lines(conn, ORG, PARENT, "inquiry", EVENT)] == [current["id"]]
        assert len(ports.event_lines(conn, ORG, STAFF, "event_check", EVENT)) == 2


def test_class_and_complaint_scope(seeded_db, pending):
    upload(f"{EVENT} 다른 반", [seed.CLASS_SUN])
    upload(f"{EVENT} 일정", kind="schedule")
    upload(f"{EVENT} 통신문", [])
    with seeded_db.begin() as conn:
        assert len(ports.documents(conn, ORG, STAFF, "daily_note", "notice", EVENT)) == 1
        rows = ports.event_lines(conn, ORG, PARENT, "complaint", EVENT)
        assert {r["content"] for r in rows} == {f"{EVENT} 통신문", f"{EVENT} 일정"}
        for kind in ("child_records", "daily_notes", "care", "consult_timetable"):
            with pytest.raises(ValueError):
                ports.documents(conn, ORG, PARENT, "complaint", kind, EVENT)
        with pytest.raises(PermissionError):
            ports.event_lines(conn, uuid4(), STAFF, "daily_note", EVENT)


def test_validate_entire_replacement_before_card_write(seeded_db, monkeypatch, pending):
    writes = []
    commands = SimpleNamespace(replace_evidence=lambda *args, scope=None: writes.append((*args, scope)))
    monkeypatch.setitem(sys.modules, "app.modules.cards.commands", commands)
    doc, _ = upload(f"{EVENT} 수건")
    upload(f"{EVENT} 일정", kind="schedule")
    card = uuid4()
    monkeypatch.setattr("tools.public_apis.law.LawClient", FakeLaw)
    monkeypatch.setattr(FakeLaw, "fail", False)
    law = ports.law_article(PARENT, "infection")
    with seeded_db.begin() as conn:
        notice, schedule = sorted(ports.event_lines(conn, ORG, PARENT, "inquiry", EVENT), key=lambda r: r["source"])
        good = dict(chunk_id=notice["id"], quote="수건", score=1.0)
        args = conn, ORG, PARENT, "complaint", card
        for bad in (dict(good, quote="없는 구절"), dict(good, chunk_id=schedule["id"], quote="수건"),
                    dict(good, chunk_id=None, source="daily_record")):
            with pytest.raises(ValueError):
                ports.replace_evidence(*args, [good, bad])
        assert not writes
        schedule_ref = dict(good, chunk_id=schedule["id"], quote=EVENT)
        assert ports.verified_evidence(conn, ORG, PARENT, "complaint", [schedule_ref]) == [schedule_ref]
        ports.replace_evidence(*args, [good, good])
        assert writes == [(conn, ORG, card, [good], PARENT)]
        req = dict(id=uuid4(), org_id=ORG, classroom_id=ROOM, requester_id=seed.PARENT, child_id=seed.CHILD,
                   type="complaint")
        target = dict(id=card, org_id=ORG, request_id=req["id"])
        public_sources.attach_law_evidence(conn, target, req, law, {"evidence": [good]}, scope=PARENT)
        first, second = writes[-1][3]
        assert first == good and second["quote"] == law["content"][:public_sources.QUOTE_LENGTH]
        with pytest.raises(PermissionError):
            public_sources.attach_law_evidence(conn, target, req, law, scope=STAFF)
        conn.execute(text("UPDATE documents SET status='superseded' WHERE id=:id"), dict(id=doc["id"]))
        with pytest.raises(ValueError):
            ports.replace_evidence(*args, [good])
        assert len(writes) == 2


def test_search_failure_is_not_an_empty_result(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        args = conn, ORG, STAFF, "daily_note", "notice", EVENT
        assert ports.documents(*args) == []
        monkeypatch.setattr(search.embedding, "enabled", lambda: True)
        monkeypatch.setattr(search.embedding, "embed", lambda _: [])
        with pytest.raises(RuntimeError):
            ports.documents(*args)


@pytest.mark.parametrize("error,expected", [
    (exc.TimeoutError(), TimeoutError),
    (exc.OperationalError(None, None, Exception(), connection_invalidated=True), ConnectionError),
    (exc.OperationalError(None, None, Exception()), exc.OperationalError),
])
def test_document_transport_error_only_once(error, expected):
    calls = []

    def execute(*args):
        calls.append(args)
        raise error

    with pytest.raises(expected):
        ports.event_lines(SimpleNamespace(execute=execute), ORG, STAFF, "event_check", EVENT)
    assert len(calls) == 1


@pytest.mark.parametrize("error,expected", [
    (URLError("dns"), ConnectionError), (TimeoutError(), TimeoutError),
    (URLError(TimeoutError()), TimeoutError), (None, common.PublicApiError),
])
def test_transport_error_only_once(monkeypatch, error, expected):
    calls = []

    def fail(url, timeout):
        calls.append(timeout)
        if error:
            raise error
        return 503, b""

    monkeypatch.setenv("LAW_GO_KR_OC", "TEST_SECRET")
    monkeypatch.setenv("DATA_GO_KR_API_KEY", "TEST_SECRET")
    monkeypatch.setattr(common, "urlopen_bytes", fail)
    for call, arg in ((ports.forecast, TODAY), (ports.law_article, "infection")):
        with pytest.raises(expected) as raised:
            call(PARENT, arg)
        assert "TEST_SECRET" not in str(raised.value)
    assert calls == [common.TIMEOUT_SECONDS] * 2
    with pytest.raises(expected):
        public_sources.stored_forecast(ORG, TODAY)
    with pytest.raises(expected):
        public_sources.stored_law(ORG, "infection")
    assert len(calls) == 4


def test_public_miss_and_save(seeded_db, monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_API_KEY", "TEST_SECRET")
    monkeypatch.setattr(common, "urlopen_bytes", lambda *_: (200, b'{"response":{"header":{"resultCode":"03"}}}'))
    assert ports.forecast(STAFF, TODAY) is None
    with pytest.raises(ValueError):
        ports.forecast(STAFF, TODAY - timedelta(days=1))
    monkeypatch.setattr(public_sources, "WeatherClient", FakeWeather)
    monkeypatch.setattr("tools.public_apis.law.LawClient", FakeLaw)
    monkeypatch.setattr(FakeLaw, "fail", False)
    monkeypatch.setattr(FakeWeather, "fail", False)
    sources = [ports.forecast(STAFF, TODAY), ports.law_article(PARENT, "infection")]
    with seeded_db.begin() as conn:
        for source in sources:
            first = ports.save_public_source(conn, ORG, source)
            assert first == ports.save_public_source(conn, ORG, source)
            assert conn.scalar(text("SELECT content FROM document_chunks WHERE id=:id"), dict(id=first)) == source["content"]


@pytest.mark.parametrize("design,count", [("a", 0), ("legacy", 0)])
def test_only_one_activation_per_version(seeded_db, pending, monkeypatch, design, count):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    body = f"- {EVENT}: 12월 23일"
    row, created = upload(body)
    assert created and row["ingest_status"] == "succeeded"
    assert not upload(body)[1]
    clash = upload(f"- {EVENT}: 12월 24일")[0]
    assert clash["status"] == "active"
    # 판마다 한 번이다. 날짜가 어긋난 자료도 바로 쓰고 같은 점검을 받는다
    assert len(pending) == count
    with seeded_db.connect() as conn:
        registered = conn.execute(text("""SELECT source_id,source_kind,count(*) FROM agent_dispatch
            WHERE source_id=ANY(:ids) GROUP BY source_id,source_kind"""), dict(ids=[str(row["id"]), str(clash["id"])])).all()
        assert registered and all(kind != "event_check" and copies == 1 for _, kind, copies in registered)


def test_org_wide_activation_and_read_only_tools(seeded_db, pending, monkeypatch):
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    user = users.get_user(seed.TEACHER)
    doc, _ = upload(f"- {EVENT}: 12월 22일 준비물 수건", [])
    assert not pending  # 원 전체 자료도 반마다 옛 행사 점검을 만들지 않는다.
    with seeded_db.begin() as conn:
        registered = conn.execute(text("""SELECT source_kind,input_version,classroom_id FROM agent_dispatch
            WHERE org_id=:org AND source_id=:doc ORDER BY source_kind"""), dict(org=ORG, doc=str(doc["id"]))).all()
        assert registered == [("doc_compare", 1, None), ("event_read", 1, None), ("menu_read", 1, None)]
        before = conn.scalar(text("SELECT count(*) FROM events"))
        last_id = conn.scalar(text("SELECT coalesce(max(id),0) FROM events"))
        tables = ("requests", "request_messages", "cards", "card_evidence", "approvals",
                  "agent_dispatch", "agent_reviews")
        business = {table: conn.scalars(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY 1")).all()
                    for table in tables}
        calendar.listing(user, TODAY, TODAY + timedelta(days=10))
        result = staff_ask.ask(user, EVENT, Model("DOCUMENT"), Model("CHECKER"))
        assert result["evidence"]
        assert conn.scalar(text("SELECT count(*) FROM events")) == before + 1
        added = conn.execute(text("SELECT action,detail FROM events WHERE id>:id ORDER BY id"),
                             dict(id=last_id)).mappings().all()
        assert [row["action"] for row in added] == ["tool_called"]
        detail = added[0]["detail"]
        assert {key: detail[key] for key in ("tool", "chars", "sha")} == {
            "tool": "staff_ask", "chars": len(EVENT), "sha": sha256(EVENT.encode()).hexdigest()}
        assert set(detail) == {"tool", "chars", "sha", "evidence_count", "trace_id"}
        assert detail["evidence_count"] == len(result["evidence"])
        assert detail["trace_id"] == active_trace_id.get()
        assert EVENT not in json.dumps(detail, ensure_ascii=False)
        assert business == {table: conn.scalars(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY 1")).all()
                            for table in tables}
        assert not pending


def test_enqueue_failure_rolls_back_activation(seeded_db, pending, monkeypatch):
    def fail(*args):
        raise ConnectionError("[TEST] 배정 실패")

    old, _ = upload(f"{EVENT} 이전")
    monkeypatch.setattr(sys.modules["app.modules.orchestration.store"], "enqueue_document", fail)
    row, _ = upload(EVENT, old=old["id"])
    assert row["ingest_status"] == "failed" and row["chunk_count"] == 0
    with seeded_db.begin() as conn:
        rows = ports.event_lines(conn, ORG, STAFF, "event_check", EVENT)
        assert [r["document_id"] for r in rows] == [old["id"]]
