"""[TEST] 새 품질 채점기도 원본 컬럼 AAD로 복원한 명부를 받아요."""
from sqlalchemy import text

from app.core import online_judge as judge
from app.core.pii_fields import read_value
from app.mock import seed
from tests.integration.db.test_mt_ins2_scoring import JudgeModel, saved_reply


def test_judge_restores_both_rosters(seeded_db, monkeypatch):
    monkeypatch.setenv("QUALITY_SCORING", "all")
    with seeded_db.begin() as conn:
        saved_reply(conn)
        expected = set()
        for table in ("children", "users"):
            expected.update(read_value(value, f"{table}.display_name") for value in
                            conn.scalars(text(f"SELECT display_name FROM {table} WHERE org_id=:org"),
                                         dict(org=seed.ORG)))
    seen = []
    evaluate = judge.evaluate

    def checked(*args, names, **kwargs):
        seen.append(set(names))
        assert set(names) == expected
        assert not any(value.startswith("enc:v1:") for value in names)
        return evaluate(*args, names=names, **kwargs)

    monkeypatch.setattr(judge, "evaluate", checked)
    assert judge.sweep(model=JudgeModel()) == 1
    assert seen == [expected]
