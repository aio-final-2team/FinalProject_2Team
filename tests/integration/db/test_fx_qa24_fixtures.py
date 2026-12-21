"""[TEST] 준비물 보류 시험은 실제 문서와 교사 입력의 날짜 충돌로 준비해요."""
from datetime import datetime, timedelta

from app.core.schedule import KST
from tests.integration.db.test_fx_note_supplies import upload


def conflicting_supplies_notice(engine):
    day = datetime.now(KST).date()
    with engine.begin() as conn:
        upload(conn, f"{day + timedelta(days=2):%Y-%m-%d} 별빛축제 수건", effective=day)
