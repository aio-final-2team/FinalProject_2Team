"""[TEST] 그림 일정 확인은 실제 AI 없이 전송과 미정 처리를 검사해요."""
from datetime import date
from io import BytesIO
from PIL import Image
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
    assert "detail" not in sent[-1][1][1]["image_url"]
    assert sent[-1][1][0]["text"] == '{"body": "[전화번호]"}' and sent[-1][1][1]["image_url"]["url"] == "data:image/jpeg;base64,anBlZw=="
@pytest.mark.parametrize("visual,number,yes,expected", [(False, "1/7", True, "pending"), (True, "1/7", True, "pending"), (True, "1/7", False, "unread"), (True, "1/11", True, "unread")])
def test_text_reading_then_picture_confirmation(monkeypatch, visual, number, yes, expected):
    reads, confirmations = [], []
    def outside(site, system, data, about, **options):
        reads.append(options.get("images", ()))
        return dict(events=[dict(id=1, name="눈꽃놀이", name_line=1, first="2027-01-07", kind="event", when=number, when_line=1)], not_dates=[r[0] for r in data["date_refs"]])
    def confirm(site, system, data, about, **options):
        confirmations.append(options["images"])
        return {"answers": [dict(id=q["id"], yes=yes) for q in data["questions"]]}
    monkeypatch.setattr(event_book, "ask", outside)
    monkeypatch.setattr(event_confirm, "ask", confirm)
    monkeypatch.setattr(jev, "probabilities", lambda *a: {})
    rows = event_extract.extract("[TEST] 2027년 1월", date(2027, 1, 1), [(0, "1/7 눈꽃놀이")], images=[b"jpeg"] if visual else ())
    assert rows[0]["status"] == expected and reads and all(c == () for c in reads)
    assert not confirmations or visual and all(c == [b"jpeg"] for c in confirmations)
@pytest.mark.parametrize("mode,value", [("ok", 0.9), ("ok", 0.89), ("timeout", 0), ("bad", 0), ("no_key", 0), ("closed", 0.9)])
def test_jev_fallback(monkeypatch, mode, value):
    output = BytesIO()
    Image.new("RGB", (400, 400)).save(output, "JPEG")
    images = [output.getvalue()] * 2
    monkeypatch.setenv("TYPESAFE_API_KEY", "" if mode == "no_key" else "[TEST]")
    monkeypatch.setattr(event_confirm, "CLOSED_PASS", 0.95)
    post = AsyncMock(side_effect=httpx.ReadTimeout("[TEST]")) if mode == "timeout" else AsyncMock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"), json={"answers": {"4": {"type": "noul", "noul": "bad" if mode == "bad" else value}}}))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    seen = []
    monkeypatch.setattr(event_confirm, "ask", lambda *a, **kw: seen.append(kw["images"]) or {"answers": [{"id": 4, "yes": True}]})
    assert event_confirm.confirm(images, [{"id": 4, "question": "[TEST] 날짜가 맞나", "closed": mode == "closed"}]) == {4: {"passed": True, "score": value if mode in ("ok", "closed") else None, "all_score": None}} and len(seen) == (0 if value >= 0.9 and mode != "closed" else 1)
    assert mode == "no_key" or (len((body := json.loads(post.await_args.kwargs["files"]["request"][1]))["assets"]) == 2 and set(body["questions"]) == {"4", "all"})

def test_alternative_dates_ask_which_day_is_current(monkeypatch):
    rows = [dict(title="[TEST] 소풍", date=date(2027, 1, n), end_date=None, closed=False, status="pending", evidence={}) for n in (7, 8)]
    seen = []
    monkeypatch.setattr(event_confirm, "confirm", lambda images, items, **_: seen.extend(items) or {q["id"]: {"passed": q["id"] == 0, "score": 0.91 if q["id"] == 0 else 0.89} for q in items})
    event_extract._confirm(rows, [b"jpeg"], None)
    assert all("(바뀌기 전 날이나 미뤄질 때의 날이 아니라)" in q["question"] for q in seen)
    assert [r["status"] for r in rows] == ["pending", "unread"] and rows[1]["evidence"]["check_score"] == 0.89

def test_read_and_weekly_require_text_lines_and_send_no_images(monkeypatch):
    calls = []
    monkeypatch.setattr(event_book, "ask", lambda *a, **kw: calls.append(kw) or {"events": [], "answers": []})
    event_book.read({"lines": []})
    event_book.special([], listed=[], lines=[])
    assert len(calls) == 2 and all("images" not in c for c in calls)
    events, wrong = event_book._items(event_book.Event, [dict(id=1, name="[TEST]", name_line=None, kind="event", first="2027-01-07", when="1/7", when_line=None)], "events")
    assert events == [] and wrong

@pytest.mark.parametrize("all_score,closed,count,expected_ai", [(0.9, False, 2, []), (0.9, True, 2, [2]), (0.89, False, 2, [1]), (None, False, 2, [0, 1]), (0.9, False, 1, [])])
def test_summary_first_confirmation(monkeypatch, all_score, closed, count, expected_ai):
    rows = [dict(title=f"[TEST] 일정{i}", date=date(2026, 10, 15+i), end_date=date(2026, 10, 16) if i == 0 else None, closed=closed and i == 0, status="pending", evidence={}) for i in range(count)]
    requests, ai = [], []
    def probabilities(images, questions):
        requests.append((images, questions))
        return {} if all_score is None else {"all": all_score, "0": 0.91 if count > 1 else 0.89, "1": 0.89, "2": 0.89}
    def outside(*args, **kwargs):
        assert kwargs["images"] == [b"[TEST] jpeg"]
        ai.extend(q["id"] for q in args[2]["questions"])
        return {"answers": [{"id": q["id"], "yes": True} for q in args[2]["questions"]]}
    monkeypatch.setattr(jev, "probabilities", probabilities)
    monkeypatch.setattr(event_confirm, "ask", outside)
    event_extract._confirm(rows, [b"[TEST] jpeg"], None)
    assert ai == expected_ai
    assert len(requests) == 1 and requests[0][0] == [b"[TEST] jpeg"]
    question = requests[0][1]["all"]
    assert question == "AI가 안내문 그림을 보고 요약한 일정이다. 그림에 적힌 내용과 모두 맞는가?\n" + "\n".join(f"- [TEST] 일정{i}: 2026년 10월 {15+i}일({'목' if i == 0 else '금'})" + (" ~ 2026년 10월 16일(금)" if i == 0 else "") for i in range(count))
    assert len(requests[0][1]) == count + 1 + int(closed)
    assert all(r["status"] == "pending" and r["evidence"]["all_score"] == all_score for r in rows)
    assert rows[0]["evidence"]["check_score"] == (None if all_score is None else 0.91 if count > 1 else 0.89)

@pytest.mark.parametrize("line,all_score,ai_yes,passed,asked", [(0.45, 0.95, True, False, 0), (0.45, 0.6, True, False, 0), (0.5, 0.6, True, True, 1), (None, 0.6, True, True, 1), (None, 0.95, True, True, 0)])
def test_a_line_the_picture_check_denies_goes_to_a_person(monkeypatch, line, all_score, ai_yes, passed, asked):
    seen = []
    monkeypatch.setattr(jev, "probabilities", lambda *a: {"all": all_score} | ({} if line is None else {"7": line}))
    monkeypatch.setattr(event_confirm, "ask", lambda *a, **kw: seen.append(1) or {"answers": [dict(id=7, yes=ai_yes)]})
    answer = event_confirm.confirm([b"[TEST]"], [dict(id=7, question="[TEST] 날짜가 맞나")])
    assert answer == {7: dict(passed=passed, score=line, all_score=all_score)} and len(seen) == asked
