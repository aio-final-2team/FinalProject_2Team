"""[TEST] 교직원 검토도 아이의 현재 반과 담임 범위를 다시 확인한다."""

from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_text

from agents import llm
from app.core import config
from app.core.schedule import KST
from app.mock import seed
from tests.integration.api.test_staff_ask import add_doc
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_fx_win_instructions import instruction as instruction
from tests.integration.db.test_fx_win_staff import URL, inquiry as inquiry


def review(db_client, source):
    response = db_client.get(BASE + "/staff/reviews", headers=auth(seed.TEACHER))
    assert response.status_code == 200, response.text
    return [r for r in response.json()["items"] if r["target"]["source_id"] == source]


def assert_revoked(db_client, source, row):
    remaining = review(db_client, source)
    decision = db_client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=auth(seed.TEACHER),
                              json=dict(action="confirm", version=row["version"]))
    assert (remaining, decision.status_code) == ([], 404)


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_staff_child_move_keeps_old_review(inquiry, db_client, seeded_db, monkeypatch, design):
    add_doc("db", "준비물은 수건이에요.", target=seed.CLASS_STAR)
    response = db_client.post(URL, headers=auth(seed.TEACHER), json=inquiry | dict(child_id=str(seed.CHILD)))
    assert response.status_code == 200, response.text
    source = response.json()["source_id"]
    row, = review(db_client, source)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    assert_revoked(db_client, source, row)


def test_child_record_review_visible_after_transfer(instruction, db_client, seeded_db, monkeypatch):
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    day = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        record = conn.scalar(pii_text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:pii_value,:author) RETURNING id
        """, writes={'pii_value': 'daily_records.body'}, defaults={'pii_value': '[TEST] 달팽이를 빚었어요'}), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, author=seed.TEACHER))

    def model(self, system, user):
        if self.role == "SUPERVISOR":
            return dict(jobs=["inquiry"])
        if self.role == "GATHER":
            return dict(calls=[dict(tool="child_records", args=dict(date=str(day)))], done=True)
        if self.role == "DOCUMENT":
            return dict(text="달팽이를 빚었어요", evidence=[dict(source="daily_record", record_id=str(record),
                        chunk_id=None, quote="달팽이를 빚었어요")])
        return dict(passed=True, issues=[])

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    response = db_client.post(URL, headers=auth(seed.TEACHER), json=dict(
        body="[TEST] 오늘 점토로 뭘 빚었나요?", classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD)))
    assert response.status_code == 200, response.text
    source = response.json()["source_id"]
    row, = review(db_client, source)
    assert row["reason"] == "달팽이를 빚었어요"
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    assert_revoked(db_client, source, row)


@pytest.mark.parametrize("change", ["homeroom", "withdrawn"])
def test_staff_child_review_rechecks_current_roster(inquiry, db_client, seeded_db, change):
    add_doc("db", "준비물은 수건이에요.", target=seed.CLASS_STAR)
    response = db_client.post(URL, headers=auth(seed.TEACHER), json=inquiry | dict(child_id=str(seed.CHILD)))
    assert response.status_code == 200, response.text
    source = response.json()["source_id"]
    row, = review(db_client, source)
    with seeded_db.begin() as conn:
        if change == "homeroom":
            conn.execute(text("UPDATE classroom_staff SET is_homeroom=false WHERE user_id=:teacher"),
                         dict(teacher=seed.TEACHER))
        else:
            conn.execute(text("UPDATE children SET withdrawn_at=now() WHERE id=:child"), dict(child=seed.CHILD))
    assert_revoked(db_client, source, row)
