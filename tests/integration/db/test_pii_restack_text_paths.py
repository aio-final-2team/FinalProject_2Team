"""[TEST] 새 기준판의 달력 알림·기억 사용 기록에도 본문 저장 경계를 적용해요."""
from contextlib import contextmanager
from dataclasses import replace

from sqlalchemy import event, text

from app.core import config
from app.core.field_crypto import decrypt
from app.core.pii_fields import pii_text
from app.mock import seed
from app.modules.documents import calendar
from app.modules.memories import records


def test_calendar_reminder_encrypts_title_and_body(seeded_db, monkeypatch):
    title, body = '[TEST] 새 달력 제목', '[TEST] 새 달력 본문'
    planned = dict(recipient_id=seed.TEACHER, kind='needs_info', title=title, body=body,
                   dedupe_key='calendar:[TEST] restack', deliver_after=calendar.datetime.now(calendar.KST))
    monkeypatch.setattr(calendar, 'reminders', lambda *a, **k: {planned['dedupe_key']: planned})
    with seeded_db.begin() as conn:
        calendar.sync_reminders(conn, seed.ORG, [])
        row = conn.execute(text('SELECT title,body FROM notifications WHERE dedupe_key=:key'),
                           dict(key=planned['dedupe_key'])).one()
        assert title not in row.title and body not in row.body
        assert decrypt(row.title, field='notifications.title') == title
        assert decrypt(row.body, field='notifications.body') == body
        calendar.sync_reminders(conn, seed.ORG, [])
        assert conn.scalar(text('SELECT count(*) FROM notifications WHERE dedupe_key=:key'),
                           dict(key=planned['dedupe_key'])) == 1


def test_legacy_supplied_matches_decrypted_memory_without_sql_plaintext(seeded_db, monkeypatch):
    tone, rule = '[TEST] 비공개 말투', '[TEST] 비공개 규칙'
    observed, sql_params = [], []
    with seeded_db.begin() as conn:
        mid = conn.scalar(pii_text("""INSERT INTO memories(org_id,owner_id,kind,content)
            VALUES (:org,:owner,'tone',:content) RETURNING id""", writes={'content': 'memories.content'}),
                          dict(org=seed.ORG, owner=seed.TEACHER, content=tone))
        rid = conn.scalar(pii_text("""INSERT INTO memory_rules(org_id,owner_id,reason_code,rule_text,rule_json,status)
            VALUES (:org,:owner,'other',:content,'{}','active') RETURNING id""", writes={'content': 'memory_rules.rule_text'}),
                          dict(org=seed.ORG, owner=seed.TEACHER, content=rule))

        @contextmanager
        def transaction():
            yield conn

        monkeypatch.setattr('app.core.db.transaction', transaction)
        monkeypatch.setattr(config, 'settings', replace(config.settings, data_backend='db'))
        monkeypatch.setattr(records, 'note_used', lambda a, b: observed.append((a, b)))
        from app.core.constants import REJECTION_REASON_LABELS
        code = next(k for k in REJECTION_REASON_LABELS if k not in ('slot_unavailable', 'room_unavailable'))
        conn.execute(text('UPDATE memory_rules SET reason_code=:code WHERE id=:id'), dict(code=code, id=rid))
        def capture(conn, cursor, statement, params, context, many):
            sql_params.append(repr(params))
        event.listen(conn, 'before_cursor_execute', capture)
        try:
            records.supplied(dict(org_id=seed.ORG, teacher_id=seed.TEACHER),
                             [dict(kind='tone', content=tone), dict(kind='rule', content=rule)])
        finally:
            event.remove(conn, 'before_cursor_execute', capture)
        assert observed == [([mid], [rid])]
        assert sql_params and all(tone not in p and rule not in p for p in sql_params)
