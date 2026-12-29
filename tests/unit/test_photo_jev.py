"""[TEST] 반 사진의 Jev 요청과 실패 시 판정."""

from io import BytesIO
import json
from unittest.mock import AsyncMock

import httpx
from PIL import Image
import pytest

from agents.photos import jev


@pytest.fixture
def photo(monkeypatch):
    from app.core import ai_runs
    monkeypatch.setattr(ai_runs, "record", lambda **k: None)
    monkeypatch.setenv("TYPESAFE_API_KEY", "[TEST]")
    output = BytesIO()
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 274: 6, 34853: {1: "N", 2: (37., 30., 0.)}})
    Image.new("RGB", (2000, 100)).save(output, "JPEG", exif=exif, icc_profile=b"[TEST]")
    return output.getvalue()


@pytest.fixture
def post(monkeypatch):
    fake = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "post", fake)
    return fake


@pytest.mark.parametrize("value,status", [(0.6, "blurry"), (0.5, "blurry"), (0.4, "ready")])
def test_jev_request(photo, post, value, status):
    post.return_value = httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"),
                                       json={"answers": {"answer": {"type": "noul", "noul": value}}})
    assert jev.photo_status(photo, 130) == status
    post.assert_awaited_once()
    assert post.await_args.args == ("https://api.typesafe.ai/v1/systemone",)
    assert post.await_args.kwargs["headers"]["TypeSafe-Danger-Zone-Images"] == "true"
    files = post.await_args.kwargs["files"]
    body = json.loads(files["request"][1])
    ref = body["state"]["photo"]
    assert body["assets"] == {ref: {"type": "image", "part": ref}}
    assert body["model"] == "jev-1.14.0"
    assert body["questions"] == {"answer": {
        "type": "noul", "instructions": "흐리거나 흔들려서 아이 얼굴이나 활동을 알아보기 어려운 사진인가?"}}
    image = Image.open(BytesIO(files[ref][1]))
    assert image.format == "JPEG" and image.size == (280, 1568)
    assert not image.getexif() and "icc_profile" not in image.info


@pytest.mark.parametrize("failure", ["timeout", "500", "json", "range"])
def test_jev_failure_keeps_laplacian(photo, post, failure, caplog):
    if failure == "timeout":
        post.side_effect = httpx.ReadTimeout("[TEST] timeout")
    else:
        body = b'{"answers":{"answer":{"type":"noul","noul":1.1}}}' if failure == "range" else b"[TEST] invalid"
        post.return_value = httpx.Response(500 if failure == "500" else 200, content=body,
                                           request=httpx.Request("POST", "https://test.invalid"))
    assert jev.blur_probability(photo) is None
    assert jev.photo_status(photo, 150) == "ready"
    assert post.await_count == 2
    assert len(caplog.records) == 2 and "[TEST]" not in caplog.text


def test_jev_disabled_or_already_blurry(monkeypatch, photo, post):
    assert jev.photo_status(photo, 129) == "blurry"
    monkeypatch.delenv("TYPESAFE_API_KEY")
    assert jev.blur_probability(photo) is None
    assert jev.photo_status(photo, 130) == "ready"
    post.assert_not_called()


def test_no_consent_keeps_laplacian_without_jev(photo, post):
    assert jev.photo_status(photo, 129, allow_jev=False) == "blurry"
    assert jev.photo_status(photo, 150, allow_jev=False) == "ready"
    post.assert_not_called()

@pytest.mark.parametrize("valid", [True, False])
def test_document_box_and_three_second_timeout(photo, post, monkeypatch, valid):
    client, timeouts = httpx.AsyncClient, []
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: (timeouts.append(kw["timeout"]), client(**kw))[1])
    box = dict(top=.1, bottom=.2, left=.3, right=.4 if valid else .2)
    post.return_value = httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"), json={"answers": {"diff": {"type": "noul", "noul": .3}, "where": {"type": "box", "box": box}}})
    result = jev.probabilities([photo], {"diff": "[TEST] differs?", "where": {"type": "box", "instructions": "[TEST] line"}})
    assert timeouts == [3] and result == ({"diff": .3, "where": box} if valid else {"diff": .3})
    assert json.loads(post.await_args.kwargs["files"]["request"][1])["questions"]["where"]["type"] == "box"
    jev.blur_probability(photo)
    assert timeouts == [3, 3]

def test_document_resizes_every_big_page_before_sending(photo, post):
    pages = []
    for size in ((1654, 2340), (2340, 1654)):
        output = BytesIO()
        Image.new("RGB", size).save(output, "JPEG")
        pages.append(output.getvalue())
    post.return_value = httpx.Response(200, request=httpx.Request("POST", "https://test.invalid"), json={"answers": {"diff": {"type": "noul", "noul": .2}}})
    assert jev.probabilities(pages, {"diff": "[TEST] different?"}) == {"diff": .2}
    files = post.await_args.kwargs["files"]
    refs = json.loads(files["request"][1])["assets"]
    assert len(refs) == 2
    for ref in refs:
        with Image.open(BytesIO(files[ref][1])) as sent:
            assert max(sent.size) <= 1568 and sent.mode == "RGB" and not sent.getexif()
