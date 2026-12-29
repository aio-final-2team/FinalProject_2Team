"""[TEST] 공개 자료의 번호만 고르고, 기존 알림장 AI 입력은 보존해요."""

import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from agents import supplies as ai
from agents.ask import NO_PERSON
from agents.llm import ModelError
from app.core import parent_ask
from app.modules.daily_notes import parent_supplies as service
from app.modules.daily_notes.supplies import build

TODAY = date(2026, 12, 29)
DAY = date(2027, 1, 7)


def material(teacher="", content="  **1/04~1/08 겨울 생활**  \n- __물통·원 가방__", **extra):
    return build(TODAY, DAY, [], teacher, [dict(document_id="a", document_title="[TEST] 1월 일정", source="schedule",
                 effective_from=date(2027, 1, 1), content=content, **extra)])


def test_selected_lines_keep_original_order_and_only_public_material_is_sent(monkeypatch):
    asked = material(teacher="[TEST] 보호자 글은 보내지 않아요")
    asked["day"] = str(DAY)
    asked["documents"].append(dict(asked["documents"][0], document_id="b", title="[TEST] 안내", content="셋째 줄"))
    captured = []
    def ask(site, system, data, about, **kwargs):
        captured.append(data)
        return {"lines": [3, 2, 1, 2]}
    monkeypatch.setattr(ai, "ask", ask)
    assert ai.lines_for(asked, NO_PERSON) == [
        dict(document_id="a", document_title="[TEST] 1월 일정", lines=["  **1/04~1/08 겨울 생활**  ", "- __물통·원 가방__"]),
        dict(document_id="b", document_title="[TEST] 안내", lines=["셋째 줄"])]
    [data] = captured
    assert set(data) == {"day", "calendar", "documents"} and data["day"] == "2027-01-07(목)"
    assert "보호자 글" not in str(data) and "document_id" not in str(data)
    assert data["calendar"][0].startswith("2027-01-07(목)")


@pytest.mark.parametrize("bad", [{}, [], {"lines": "1"}, {"lines": [0]}, {"lines": [99]}, {"lines": [True]},
                                  {"lines": ["1"]}, {"lines": [], "answer": "새 글"}])
def test_bad_shape_and_missing_numbers_retry_once_then_fail(monkeypatch, bad):
    replies = [bad, {"lines": [2]}]
    monkeypatch.setattr(ai, "ask", lambda *args, **kwargs: replies.pop(0))
    assert ai.lines_for(material(), NO_PERSON)[0]["lines"] == ["- __물통·원 가방__"]
    calls = []
    monkeypatch.setattr(ai, "ask", lambda *args, **kwargs: calls.append(1) or bad)
    with pytest.raises(ModelError):
        ai.lines_for(material(), NO_PERSON)
    assert len(calls) == 2


def test_empty_selection_and_no_material_and_unavailable_model(monkeypatch):
    monkeypatch.setattr(ai, "ask", lambda *args, **kwargs: {"lines": []})
    assert ai.lines_for(material(), NO_PERSON) == []
    def broken(*args, **kwargs):
        raise ModelError("[TEST] unavailable")
    monkeypatch.setattr(ai, "ask", broken)
    assert ai.lines_for(dict(material(), documents=[]), NO_PERSON) == []
    with pytest.raises(ModelError):
        ai.lines_for(material(), NO_PERSON)


@pytest.mark.parametrize("teacher,digest", [
    ("물통\n수건", "03a191f0475cf228321c69c73070022bbe6e9815b425b74b773853d8f1fa4b71"),
    ("", "5c628630d017b70ec9b57e7aa739b769a43333bfb3590af46054baa7234d48c9")])
def test_teacher_and_document_ai_inputs_match_original_bytes(monkeypatch, teacher, digest):
    # 기준 커밋의 read에서 site·system·data 전체를 가짜 ask로 받아 만든 SHA256이에요.
    rows = [dict(document_id="a", document_title="[TEST] 안내", source="notice", effective_from=date(2026, 12, 1),
                 content=" **12/30 안내** \n\n- __물통__ 1개", audience_lines=[dict(fact="이 반 안내")])]
    asked = build(TODAY, date(2026, 12, 30), [], teacher, rows)
    captured = []
    def ask(site, system, data, about, **kwargs):
        captured.append([site, system, data])
        return dict(lines=[dict(no=i, text=line, conflict=False, evidence=[]) for i, line in enumerate(teacher.splitlines(), 1)]) if teacher else dict(items=[])
    monkeypatch.setattr(ai, "ask", ask)
    ai.read(asked, NO_PERSON)
    assert hashlib.sha256(json.dumps(captured, ensure_ascii=False).encode()).hexdigest() == digest


@pytest.mark.parametrize("need", ["2026-12-29", "2027-01-29", "2027-01-07", None, "2026-12-28", "2027-01-30", "bad"])
def test_need_is_only_for_supplies_and_only_today_through_day_31(need):
    got = parent_ask.validate({"look": [dict(what=what, **{"from": str(DAY), "to": str(DAY)}, need=need)
                                       for what in ("supplies", "photos")]}, TODAY)["remaining"]
    expected = need if need and str(TODAY) <= need <= "2027-01-29" else None
    assert got[0].get("need") == expected and "need" not in got[1]
    today = parent_ask.validate({"look": [dict(what="supplies", need=need)]}, TODAY)["look"][0]
    assert today.get("need") == expected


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
            yield client, user, f"/api/v1/children/{child.id}/supplies"
    finally:
        app.dependency_overrides.pop(current_user, None)


def test_route_mock_roles_own_child_dates_and_consent(route, monkeypatch):
    from app.core.errors import ApiError
    client, user, url = route
    for day in (TODAY, TODAY + timedelta(days=31)):
        response = client.get(url, params={"date": str(day)})
        assert response.status_code == 200 and response.json() == dict(date=str(day), items=[])
    for day in ("bad", "2026-12-28", "2027-01-30"):
        assert client.get(url, params={"date": day}).status_code == 422
    assert client.get(url.replace(url.split("/")[-2], str(uuid4())), params={"date": str(DAY)}).status_code == 404
    user.role = "teacher"
    assert client.get(url, params={"date": str(DAY)}).status_code == 403
    user.role = "parent"
    def missing(user):
        raise ApiError(403, "CONSENT_REQUIRED")
    monkeypatch.setattr(service, "require_complete", missing)
    assert client.get(url, params={"date": str(DAY)}).json()["error"]["code"] == "CONSENT_REQUIRED"


def test_route_returns_connection_before_ai_and_reports_503(route, monkeypatch):
    from app.core import db
    from app.modules.documents import ports
    client, user, url = route
    monkeypatch.setattr(service, "settings", replace(service.settings, data_backend="db"))
    held = []
    @contextmanager
    def transaction():
        held.append(True)
        try:
            yield object()
        finally:
            held.pop()
    monkeypatch.setattr(db, "transaction", transaction)
    monkeypatch.setattr(ports, "closed_spans", lambda *args: [])
    monkeypatch.setattr(ports, "other_child_names", lambda *args: ["하늘", "노을"])
    def materials(conn, org, scope, day):
        assert held and org == user.org_id and scope.guardian_id == user.id and scope.today == day == DAY
        return [dict(document_id="a", document_title="[TEST] 일정", source="schedule", effective_from=date(2027, 1, 1), content="- **물통**")]
    monkeypatch.setattr(ports, "note_materials", materials)
    def select(material, about):
        assert not held and about.names == ("하늘", "노을") and material["day"] == str(DAY) and material["teacher"] == ""
        return [dict(document_id="a", document_title="[TEST] 일정", lines=["- **물통**"])]
    monkeypatch.setattr(service, "lines_for", select)
    response = client.get(url, params={"date": str(DAY)})
    assert response.status_code == 200 and response.json()["items"] == [dict(document_title="[TEST] 일정", lines=["- **물통**"])]
    def broken(*args):
        raise ModelError("[TEST] unavailable")
    monkeypatch.setattr(service, "lines_for", broken)
    assert client.get(url, params={"date": str(DAY)}).status_code == 503


def test_three_fixture_documents_keep_full_text_including_a_table(monkeypatch):
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "data/fixtures/kg-demo-01/schedule"
    cases = [
        ("SC-2027-01.md", "2027-01-07", ["- 1/04~1/08은 겨울 생활입니다. 겨울옷 분류와 눈 결정 그림을 합니다. 준비물은 물통·원 가방입니다."]),
        ("SC-C4-2026-12.md", "2026-12-18", ["## 12월 3주 우리 반 재롱잔치·준비물 (12/14~12/18)",
            "- 주제는 함께하는 무대입니다. 노래·율동과 12/18(금) 10:30 재롱잔치를 합니다. 의상은 원 준비, 흰 양말을 챙깁니다."]),
        ("SC-2027-1Q.md", "2027-01-07", []),
    ]
    for filename, day, selected in cases:
        content = (root / filename).read_text().split("---", 2)[-1].lstrip()
        asked = dict(material(content=content), day=day)
        original = [line for line in content.splitlines() if line.strip()]
        numbers = [original.index(line) + 1 for line in selected]
        captured = []
        def replay(site, system, data, about, **kwargs):
            captured.append(data)
            return {"lines": numbers}
        monkeypatch.setattr(ai, "ask", replay)
        found = ai.lines_for(asked, NO_PERSON)
        assert [line for doc in found for line in doc["lines"]] == selected
        assert [line["text"] for line in captured[0]["documents"][0]["lines"]] == original
