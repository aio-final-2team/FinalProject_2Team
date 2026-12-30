"""[TEST] 방학·쉬는 날·확인 중 날짜의 준비물 조회 동작을 검증해요."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core import parent_ask
from app.modules.daily_notes import parent_supplies as service

TODAY = date(2026, 12, 30)


@pytest.fixture
def route(monkeypatch):
    from app import backend
    from app.core.auth import CurrentUser, current_user
    from app.main import app
    import app.main as main

    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend="mock"))
    user = CurrentUser(id=uuid4(), org_id=uuid4(), role="parent")
    child = SimpleNamespace(id=uuid4(), classroom_id=uuid4())
    monkeypatch.setattr(backend.users, "children_of", lambda user_id: [child])
    monkeypatch.setattr(service, "require_complete", lambda user: None)
    monkeypatch.setattr(parent_ask, "kst_today", lambda: TODAY)
    monkeypatch.setattr(service, "settings", replace(service.settings, data_backend="mock"))
    app.dependency_overrides[current_user] = lambda: user
    try:
        with TestClient(app) as client:
            yield client, user, child, f"/api/v1/children/{child.id}/supplies"
    finally:
        app.dependency_overrides.pop(current_user, None)


def _mock_db(monkeypatch, *, confirmed_spans=(), confirmed_events=(), checking_spans=(), disputed_spans=()):
    from app.core import db
    from app.modules.documents import ports

    monkeypatch.setattr(service, "settings", replace(service.settings, data_backend="db"))
    seen = {"days": [], "lines_for_day": []}

    @contextmanager
    def transaction():
        yield object()

    monkeypatch.setattr(db, "transaction", transaction)
    monkeypatch.setattr(ports, "closed_spans", lambda *args: list(confirmed_spans))
    monkeypatch.setattr(ports, "other_child_names", lambda *args: [])
    monkeypatch.setattr(
        ports,
        "closure_info",
        lambda conn, org_id: dict(
            confirmed_events=list(confirmed_events),
            checking_spans=list(checking_spans),
            disputed_confirmed_spans=list(disputed_spans),
        ),
        raising=False,
    )

    def materials(conn, org, scope, day):
        seen["days"].append(day)
        return [
            dict(
                document_id="doc-1",
                document_title="[TEST] 1월 가정통신문",
                source="notice",
                effective_from=date(2027, 1, 1),
                content="[TEST] 1월 4일 물통·실내화·여벌옷",
            )
        ]

    def select(material, about):
        seen["lines_for_day"].append(material["day"])
        return [dict(document_id="doc-1", document_title="[TEST] 1월 가정통신문", lines=["[TEST] 1월 4일 물통·실내화·여벌옷"])]

    monkeypatch.setattr(ports, "note_materials", materials)
    monkeypatch.setattr(service, "lines_for", select)
    return seen


def test_confirmed_vacation_redirects_to_next_school_day(route, monkeypatch):
    """[TEST] 확정 겨울방학 중 내일 준비물을 물으면 쉬는 날과 다음 등원일(1/4) 준비물을 돌려줘요."""
    client, user, child, url = route
    vacation = (date(2026, 12, 24), date(2027, 1, 3))
    seen = _mock_db(
        monkeypatch,
        confirmed_spans=[vacation],
        confirmed_events=[dict(date=vacation[0], end_date=vacation[1], title="겨울방학")],
    )
    resp = client.get(url, params={"date": "2026-12-31"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["closed"] is True
    assert body["closed_name"] == "겨울방학"
    assert body["next_school_day"] == "2027-01-04"
    assert body["items"] == [dict(document_title="[TEST] 1월 가정통신문", lines=["[TEST] 1월 4일 물통·실내화·여벌옷"])]
    assert seen["days"] == [date(2027, 1, 4)]
    assert seen["lines_for_day"] == ["2027-01-04"]


def test_weekend_redirects_to_next_school_day_without_closed_name(route, monkeypatch):
    """[TEST] 주말 조회 시 closed_name 없이 다음 등원일(1/4) 준비물을 돌려줘요."""
    client, user, child, url = route
    seen = _mock_db(monkeypatch)
    resp = client.get(url, params={"date": "2027-01-02"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["closed"] is True
    assert body.get("closed_name") is None
    assert body["next_school_day"] == "2027-01-04"
    assert seen["days"] == [date(2027, 1, 4)]


def test_pending_or_disputed_closure_is_marked_checking_not_closed(route, monkeypatch):
    """[TEST] 아직 확인되지 않은 휴원일은 쉬는 날로 단정하지 않고 checking=True로 답해요."""
    client, user, child, url = route
    _mock_db(monkeypatch, checking_spans=[(date(2027, 1, 5), date(2027, 1, 5))])
    resp = client.get(url, params={"date": "2027-01-05"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("closed", False) is False
    assert body["checking"] is True
    assert body.get("next_school_day") is None

    # 확정됐지만 엇갈림이 걸린 휴원도 단정하지 않아요.
    _mock_db(
        monkeypatch,
        confirmed_spans=[(date(2027, 1, 6), date(2027, 1, 6))],
        disputed_spans=[(date(2027, 1, 6), date(2027, 1, 6))],
        checking_spans=[(date(2027, 1, 6), date(2027, 1, 6))],
    )
    resp2 = client.get(url, params={"date": "2027-01-06"})
    assert resp2.status_code == 200, resp2.text
    body2 = resp2.json()
    assert body2.get("closed", False) is False
    assert body2["checking"] is True
    assert body2.get("next_school_day") is None


def test_closed_day_whose_next_school_day_is_checking_does_not_guess(route, monkeypatch):
    """[TEST] 요청일은 확정 쉬는 날이지만 다음 등원일 후보가 확인 중이면 단정하지 않고 AI도 부르지 않아요."""
    client, user, child, url = route
    vacation = (date(2026, 12, 24), date(2027, 1, 3))
    seen = _mock_db(
        monkeypatch,
        confirmed_spans=[vacation],
        confirmed_events=[dict(date=vacation[0], end_date=vacation[1], title="겨울방학")],
        checking_spans=[(date(2027, 1, 4), date(2027, 1, 4))],
    )
    resp = client.get(url, params={"date": "2026-12-31"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["closed"] is True
    assert body["closed_name"] == "겨울방학"
    assert body["checking"] is True
    assert body.get("next_school_day") is None
    assert body["items"] == []
    assert seen["days"] == [] and seen["lines_for_day"] == []


def test_mock_backend_reads_seed_calendar_winter_vacation(monkeypatch):
    """[TEST] mock 백엔드도 등록된 달력의 겨울방학과 확인 전 휴원을 읽어 쉬는 날·다음 등원일·확인 중을 돌려줘요."""
    from app import backend
    from app.core.auth import CurrentUser, current_user
    from app.main import app
    import app.main as main
    from app.mock import calendar as mock_cal, documents as mock_docs, seed, store

    store.reset()
    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend="mock"))
    monkeypatch.setattr(service, "settings", replace(service.settings, data_backend="mock"))
    monkeypatch.setattr(parent_ask, "kst_today", lambda: TODAY)
    doc = mock_docs.add_fixture_document(
        seed.ORG, "[TEST] 겨울방학 안내", "notice", "parents", "겨울방학 12/24~1/3", effective_from=date(2026, 12, 1)
    ) if hasattr(mock_docs, "add_fixture_document") else None
    if doc is None:
        from app.mock.records import Document
        doc_id = uuid4()
        store.state().documents[doc_id] = Document(
            id=doc_id, org_id=seed.ORG, title="[TEST] 겨울방학 안내", doc_type="notice", visibility="parents",
            status="active", source="uploaded", effective_from=date(2026, 12, 1), created_at=store.now(),
            content_sha256=str(doc_id),
        )
    else:
        doc_id = doc.id
    mock_cal.record(seed.ORG, doc_id, "겨울방학", date(2026, 12, 24), user=seed.DIRECTOR, end_date=date(2027, 1, 3), closed=True, kind="period")
    mock_cal.record(seed.ORG, doc_id, "임시 휴원", date(2027, 1, 6), user=None, closed=True, kind="period")
    user = CurrentUser(id=seed.PARENT, org_id=seed.ORG, role="parent")
    app.dependency_overrides[current_user] = lambda: user
    try:
        with TestClient(app) as client:
            resp = client.get(f"/api/v1/children/{seed.CHILD}/supplies", params={"date": "2026-12-31"})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["closed"] is True
            assert body["closed_name"] == "겨울방학"
            assert body["next_school_day"] == "2027-01-04"
            assert body["items"] == []

            resp2 = client.get(f"/api/v1/children/{seed.CHILD}/supplies", params={"date": "2027-01-06"})
            assert resp2.status_code == 200, resp2.text
            body2 = resp2.json()
            assert body2.get("closed", False) is False
            assert body2["checking"] is True
    finally:
        app.dependency_overrides.pop(current_user, None)
