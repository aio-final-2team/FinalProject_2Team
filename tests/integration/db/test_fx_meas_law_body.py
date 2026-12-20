"""[TEST] 법령 조문을 자료로 모아 회신 작성기에 넘길 때 조문 본문이 후보에 그대로 실린다."""

from datetime import datetime

from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import ports, reply_service
from app.modules.orchestration.interfaces import Scope
from tests.integration.db.test_public_sources_t52 import FakeLaw

TODAY = datetime.now(KST).date()
STAFF = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, TODAY, teacher_id=seed.TEACHER)
BODY = "아동의 신체에 손상을 주는 신체적 학대행위 금지"


def test_law_article_body_reaches_writer_candidates(seeded_db, monkeypatch):
    class Law(FakeLaw):
        def get_article(self, law_name, article):
            return dict(super().get_article(law_name, article), text=f"{law_name} {article}\n{BODY}")

    monkeypatch.setattr("tools.public_apis.law.LawClient", Law)
    law = ports.law_article(STAFF, "child_safety")
    req = dict(type="inquiry", body="[TEST] 아동복지법 신체적 행위 금지는 몇 조에 어떻게 적혀 있나요?")
    with seeded_db.begin() as conn:
        candidates = reply_service._candidates(conn, STAFF, req, [law])
    assert [c["content"] for c in candidates] == [f"아동복지법 제17조\n{BODY}"]
    print("[TEST] candidate_keys", sorted(candidates[0]))
