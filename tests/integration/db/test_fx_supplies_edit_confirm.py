"""[TEST] DB에서 준비물을 고쳐 저장하면 AI를 다시 부르지 않고 바로 확정되며, 반 보류(H1/H3)도 내려가요."""

import json
from copy import deepcopy
from dataclasses import replace

from sqlalchemy import text

from agents import supplies as ai
from app.core import config
from app.mock import seed
from tests.integration.db.test_daily_notes_runner import BASE, draft, notes, teacher as teacher  # noqa: F401
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice


def _with_supplies(content, value):
    updated = deepcopy(content)
    items = [line for line in updated["items"] if line["key"] != "supplies"]
    items.append(dict(key="supplies", label="준비물", value=value, source=dict(type="teacher_input")))
    updated["items"] = items
    return updated


def test_edit_supplies_releases_hold_without_ai_reread(db_client, teacher, seeded_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    conflicting_supplies_notice(seeded_db, monkeypatch)
    created = draft(db_client, teacher, supplies="내일 별빛축제 수건")
    assert created.status_code == 202, created.text
    input_id = created.json()["input_id"]

    with seeded_db.connect() as conn:
        open_holds = conn.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.org_id=:org AND d.incident_id=:input AND h.released_at IS NULL
        """), dict(org=seed.ORG, input=input_id)).all()
    assert open_holds, "[TEST] 충돌하는 공지가 있는데 준비물 보류가 생기지 않았어요"

    # PATCH 도중 AI를 다시 부르면 즉시 실패하도록 막는다.
    def forbid_reread(*args, **kwargs):
        raise AssertionError("[TEST] 준비물 수정 저장에서 AI를 다시 부르면 안 돼요")

    monkeypatch.setattr(ai, "read", forbid_reread)

    listed = notes(db_client, teacher)
    assert len(listed) == 20

    # 첫 아이에는 다른 확인(child)과 이미 해결하려는 확인을 함께 둔다.
    first = listed[0]
    extra_checks = [
        dict(id="child-keep", item_key="child", kind="sensitive", problem="[TEST] 아이 메모 확인",
             action="[TEST] 확인해 주세요", sentence=None, request_id=None),
        dict(id="child-done", item_key="child", kind="date_check", problem="[TEST] 해결할 확인",
             action="[TEST] 확인해 주세요", sentence=None, request_id=None),
    ]
    with seeded_db.begin() as conn:
        conn.execute(
            text("UPDATE daily_notes SET open_checks=open_checks || CAST(:extra AS jsonb) WHERE id=:id"),
            dict(id=first["id"], extra=json.dumps(extra_checks)),
        )

    # confirm=False로 준비물만 고쳐도 supplies 확인만 내려가고 child-keep은 남고 child-done은 선택대로 사라진다.
    res_first = db_client.patch(
        f"{BASE}/daily-notes/{first['id']}", headers=teacher,
        json={"content": _with_supplies(first["content"], "[TEST] 물통"), "resolved_checks": ["child-done"]},
    )
    assert res_first.status_code == 200, res_first.text
    saved_first = res_first.json()["note"]
    assert [c["id"] for c in saved_first["open_checks"]] == ["child-keep"]
    assert saved_first["status"] == "needs_check"

    # 아직 다른 아이에 supplies 확인이 남아 있으면 반 보류는 유지된다.
    with seeded_db.connect() as conn:
        still_held = conn.scalar(text("""
            SELECT count(*) FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.org_id=:org AND d.incident_id=:input AND h.released_at IS NULL
              AND h.code IN ('H1', 'H3')
        """), dict(org=seed.ORG, input=input_id))
    assert still_held >= 1

    # 첫 아이의 남은 확인까지 닫고 확정한다.
    res_first_ok = db_client.patch(
        f"{BASE}/daily-notes/{first['id']}", headers=teacher,
        json={"resolved_checks": ["child-keep"], "confirm": True},
    )
    assert res_first_ok.status_code == 200 and res_first_ok.json()["note"]["status"] == "ready"

    # 나머지 아이들은 resolved_checks 없이 준비물만 고쳐 바로 확정한다.
    for row in listed[1:]:
        res = db_client.patch(
            f"{BASE}/daily-notes/{row['id']}", headers=teacher,
            json={"content": _with_supplies(row["content"], "[TEST] 물통"), "confirm": True},
        )
        assert res.status_code == 200, res.text
        assert res.json()["note"]["status"] == "ready" and res.json()["note"]["open_checks"] == []

    # 마지막 아이까지 준비물 확인이 사라지면 반 보류(H1/H3)가 내려가고 이력이 남는다.
    with seeded_db.connect() as conn:
        remaining_holds = conn.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.org_id=:org AND d.incident_id=:input AND h.released_at IS NULL
              AND h.code IN ('H1', 'H3')
        """), dict(org=seed.ORG, input=input_id)).all()
        released_rows = conn.execute(text("""
            SELECT h.released_by, e.detail->>'release_reason' AS release_reason
            FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            LEFT JOIN events e ON e.org_id=h.org_id AND e.action='resumed' AND e.detail->>'hold_id'=h.id::text
            WHERE d.org_id=:org AND d.incident_id=:input AND h.code IN ('H1', 'H3')
        """), dict(org=seed.ORG, input=input_id)).mappings().all()
        resolved_events = conn.execute(text("""
            SELECT detail->>'check_kind' AS kind, detail->>'action' AS action
            FROM events WHERE daily_note_id=:id AND action='daily_note_check_resolved' ORDER BY id
        """), dict(id=listed[1]["id"])).mappings().all()
    assert remaining_holds == []
    assert released_rows and all(r["released_by"] == seed.TEACHER and r["release_reason"] == "supplies_checked"
                                 for r in released_rows)
    assert any(e["kind"] == "date_check" and e["action"] == "edit" for e in resolved_events)
