from datetime import date
from types import SimpleNamespace

from app.core import calendar as core_calendar
from app.modules.documents.public_title import public_title


def test_public_title_uses_type_and_month_day_only():
    assert public_title("notice", date(2026, 12, 28)) == "가정통신문 · 12/28"
    assert public_title("menu", None) == "식단표"


def test_public_title_falls_back_for_unknown_types():
    assert public_title("unlisted", date(2026, 1, 2)) == "자료 · 1/2"


def test_calendar_title_is_public_only_for_parents(monkeypatch):
    day = date(2026, 12, 28)
    event = {
        "id": "event-1", "org_id": "org-1", "title": "겨울 발표회", "date": day,
        "end_date": None, "closed": False, "kind": "event", "status": "confirmed", "occasion": "once-1", "evidence": {}, "document_id": "doc-1", "document_title": "notice_final.pdf",
        "doc_type": "notice", "effective_from": day, "visibility": "parents", "classroom_ids": [],
    }
    monkeypatch.setattr(core_calendar, "_classes", lambda _user: [])

    parent_result = core_calendar.items(SimpleNamespace(role="parent", org_id="org-1"), [event], day, day)
    teacher_result = core_calendar.items(SimpleNamespace(role="teacher", org_id="org-1"), [event], day, day)

    assert parent_result["items"][0]["document_title"] == "가정통신문 · 12/28"
    assert teacher_result["items"][0]["document_title"] == "notice_final.pdf"
