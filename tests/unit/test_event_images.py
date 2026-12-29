"""[TEST] 그림 일정 확인은 실제 AI 없이 전송과 미정 처리를 검사해요."""
from datetime import date
import json
from unittest.mock import AsyncMock
import httpx
import pytest
from agents import ask, event_book, event_confirm
from agents.photos import jev
from app.modules.documents import event_extract
def test_text_identity_and_image_transport(monkeypatch):
    sent = []
    class Outside:
        def json(self, system, user):
            sent.append((system, user))
            return {}
    door = ask.Door("원 자료 옮기기", ask.MASKED, model=Outside())
    raw = '{"body":"안녕",  "id":1}'
    door.json("지시", raw)
    door.json("지시", raw, images=())
    assert sent == [("지시", raw)] * 2
    door.json("지시", '{"body":"010-1234-5678"}', images=[b"jpeg"])
    assert sent[-1][1][0]["text"] == '{"body": "[전화번호]"}' and sent[-1][1][1]["image_url"]["url"] == "data:image/jpeg;base64,anBlZw=="
@pytest.mark.parametrize("visual,number,yes,expected", [(False, "7", True, "unread"), (True, "7", True, "pending"), (True, "7", False, "unread"), (True, "11", True, "unread"), (True, None, True, "unread")])
def test_calendar_and_picture_only(monkeypatch, visual, number, yes, expected):
    calls = []
    def outside(site, system, data, about, **options):
        calls.append(options.get("images", ()))
        if "questions" in data:
            return {"answers": [dict(id=q["id"], yes=yes) for q in data["questions"]]}
        return dict(events=[dict(id=1, name="눈꽃놀이", name_line=2 if number else None, first="2027-01-07", kind="event", when=number or "7", when_line=1 if number else None)], not_dates=[r[0] for r in data["date_refs"]])
    monkeypatch.setattr(event_book, "ask", outside)
    monkeypatch.setattr(event_confirm, "ask", outside)
    monkeypatch.setattr(jev, "probabilities", lambda *a: {})
    rows = event_extract.extract("[TEST] 2027년 1월", date(2027, 1, 1), [(0, "7 8 9 10\n눈꽃놀이")], images=[b"jpeg"] if visual else ())
    assert rows[0]["status"] == expected
    assert number is not None or rows[0]["evidence"]["reason"] == "그림에만 적혀 있어요. 원문을 보고 확인해 주세요"
    assert all(c == ([b"jpeg"] if visual else ()) for c in calls)
@pytest.mark.parametrize("mode,value", [("ok", 0.9), ("ok", 0.89), ("timeout", 0), ("bad", 0), ("no_key", 0), ("closed", 0.9)])
def test_jev_fallback(monkeypatch, mode, value):
    monkeypatch.setenv("TYPESAFE_API_KEY", "" if mode == "no_key" else "[TEST]")
    monkeypatch.setattr(event_confirm, "CLOSED_PASS", 0.95)
    post = AsyncMock(side_effect=httpx.ReadTimeout("[TEST]")) if mode == "timeout" else AsyncMock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"), json={"answers": {"4": {"type": "noul", "noul": "bad" if mode == "bad" else value}}}))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    seen = []
    monkeypatch.setattr(event_confirm, "ask", lambda *a, **kw: seen.append(kw["images"]) or {"answers": [{"id": 4, "yes": True}]})
    assert event_confirm.confirm([b"jpeg", b"jpeg2"], [{"id": 4, "question": "[TEST] 날짜가 맞나", "closed": mode == "closed"}]) == {4: {"passed": True, "score": value if mode in ("ok", "closed") else None}} and len(seen) == (0 if value >= 0.9 and mode != "closed" else 1)
    assert mode == "no_key" or (len((body := json.loads(post.await_args.kwargs["files"]["request"][1]))["assets"]) == 2 and set(body["questions"]) == {"4"})

def test_alternative_dates_ask_which_day_is_current(monkeypatch):
    rows = [dict(title="[TEST] 소풍", date=date(2027, 1, n), end_date=None, closed=False, status="pending", evidence={}) for n in (7, 8)]
    seen = []
    monkeypatch.setattr(event_confirm, "confirm", lambda images, items, **_: seen.extend(items) or {q["id"]: {"passed": q["id"] == 0, "score": 0.91 if q["id"] == 0 else 0.89} for q in items})
    event_extract._confirm(rows, [b"jpeg"], None)
    assert all("(바뀌기 전 날이나 미뤄질 때의 날이 아니라)" in q["question"] for q in seen)
    assert [r["status"] for r in rows] == ["pending", "unread"] and rows[1]["evidence"]["check_score"] == 0.89

def test_visual_path_does_not_use_text_grid_guesses(monkeypatch):
    for name in ("_grid_month", "_same_cell", "_doubt", "GRID_DAY"):
        monkeypatch.setattr(event_extract, name, None)
    test_calendar_and_picture_only(monkeypatch, True, "7", True, "pending")
