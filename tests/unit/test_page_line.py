"""[TEST] 의심 줄 확대는 이미 가린 그림만 쓰고 통과한 한 줄만 바꿔요."""
from io import BytesIO
from threading import Barrier, Event
import math
import pytest
from PIL import Image
import pdfplumber
from agents import page_read
from app.core import page_images
from tests.unit.test_page_images import pdf

@pytest.fixture
def picture(monkeypatch):
    output = BytesIO()
    Image.new("RGB", (200, 300), "white").save(output, "JPEG")
    image = output.getvalue()
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [image])
    return image

@pytest.mark.parametrize("mode", ["pass", "low", "no_box", "multiline", "fail", "header", "deadline"])
def test_one_line_only(monkeypatch, picture, mode):
    original = ("## " if mode == "header" else "") + "[TEST] 틀린 줄\r\n[TEST] 나머지\n"
    calls, checks, release, stopped = [], [], Event(), Event()
    def ask(site, system, data, about, **options):
        calls.append(data)
        assert options["image_detail"] == "high" and options["model"].reasoning_effort == "low"
        if "line" not in data:
            return {"text": original}
        with Image.open(BytesIO(options["images"][0])) as crop:
            assert crop.width == 400 and crop.height == 128
        if mode == "deadline":
            release.wait(2)
            stopped.set()
        if mode == "fail":
            raise RuntimeError("[TEST] line failure")
        return {"text": "[TEST] 바른 줄\n[TEST] 둘째" if mode == "multiline" else "[TEST] 바른 줄"}
    def jev(images, questions):
        checks.append(questions)
        if "diff" in questions:
            return {"diff": .3, "0": .2, "1": .9}
        if "box0" in questions:
            return {} if mode == "no_box" else {"box0": dict(top=.25, bottom=.4, left=.2, right=.8)}
        return {"line": .49 if mode == "low" else .5}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", jev)
    if mode == "deadline":
        monkeypatch.setattr(page_read, "BUDGET", .1)
    result = page_read.read("[TEST].pdf", b"pdf", [])
    release.set()
    if mode == "deadline":
        assert stopped.wait(2) and result["seconds"] < .5
    accepted = mode in ("pass", "header")
    assert result["text"] == (original.replace("틀린", "바른") if accepted else original)
    assert bool(result["doubt"]) != accepted and len(calls) == (1 if mode == "no_box" else 2)
    assert len(checks) <= 3 and result["images"] == [picture]
    raw = result["raw"][1][0]["lines"]["0"]
    assert raw["before"] == original.splitlines()[0] and raw["score_before"] == .2
    if accepted:
        assert raw["score_after"] == .5 and raw["after"] == result["text"].splitlines()[0] and raw["box"]["top"] == .25

@pytest.mark.parametrize("low_count", [0, 9])
def test_whole_page_only_for_zero_or_many_low_lines(monkeypatch, picture, low_count):
    original = "\n".join(f"[TEST] 줄{i}" for i in range(max(2, low_count)))
    reads, checks = [], []
    def ask(*args, **kwargs):
        assert "line" not in args[2]
        reads.append(args[2])
        return {"text": original}
    def jev(images, questions):
        checks.append(questions)
        return {"diff": .3 if len(checks) == 1 else .2} | {str(i): .1 if low_count else .9 for i in range(max(2, low_count))}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", jev)
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert len(reads) == len(checks) == 2 and reads[1]["before"] == original and result["doubt"] == []

def test_page_without_a_low_line_tells_only_the_page(monkeypatch, picture):
    reads = []
    monkeypatch.setattr(page_read, "ask", lambda *a, **k: reads.append(a[2]) or {"text": "[TEST] 첫줄\n[TEST] 둘째"})
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a: {"diff": .4, "0": .97, "1": .9})
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert len(reads) == 2 and len(reads[1]["doubt"]) == 2  # 다시 읽을 때의 귀띔은 그대로 준다
    assert result["doubt"] == [] and [m["kind"] for m in result["marks"]] == ["differs"]

def test_line_repairs_run_in_parallel(monkeypatch, picture):
    barrier = Barrier(2)
    def ask(*args, **kwargs):
        if "line" not in args[2]:
            return {"text": "[TEST] 첫줄\n[TEST] 둘째"}
        barrier.wait(2)
        return {"text": args[2]["line"] + " 고침"}
    def jev(images, questions):
        if "diff" in questions:
            return {"diff": .4, "0": .1, "1": .1}
        if "line" in questions:
            return {"line": .9}
        return {key: dict(top=.25, bottom=.4, left=.2, right=.8) for key in questions}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", jev)
    result = page_read.read("[TEST].pdf", b"pdf", [])
    assert result["text"] == "[TEST] 첫줄 고침\n[TEST] 둘째 고침" and result["doubt"] == []

def test_crop_keeps_actual_masked_private_pixels(monkeypatch):
    data = pdf()
    masked = page_images.masked_pages(data, ["김하늘", "하늘"])[0]
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [masked])
    with pdfplumber.open(BytesIO(data)) as doc:
        private = [c for c in doc.pages[0].chars if 60 < c["top"] < 75 and c["text"].strip()]
    with Image.open(BytesIO(masked)) as page:
        width, height = page.size
    def ask(*args, **kwargs):
        if "line" not in args[2]:
            return {"text": "[TEST] ○○"}
        with Image.open(BytesIO(kwargs["images"][0])) as crop:
            assert crop.width == width*2 and private
            top = int((.13-.03)*height)
            for c in private:
                box = tuple(fn(v) for fn, v in zip((math.ceil, math.ceil, math.floor, math.floor),
                    (c["x0"]*200/72*2, (c["top"]*200/72-top)*2, c["x1"]*200/72*2, (c["bottom"]*200/72-top)*2)))
                assert crop.crop(box).getextrema()[0][0] >= 250
        return {"text": "[TEST] ○○"}
    def jev(images, questions):
        if "diff" in questions:
            return {"diff": .4, "0": .1}
        if "line" in questions:
            return {"line": .9}
        return {"box0": dict(top=.13, bottom=.21, left=.1, right=.9)}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", jev)
    assert page_read.read("[TEST].pdf", data, [])["doubt"] == []
