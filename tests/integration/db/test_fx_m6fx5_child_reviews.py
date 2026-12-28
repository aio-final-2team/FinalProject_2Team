"""[TEST] 아이별 마감의 새 입력 판은 해당 아이의 검토만 대체한다."""

import pytest
from sqlalchemy import text

from app.core import users
from app.mock import seed
from app.modules.daily_notes import review
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_daily_notes_runner import teacher as teacher
from tests.integration.db.test_daily_notes_runner import draft
from tests.integration.db.test_fx_m6w7_close import record, signal
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice
from tests.integration.db.test_pr2fix_b import design

SECOND = seed.demo_id("503")


def reviews(client, key):
    response = client.get(BASE + "/staff/reviews", headers=auth(seed.TEACHER))
    assert response.status_code == 200, response.text
    return [r for r in response.json()["items"] if r["target"]["source_id"] == str(key)]


def confirm(client, row):
    return client.post(BASE + f"/staff/reviews/{row['id']}/decisions", headers=auth(seed.TEACHER),
                       json=dict(version=row["version"], action="confirm"))


@pytest.mark.parametrize("second_has_memo", [False, True])
def test_next_child_hides_unfinished_first_child(db_client, seeded_db, teacher, monkeypatch, second_has_memo):
    design(monkeypatch, "a")
    actor = users.get_user(seed.TEACHER)
    if second_has_memo:
        with seeded_db.begin() as conn:
            record(conn, "[TEST] 둘째 아이 종이배", child=SECOND)
    key = signal(actor, child=seed.CHILD)
    first, = reviews(db_client, key)
    assert first["kind"] == "needs_info" and "H5" in first["reason"]
    assert signal(actor, child=SECOND) == key
    # 설정을 꺼도 이미 A로 시작한 아이별 보완 검토를 계속 처리할 수 있어야 한다.
    design(monkeypatch, "legacy")
    after = reviews(db_client, key)
    assert first in after, "둘째 아이의 입력 판이 첫 아이의 미결 H5 검토를 숨겼어요"
    assert len(after) == 1 + int(not second_has_memo)
    with seeded_db.connect() as conn:
        roots = conn.execute(text("""
            SELECT input_version,child_id FROM agent_dispatch
            WHERE source_id=:id AND seq IS NULL ORDER BY input_version
        """), dict(id=str(key))).all()
        assert roots == [(1, seed.CHILD), (2, SECOND)]
        dispatches = conn.execute(text("SELECT * FROM agent_dispatch ORDER BY id")).all()
        notes = conn.execute(text("SELECT * FROM daily_notes ORDER BY id")).all()
        assert [n.child_id for n in notes] == ([SECOND] if second_has_memo else [])
        assert all(n.status != "sent" for n in notes)
        holds = conn.scalar(text("SELECT count(*) FROM agent_holds WHERE code='H5' AND released_at IS NULL"))
        assert holds == 1 + int(not second_has_memo)
    design(monkeypatch, "a")
    assert signal(actor, child=seed.CHILD) == signal(actor, child=SECOND) == key
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT * FROM agent_dispatch ORDER BY id")).all() == dispatches
        assert conn.execute(text("SELECT * FROM daily_notes ORDER BY id")).all() == notes
    decision = confirm(db_client, first)
    assert decision.status_code == 200, decision.text
    assert decision.json()["version"] == first["version"] + 1
    assert any(r["id"] == first["id"] and "H5" in r["reason"] for r in reviews(db_client, key))
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE code='H5' AND released_at IS NULL")) == holds
        assert conn.execute(text("SELECT * FROM daily_notes ORDER BY id")).all() == notes


@pytest.mark.parametrize("previous_child,new_child,remains", [
    (seed.CHILD, seed.CHILD, False),
    (seed.CHILD, None, False),
    (None, seed.CHILD, True),
])
def test_new_input_only_replaces_covered_child(db_client, seeded_db, teacher, monkeypatch,
                                            previous_child, new_child, remains):
    design(monkeypatch, "a")
    key = signal(users.get_user(seed.TEACHER), child=previous_child)
    first, = reviews(db_client, key)
    # 재생성과 같은 접수 함수로 새 판을 넣어 목록·결정의 공통 유효성 조건을 검증한다.
    with seeded_db.begin() as conn:
        entry = conn.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"), dict(id=key)).mappings().one()
        review.enqueue(conn, dict(entry, child_id=new_child), version=2)
    assert (first in reviews(db_client, key)) is remains
    decision = confirm(db_client, first)
    assert decision.status_code == (200 if remains else 409), decision.text
    if not remains:
        assert decision.json()["error"]["code"] == "CARD_VERSION_CONFLICT"


def test_child_new_input_replaces_only_its_review_in_class_batch(db_client, seeded_db, teacher, monkeypatch):
    design(monkeypatch, "a")
    conflicting_supplies_notice(seeded_db, monkeypatch)
    response = draft(db_client, teacher, supplies="내일 별빛축제 수건")
    assert response.status_code == 202, response.text
    key = response.json()["input_id"]
    before = reviews(db_client, key)
    assert len(before) == 20 and all("H1" in r["reason"] for r in before)
    with seeded_db.begin() as conn:
        rid = str(conn.scalar(text("SELECT id FROM agent_reviews WHERE child_id=:child"), dict(child=seed.CHILD)))
        entry = conn.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"), dict(id=key)).mappings().one()
        review.enqueue(conn, dict(entry, child_id=seed.CHILD), version=2)
    after = reviews(db_client, key)
    assert after == [r for r in before if r["id"] != rid]
    assert confirm(db_client, next(r for r in before if r["id"] == rid)).status_code == 409
    assert confirm(db_client, after[0]).status_code == 200
