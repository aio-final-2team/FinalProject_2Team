"""[TEST] 상담 음성 요약이 바깥 AI로 보내는 글에 다른 아이 이름이 없는지 봐요."""
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

from app.core import consultation_notes
from app.core.schedule import KST
from app.mock import seed


def test_consultation_audio_summary_masks_other_children(db_client, monkeypatch):
    """음성 분석의 요약 입력에서도 글 대본 길처럼 상담 아이 말고 다른 아이 이름을 가려요."""
    from agents import consultations as analysis
    sent = []
    monkeypatch.setattr(analysis, "transcribe", lambda path, *, stub: "교사: 노을이도 같이 놀았어요. 하늘이는 잘 지내요.")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(
        json=lambda system, user: sent.append(user) or {"summary": "[TEST] 요약"}))
    monkeypatch.setattr(consultation_notes, "settings", SimpleNamespace(consultation_analyzer="openai"))
    monkeypatch.setattr(consultation_notes, "media", SimpleNamespace(path=lambda name: name))
    note = {"id": uuid4(), "org_id": seed.ORG, "child_id": seed.CHILD, "created_at": datetime.now(KST),
            "audio_path": "x.mp3", "booking_id": None}
    try:
        consultation_notes.analyze(note)
    except Exception:
        pass  # 요약 모양 검사는 이 시험 대상이 아니에요
    assert len(sent) == 2  # 요약 모양이 틀리면 한 번 더 써요. 두 번 다 가린 글이어야 해요
    assert all("노을" not in text and "하늘" in text for text in sent)
