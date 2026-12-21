"""[TEST] 조작부터 이력까지 검사한다. 글을 보관하는 곳은 발송 판뿐이다."""

import json
from dataclasses import replace
from threading import Barrier

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json, event_query


from app.core import config
from app.core.log_policy import edit_metrics, fingerprint
from app.maintenance import purge_withdrawn
from app.mock import seed
from tests.integration.db.test_care_requests import setup_request
from tests.integration.db.test_daily_note_graph_writer import graph_models as graph_models
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes, teacher as teacher
from tests.integration.db.test_pr2fix_c import confirm_and_send, regenerate

PRIVATE = "[TEST] 알림장 원문 비공개"
LINE = dict(key="day", label="오늘", value=PRIVATE, source={"type": "teacher_input"})


@pytest.fixture(params=[("legacy", "basic"), ("a", "debug")])
def note(request, db_client, teacher, monkeypatch, seeded_db):
    design, detail = request.param
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=detail))
    key = draft(db_client, teacher, activities=PRIVATE, supplies="").json()["input_id"]
    with seeded_db.connect() as conn:
        return conn.execute(pii_json('SELECT * FROM daily_notes WHERE input_id=:key AND child_id=:child', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')),
                            dict(key=key, child=seed.CHILD)).mappings().one()


def history(conn, key, event):
    rows = conn.execute(event_query("""
        SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE daily_note_id=:key AND coalesce(detail->>'event',action)=:event ORDER BY id
    """), dict(key=key, event=event)).all()
    assert PRIVATE not in str(rows)
    return [row.detail for row in rows]


def test_edit_and_each_resolution(db_client, teacher, seeded_db, note):
    items = [dict(LINE, value=PRIVATE + " 뺄 문장"), dict(LINE, key="child"), dict(LINE, key="meal")]
    checks = [dict(id=str(i), kind=kind, item_key=item["key"], problem=PRIVATE,
                   sentence="뺄 문장" if not i else item["value"])
              for i, (item, kind) in enumerate(zip(items, ["sensitive", "not_in_memo", "other_child"]))]
    before = dict(items=items)
    after = dict(items=[LINE, dict(items[1], value=PRIVATE + " 수정"), items[2]])
    with seeded_db.begin() as conn:
        conn.execute(pii_json("""UPDATE daily_notes SET content=CAST(:content AS jsonb),open_checks=CAST(:checks AS jsonb),
                             status='needs_check' WHERE id=:key""", writes={'content': 'daily_notes.content', 'checks': 'daily_notes.open_checks'}),
                     dict(content=json.dumps(before), checks=json.dumps(checks), key=note.id))
    path = f"{BASE}/daily-notes/{note.id}"
    assert db_client.patch(path, headers=teacher, json=dict(content=after, resolved_checks=["0", "1", "2", "2"])).is_success
    assert db_client.patch(path, headers=teacher, json=dict(confirm=True)).is_success
    with seeded_db.connect() as conn:
        edit, = history(conn, note.id, "daily_note_edited")
        assert edit["edit"] == edit_metrics(before, after)
        assert (edit["chars_before"], edit["chars_after"]) == (edit["edit"]["ai_chars"], edit["edit"]["final_chars"])
        assert (edit["version_from"], edit["version_to"]) == (note.version, note.version + 1)
        assert edit["seconds_since_draft"] >= 0
        rows = history(conn, note.id, "daily_note_check_resolved")
        assert [(row["check_kind"], row["action"]) for row in rows] == [
            ("sensitive", "remove"), ("not_in_memo", "edit"), ("other_child", "keep")]


def test_regeneration_hashes_only_replaced_children(db_client, teacher, seeded_db, note):
    with seeded_db.begin() as conn:
        conn.execute(pii_json('UPDATE daily_note_inputs SET activities=:body WHERE id=:key', writes={'body': 'daily_note_inputs.activities'}),
                     dict(body=PRIVATE + " 새 판", key=note.input_id))
    other = next(n for n in notes(db_client, teacher) if n["id"] != str(note.id))
    assert db_client.patch(f"{BASE}/daily-notes/{other['id']}", headers=teacher, json={"content": {"items": [
        dict(LINE, value=PRIVATE + " 교사")]}}).is_success
    regenerate(db_client, teacher, note.input_id)
    with seeded_db.connect() as conn:
        current = conn.scalar(pii_json('SELECT ai_original FROM daily_notes WHERE id=:key', reads=('daily_notes.ai_original',)), dict(key=note.id))
        assert current != note.ai_original
        assert not history(conn, other["id"], "daily_note_regenerated")
        rows = history(conn, note.id, "daily_note_regenerated")
        assert len(rows) == 1
        assert rows[0]["prev_ai_sha"] == fingerprint(note.ai_original)["sha"]
        assert rows[0]["new_ai_sha"] == fingerprint(current)["sha"]
        assert rows[0]["trigger"] == "teacher_regenerate"


def test_sent_corrected_and_purged(db_client, teacher, seeded_db, note):
    content = {"items": [dict(LINE, value=PRIVATE + " 교사")]}
    path = f"{BASE}/daily-notes/{note.id}"
    assert db_client.patch(path, headers=teacher, json={"content": content}).is_success
    confirm_and_send(db_client, teacher)
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json() == {"sent_count": 0}
    final = {"items": [dict(LINE, value=PRIVATE + " 정정")]}
    correction = dict(content=final, version=note.version+1, reason_text="기존 사유")
    assert db_client.post(path + "/correct", headers=teacher, json=correction).is_success
    assert db_client.post(path + "/correct", headers=teacher, json=correction).status_code == 409
    with seeded_db.begin() as conn:
        sent, = history(conn, note.id, "daily_note_sent")
        assert sent["feature"] == "daily_note"
        assert sent["edit"] == edit_metrics(note.ai_original, content, **conn.execute(text("""
            SELECT e.created_at AS drafted_at,n.confirmed_at,n.sent_at FROM daily_notes n JOIN events e
            ON n.id=e.daily_note_id WHERE n.id=:key AND e.action='daily_note_drafted'
        """), dict(key=note.id)).mappings().one())
        versions = conn.execute(pii_json("""
            SELECT version,content,sent_at,corrected_reason FROM daily_note_sent_versions WHERE note_id=:key ORDER BY version
        """, reads=('daily_note_sent_versions.content',)), dict(key=note.id)).all()
        assert [(v.version, v.content) for v in versions] == [(note.version + 1, content), (note.version + 2, final)]
        assert versions[0].sent_at < versions[1].sent_at
        assert versions[0].corrected_reason is None and "기존 사유" not in versions[1].corrected_reason
        conn.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:child"),
                     dict(child=note.child_id))
        assert purge_withdrawn.plan(conn, note.child_id)["daily_note_sent_versions"] == 2
    assert purge_withdrawn.purge_due() == 1
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT 1 FROM daily_note_sent_versions WHERE note_id=:key"), dict(key=note.id))
        assert conn.scalar(text("SELECT count(*) FROM daily_note_sent_versions")) == 19


def test_history_failure_does_not_lose_send(db_client, teacher, seeded_db, note, caplog):
    with seeded_db.begin() as conn:
        conn.execute(text("ALTER TABLE daily_note_sent_versions ADD CONSTRAINT test_failure CHECK (false)"))
    try:
        confirm_and_send(db_client, teacher)
        assert "record_sent_version" in caplog.text and PRIVATE not in caplog.text
        with seeded_db.connect() as conn:
            assert len(history(conn, note.id, "daily_note_sent")) == 1
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text("ALTER TABLE daily_note_sent_versions DROP CONSTRAINT test_failure"))
    correction = dict(content={"items": [LINE]}, version=note.version, reason_text="기록 복구")
    assert db_client.post(f"{BASE}/daily-notes/{note.id}/correct", headers=teacher, json=correction).is_success
    with seeded_db.connect() as conn:
        copies = conn.scalars(pii_json('SELECT content FROM daily_note_sent_versions WHERE note_id=:id ORDER BY version', reads=('daily_note_sent_versions.content',)),
                              dict(id=note.id)).all()
        assert copies == [note.content, correction["content"]]
        assert PRIVATE not in str(history(conn, note.id, "daily_note_corrected"))


def test_care_at_completion_and_send(db_client, teacher, seeded_db):
    rid, _ = setup_request(db_client)
    draft(db_client, teacher, activities=PRIVATE, supplies="")
    response = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                              json={"decision": "complete", "version": 1})
    assert response.is_success
    target = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    line = next(item for item in target["content"]["items"] if item["source"].get("request_id") == rid)
    line["value"] = PRIVATE
    assert db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher,
                           json={"content": target["content"]}).is_success
    confirm_and_send(db_client, teacher)
    with seeded_db.connect() as conn:
        detail = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='completed'"), dict(id=rid))
        assert PRIVATE not in str(detail)
        assert detail["missing_requested_time"] and detail["empty_result"] and detail["unexpected_time_count"] == 0
        sent, = history(conn, target["id"], "daily_note_sent")
        assert sent["care_checked"] >= 1 and sent["medication_mismatch"] == 1 and sent["pickup_mismatch"] == 0


def test_wrong_class_document_denial_survives_rollback(db_client, teacher, seeded_db, note):
    with seeded_db.begin() as conn:
        doc = conn.scalar(pii_json("""INSERT INTO documents(org_id,title,doc_type,source,visibility,ingest_status,content_sha256)
            VALUES (:org,:title,'notice','virtual','parents','succeeded','test-denial') RETURNING id""", writes={'title': 'documents.title'}),
                          dict(org=seed.ORG, title=PRIVATE))
        conn.execute(text("INSERT INTO document_classrooms(org_id,document_id,classroom_id) VALUES (:org,:doc,:room)"),
                     dict(org=seed.ORG, doc=doc, room=seed.CLASS_SUN))
    line = dict(LINE, source=dict(type="document", document_id=str(doc), document_title=PRIVATE))
    response = db_client.patch(f"{BASE}/daily-notes/{note.id}", headers=teacher, json={"content": {"items": [line]}})
    assert response.status_code == 404
    with seeded_db.connect() as conn:
        logs = conn.execute(text("SELECT * FROM access_logs WHERE resource_type='document' AND action='attach'")).all()
        assert PRIVATE not in str(logs)
        assert [(row.resource_id, row.result) for row in logs] == [(str(doc), "class_mismatch")]


def test_peak_counts_active_children(db_client, teacher, seeded_db, graph_models, monkeypatch):
    from agents.graphs import daily_note

    gate = Barrier(2, timeout=10)
    monkeypatch.setattr(daily_note, "concurrency", lambda: 2)
    graph_models(lambda _: pytest.fail("[TEST] external"), lambda _: pytest.fail("[TEST] external"))
    def child(payload, item, common, *args, **kwargs):
        gate.wait()
        return dict(child_id=item["child_id"], content={"items": [LINE]}, open_checks=[])
    monkeypatch.setattr(daily_note, "draft_child", child)
    key = draft(db_client, teacher, activities=PRIVATE, supplies="").json()["input_id"]
    with seeded_db.connect() as conn:
        detail = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='drafted' AND detail->>'incident_id'=:id"),
                             dict(id=key))
        assert PRIVATE not in str(detail)
        assert detail["peak_active_writers"] == 2


def test_event_names_with_extended_constraint(seeded_db, db_client, teacher):
    """[TEST] 0040 소유자의 제약 확장만 트랜잭션 안에서 대역으로 두고 반드시 되돌린다."""
    from app.modules.daily_notes import audit

    assert draft(db_client, teacher, activities=PRIVATE, supplies="").is_success
    with seeded_db.connect() as conn:
        rule = conn.scalar(text("""SELECT pg_get_expr(conbin,conrelid) FROM pg_constraint
            WHERE conrelid='events'::regclass AND conname='events_action_check'"""))
        conn.exec_driver_sql("ALTER TABLE events DROP CONSTRAINT events_action_check")
        conn.exec_driver_sql(f"""ALTER TABLE events ADD CONSTRAINT events_action_check
            CHECK (({rule}) OR action IN ('daily_note_regenerated','daily_note_check_resolved'))""")
        row = conn.execute(pii_json('SELECT * FROM daily_notes WHERE org_id=:org LIMIT 1', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')),
                           {"org": seed.ORG}).mappings().one()
        old = dict(row, open_checks=[dict(id="1", item_key="day", kind="sensitive", sentence=PRIVATE)])
        audit.regenerated(conn, old, row, json.dumps({"items": [LINE]}), "auto_retry")
        audit.resolved(conn, old, row, seed.TEACHER, ["1"])
        rows = conn.execute(event_query("""SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE daily_note_id=:key AND
            action IN ('daily_note_regenerated','daily_note_check_resolved') ORDER BY id"""), dict(key=row.id)).all()
        assert [r.action for r in rows] == ["daily_note_regenerated", "daily_note_check_resolved"]
        assert rows[0].detail["trigger"] == "auto_retry" and rows[1].detail["action"] == "keep"
        assert PRIVATE not in str(rows)
