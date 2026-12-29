"""[TEST] 지어낸 쪽만 쓰고 AI·Jev·시간을 바꿔 업로드의 글을 검사해요."""
from threading import Event
from io import BytesIO
import base64
import json
import math
from PIL import Image
import pdfplumber
import pytest
from agents import page_read
from app.core import db, page_images
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from tests.unit.test_page_images import pdf

@pytest.mark.parametrize("mode,reads,checks,mark", [("pass", 1, 1, None), ("fail", 1, 0, "text_only"), ("jev_fail", 1, 1, "unverified"), ("missing_lines", 1, 1, "unverified")])
def test_transcribe_check_retry(monkeypatch, mode, reads, checks, mark):
    sent, verified = [], []
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [b"[TEST] jpeg"])
    def ask(*a, **kw):
        assert not db.holding() and kw["images"] == [b"[TEST] jpeg"]
        sent.append(a[2])
        return {"text": None if mode == "fail" else "## [TEST]\n10월 15일(목): 소풍"}
    def jev(images, questions):
        assert images == [b"[TEST] jpeg"]
        assert "## " not in questions["diff"] and "## " not in questions["0"]
        assert questions["0"].endswith('"[TEST]"')
        verified.append(questions)
        if mode == "jev_fail":
            return {}
        score = .3 if mode in ("doubt", "header", "missing_lines") or mode == "retry" and len(verified) == 1 else .2
        return {"diff": score} | ({} if mode == "missing_lines" else {"0": .4 if mode == "header" else .8, "1": .8 if mode == "header" else .4, "box1": dict(top=.1, bottom=.2, left=.3, right=.4)})
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", jev)
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert len(sent) == reads and len(verified) == checks
    assert (mark is None and result["marks"] == []) or mark in {m["kind"] for m in result["marks"]}
    assert result["text"] == (None if mode == "fail" else "## [TEST]\n10월 15일(목): 소풍")
    assert len(result["raw"][1]) == reads
@pytest.mark.parametrize("mode", ["off", "over_limit", "broken"])
def test_text_fallback_and_scan(monkeypatch, mode):
    monkeypatch.setattr(page_read, "ask", lambda *a, **k: pytest.fail("[TEST] no AI here"))
    result = page_read.read("[TEST].pdf", b"broken" if mode == "broken" else pdf(pages=MAX_DOCUMENT_IMAGE_PAGES + 1 if mode == "over_limit" else 1, scan=mode == "scan"), [], enabled=mode != "off")
    assert result["text"] is None and result["marks"][-1]["text"] == "글자만 읽었어요"
    assert result["unread"] == ([1] if mode == "scan" else [])

def test_parallel_order_and_mixed_scan(monkeypatch):
    def pages(*args, **notes):
        notes["unread"].append(2)
        notes["skipped"].append(2)
        return [b"first", b"third"]
    monkeypatch.setattr(page_images, "pages", pages)
    barrier = __import__('threading').Barrier(2)
    monkeypatch.setattr(page_read, "ask", lambda *a, **k: (barrier.wait(2), {"text": k["images"][0].decode()})[1])
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert result["text"] == "first\n\nthird" and result["unread"] == [2] and set(result["raw"]) == {1, 3}

def test_deadline_keeps_finished_text(monkeypatch):
    release, stopped = Event(), Event()
    def pages(*a, **notes):
        notes["texts"].extend(["[TEST] 첫쪽 뽑은 글", "[TEST] 늦은 쪽 뽑은 글"])
        return [b"first", b"late"]
    monkeypatch.setattr(page_images, "pages", pages)
    monkeypatch.setattr(page_read, "BUDGET", .05)
    def ask(*a, **k):
        if k["images"] == [b"late"]:
            release.wait(2)
            stopped.set()
        return {"text": k["images"][0].decode()}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    result = page_read.read("[TEST].pdf", b"pdf", [])
    release.set()
    assert stopped.wait(2)
    assert result["text"] == "first\n\n[TEST] 늦은 쪽 뽑은 글" and result["seconds"] < .3 and any(m["kind"] == "timeout" for m in result["marks"])
    assert result["raw"][2] == [] and any(m["page"] == 2 and m["kind"] == "text_only" for m in result["marks"])

def test_sent_pixels_mask_names_and_phone(monkeypatch):
    data, received = pdf(), []
    with pdfplumber.open(BytesIO(data)) as doc:
        private = [c for c in doc.pages[0].chars if (60 < c["top"] < 75 or c["top"] > 150) and c["text"].strip()]
    class Outside:
        def json(self, system, user):
            received.append(user)
            assert user[1]["image_url"]["detail"] == "high"
            image = Image.open(BytesIO(base64.b64decode(user[1]["image_url"]["url"].split(",")[1])))
            for c in private:
                box = tuple(fn(v*200/72) for fn,v in zip((math.ceil,math.ceil,math.floor,math.floor),(c["x0"],c["top"],c["x1"],c["bottom"])))
                assert image.crop(box).getextrema()[0][0] >= 250
            assert json.loads(user[0]["text"]) == dict(before="", doubt=[])
            return {"text": "[TEST] ○○\n10월 15일: 소풍"}
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    result = page_read.read("[TEST].pdf", data, ["김하늘", "하늘"], model=Outside())
    assert received and result["text"].startswith("[TEST] ○○")

@pytest.mark.parametrize("effort", [None, "low", "default"])
def test_optional_reasoning_effort_wire(monkeypatch, effort):
    from types import SimpleNamespace as NS
    import openai
    from agents import llm
    from app.core import ai_runs
    sent = []
    def create(**kwargs):
        sent.append(kwargs)
        return NS(choices=[NS(message=NS(content='{"text":"[TEST] 옮긴 글"}'))])
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(create=create))))
    monkeypatch.setattr(ai_runs, "record", lambda **k: None)
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [b"[TEST] jpeg"])
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .8 if len(sent) == 1 else .1, "0": .8})
    result = page_read.read("[TEST].pdf", b"pdf", [], **({"reasoning_effort": effort} if effort != "default" else {}))
    assert result["text"] == "[TEST] 옮긴 글" and len(sent) == 2
    assert all(("reasoning_effort" not in s if effort is None else s["reasoning_effort"] == ("low" if effort == "default" else effort)) for s in sent)
    assert all(s["messages"][1]["content"][1]["image_url"]["detail"] == "high" for s in sent)
    llm.OpenAIModel("CHECKER")._call("[TEST] system", "[TEST] user")
    assert "reasoning_effort" not in sent[-1]

@pytest.mark.parametrize("diff,line,reread,left", [
    (.1, .9, "3월 11일(목): [못 읽음]", ["3월 11일(목): [못 읽음]"]),  # 쪽도 줄도 '그림과 같다'가 나와도 빈칸은 물어요
    (.8, .9, None, ["3월 11일(목): [못 읽음]"]),
    (.1, .9, "3월 11일(목): 소풍", []),  # 크게 잘라 다시 보니 읽혔으면 채우고 묻지 않아요
    (.1, None, None, ["3월 11일(목): [못 읽음]"]),
])
def test_unread_line_is_always_asked(monkeypatch, diff, line, reread, left):
    image = BytesIO()
    Image.new("RGB", (200, 200), "white").save(image, "JPEG")
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [image.getvalue()])
    monkeypatch.setattr(page_read, "ask", lambda purpose, system, data, *a, **k: {
        "text": reread if "line" in data else "## [TEST] 3월\n3월 11일(목): [못 읽음]\n3월 12일(금): 입학식"})
    box = dict(top=.4, bottom=.5, left=.1, right=.9)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda images, questions: {
        key: box if key.startswith("box") else diff if key == "diff" else line
        for key in questions if line is not None or key == "diff"})
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert [d["text"] for d in result["doubt"]] == left
    assert ("[못 읽음]" in result["text"]) == bool(left)
    assert ({m["kind"] for m in result["marks"]} == {"doubt"}) == bool(left)
