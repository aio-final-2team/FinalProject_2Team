"""실제 호출 없이 받아쓰기 인자·가리기·요약 1회를 확인해요."""

from dataclasses import replace
from datetime import datetime
import json
from types import SimpleNamespace
from uuid import uuid4

from agents import consultations as analysis
from app.core import consultation_notes as notes, media
from app.core.schedule import KST


def test_consultation_transcription_and_masked_summary(monkeypatch, tmp_path):
    import openai
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    path = tmp_path/"virtual.mp3"
    path.write_bytes(b"ID3[TEST]")
    calls, writes, models = [], [], []
    def transcribe(**kwargs):
        calls.append(kwargs)
        assert kwargs["file"].read() == b"ID3[TEST]"
        return "[TEST] 기침약, 010-1234-5678, parent@example.com"
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=transcribe))))
    class Summary:
        def __init__(self, role):
            assert role == "DOCUMENT"
        def json(self, system, user):
            models.append((system, user))
            assert "010-1234-5678" not in user and "parent@example.com" not in user
            assert "[전화번호]" in user and "[이메일]" in user and "기침약" in user
            assert "대화에 없는 말은 쓰지 않는다" in system and "공통 규칙" in system
            return {"summary": "[TEST] 대화\n걱정\n합의", "parent_concerns": [], "agreed_actions": [],
                    "sensitive_mentions": [{"kind": "health", "sentence": "[TEST] 기침약"}], "follow_up_date": None}
    monkeypatch.setattr("agents.ask.OpenAIModel", Summary)
    monkeypatch.setattr(notes, "settings", replace(notes.settings, consultation_analyzer="openai"))
    monkeypatch.setattr(notes, "_repo", lambda: SimpleNamespace(
        claim=lambda _: {"id": uuid4(), "audio_path": path.name, "created_at": datetime.now(KST)},
        finish=lambda *args, **kwargs: writes.append(kwargs), guardian_of=lambda _: SimpleNamespace(role="parent"),
        other_child_names=lambda _: []))
    monkeypatch.setattr(notes, "complete", lambda guardian: True)
    monkeypatch.delenv("LLM_MODEL_TRANSCRIBE", raising=False)
    notes.run(uuid4())
    assert len(models) == 1 and writes[-1]["status"] == "draft"
    assert "010-1234-5678" not in str(writes) and "parent@example.com" not in str(writes)
    assert calls[-1]["model"] == "gpt-4o-mini-transcribe" and calls[-1]["language"] == "ko"
    monkeypatch.setenv("LLM_MODEL_TRANSCRIBE", "[TEST] custom-transcriber")
    analysis.transcribe(path, stub=False)
    assert calls[-1]["model"] == "[TEST] custom-transcriber"


def test_analyze_stub_runs_without_a_situation_card(monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setattr(notes, "settings", replace(notes.settings, consultation_analyzer="stub"))
    monkeypatch.setattr(notes, "media", SimpleNamespace(path=lambda _: "fixture-audio"))
    monkeypatch.setattr(notes, "_repo", lambda: SimpleNamespace(other_child_names=lambda _: []))
    monkeypatch.setattr(analysis, "transcribe", lambda path, *, stub: "담임: [TEST] 상담 대화")
    observed = []

    def summarize(transcript, *, stub, day, who=None, names=()):
        observed.append((stub, who))
        return {"summary": "요약", "parent_concerns": [], "agreed_actions": [],
                "sensitive_mentions": [], "follow_up_date": None}

    monkeypatch.setattr(analysis, "summarize", summarize)
    monkeypatch.setattr(notes.audit, "model_run", lambda *_: nullcontext())
    result = notes.analyze({"id": uuid4(), "audio_path": "fixture", "created_at": datetime.now(KST)})
    assert result["content"]["summary"] == "요약"
    assert observed == [(True, {})]


def test_summary_reads_relative_dates_from_the_booked_day_not_the_upload_day(monkeypatch):
    """22일 상담의 녹음을 23일에 올려도 '내일'은 23일이에요. 예약보다 먼저 올리면 올린 날을 써요."""
    from contextlib import nullcontext

    monkeypatch.setattr(notes, "settings", replace(notes.settings, consultation_analyzer="stub"))
    monkeypatch.setattr(notes, "media", SimpleNamespace(path=lambda _: "fixture-audio"))
    monkeypatch.setattr(notes, "_repo", lambda: SimpleNamespace(other_child_names=lambda _: []))
    monkeypatch.setattr(analysis, "transcribe", lambda path, *, stub: "담임: [TEST] 내일 연락드릴게요")
    monkeypatch.setattr(notes.audit, "model_run", lambda *_: nullcontext())
    days = []

    def summarize(transcript, *, stub, day, who=None, names=()):
        days.append(day)
        return {"summary": "요약", "parent_concerns": [], "agreed_actions": [],
                "sensitive_mentions": [], "follow_up_date": None}

    monkeypatch.setattr(analysis, "summarize", summarize)
    uploaded = datetime(2026, 12, 23, 9, tzinfo=KST)
    for booked in (22, 24):
        notes.analyze({"id": uuid4(), "audio_path": "fixture", "created_at": uploaded,
                       "who": {"event_day": uploaded.date().replace(day=booked)}})
    assert [day.day for day in days] == [22, 23]


def test_direct_consultation_summary_masks_transcript(monkeypatch):
    sent = []

    class Summary:
        def __init__(self, role):
            assert role == "DOCUMENT"

        def json(self, system, user):
            sent.append((system, json.loads(user)))
            return {"summary": "가상 요약"}

    monkeypatch.setattr("agents.ask.OpenAIModel", Summary)
    analysis.summarize("보호자 010-1234-5678", stub=False, day=datetime.now(KST).date())
    system, user = sent[0]
    assert user["transcript"] == "보호자 [전화번호]"
    assert "- 상담한 날:" in system and "- 글이 온 날:" not in system


def test_long_consultation_is_transcribed_in_pieces(monkeypatch, tmp_path):
    """받아쓴 글 상한(2,000토큰) 때문에 30분 상담 뒤가 잘리지 않게 나눠 받아쓰고, 기다리는 시간도 크기에 맞춰요."""
    import openai
    path = tmp_path/"long.webm"
    path.write_bytes(b"\x1a\x45\xdf\xa3" + b"0" * (32_000 // 8 * 1800))  # 32kbps 30분 크기
    seen = {}
    def create(**kwargs):
        seen.update(kwargs)
        return "[TEST] 담임: 끝까지"
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: seen.update(timeout=kw["timeout"]) or SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create))))
    assert analysis.transcribe(path, stub=False) == "[TEST] 담임: 끝까지"
    assert seen["chunking_strategy"] == "auto" and 200 < seen["timeout"] < 300

