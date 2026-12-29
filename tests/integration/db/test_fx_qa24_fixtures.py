"""[TEST] 준비물 보류 시험은 실제 문서와 교사 입력으로 준비해요. 바깥 AI의 답만 정해 두고 자료 읽기·저장 대조·보류는 실제 길을 지나요."""
from datetime import datetime, timedelta

from app.core.schedule import KST
from tests.integration.db.test_fx_note_supplies import supplies_ai, upload


def differing(material):
    """통신문에 있는 행사를 선생님이 다른 날로 적었다고 답해요."""
    lines = [line for doc in material["documents"] for line in doc["content"].splitlines() if "별빛축제" in line]
    return [dict(value=written, conflict=bool(lines) and "별빛축제" in written, quotes=lines)
            for written in material["teacher"].splitlines()]


def conflicting_supplies_notice(engine, monkeypatch):
    day = datetime.now(KST).date()
    with engine.begin() as conn:
        upload(conn, f"{day + timedelta(days=2):%Y-%m-%d} 별빛축제 수건", effective=day)
    supplies_ai(monkeypatch, differing)
