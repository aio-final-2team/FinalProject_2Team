"""[TEST] 채점 모델에 저장 암호문 대신 가림 처리한 원래 요청이 도착해요."""
from sqlalchemy import text

from app.core import online_judge as judge
from tests.integration.db.test_mt_ins2_scoring import JudgeModel, saved_reply


def test_saved_reply_restores_text_before_model_and_fingerprinting(seeded_db, monkeypatch):
    monkeypatch.setenv("QUALITY_SCORING", "all")
    with seeded_db.begin() as conn:
        card, _ = saved_reply(conn)
        stored = conn.scalar(text("SELECT r.body FROM requests r JOIN cards c ON c.request_id=r.id WHERE c.id=:id"),
                             dict(id=card))
    assert stored.startswith("enc:v1:")
    model = JudgeModel()
    assert judge.sweep(model=model) == 1
    assert len(model.calls) == 1
    request = model.calls[0]["input"]["request"]
    assert "[TEST] 문의" in request and "enc:v1:" not in request and "010-1234-5678" not in request
    assert judge.sweep(model=model) == 0
