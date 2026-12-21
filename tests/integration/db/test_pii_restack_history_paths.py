"""[TEST] 새 발송판 복사본과 정정 후보를 저장 경계와 이전 왕복에서 보호해요."""
import json
from datetime import UTC, datetime

from alembic import command
from sqlalchemy import text
import pytest

from app.core.pii_fields import pii_text, read_value
from app.mock import seed
from app.modules.daily_notes import audit

MARKER = '[TEST] 새 발송판-가온이 비공개 활동'


def test_sent_copy_and_revision_round_trip(seeded_db, alembic_config):
    from db.seeds.history import seed_history
    with seeded_db.begin() as conn:
        seed_history(conn, write_media=False)
        note = dict(conn.execute(text('SELECT * FROM daily_notes LIMIT 1')).mappings().one())
        note['version'] += 100
        note['content'] = {'items': [dict(key='day', label='오늘', value=MARKER, source={'type': 'teacher_input'})]}
        audit.record_sent_version(conn, note, datetime.now(UTC))
        saved = conn.scalar(text('SELECT content FROM daily_note_sent_versions WHERE note_id=:id AND version=:version'), note)
        assert MARKER not in json.dumps(saved, ensure_ascii=False)
        assert read_value(saved, 'daily_note_sent_versions.content') == note['content']
        dispatch = conn.execute(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,
            source_kind,source_id,classroom_id,trace_id)
            VALUES (:org,gen_random_uuid(),1,1,'event_check','schedule','event_check','test',:room,'[TEST]') RETURNING *"""),
            dict(org=seed.ORG, room=seed.CLASS_STAR)).mappings().one()
        review = conn.scalar(text("""INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,role,kind,purpose)
            VALUES (:org_id,:id,:incident_id,1,1,:classroom_id,'schedule','director_report','test') RETURNING id"""), dispatch)
        conn.execute(pii_text('INSERT INTO daily_note_revisions(review_id,org_id,note_id,version,activities) VALUES (:review,:org,:note,1,:activity)',
            writes={'activity': 'daily_note_revisions.activities'}), dict(review=review, org=seed.ORG, note=note['id'], activity=MARKER))
        raw = conn.scalar(text('SELECT activities FROM daily_note_revisions WHERE review_id=:id'), dict(id=review))
        assert MARKER not in raw and read_value(raw, 'daily_note_revisions.activities') == MARKER
    command.downgrade(alembic_config, '0053')
    with seeded_db.connect() as conn:
        assert conn.scalar(text('SELECT content FROM daily_note_sent_versions WHERE note_id=:id AND version=:version'), note) == note['content']
        assert conn.scalar(text('SELECT activities FROM daily_note_revisions WHERE review_id=:id'), dict(id=review)) == MARKER
    command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        for table, col in [('daily_note_sent_versions', 'content'), ('daily_note_revisions', 'activities')]:
            values = list(conn.scalars(text(f'SELECT {col} FROM {table}')))
            assert values and MARKER not in json.dumps(values, ensure_ascii=False)
            for value in values:
                read_value(value, f'{table}.{col}')


def test_text_consultation_copy_is_protected_and_summary_is_original(seeded_db, alembic_config):
    from types import SimpleNamespace
    from uuid import uuid4
    from app.modules.consultations import preparation
    with seeded_db.begin() as conn:
        dispatch = conn.scalar(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,
            source_kind,source_id,classroom_id,trace_id)
            VALUES (:org,gen_random_uuid(),1,1,'event_check','schedule','event_check','test',:room,'[TEST]') RETURNING id"""),
            dict(org=seed.ORG, room=seed.CLASS_STAR))
        scope = SimpleNamespace(teacher_id=seed.TEACHER)
        event = SimpleNamespace(source_id=uuid4(), org_id=seed.ORG, scope=scope)
        draft = dict(transcript=MARKER, content=dict(summary=MARKER))
        for invalid in (dict(draft, transcript=" "), dict(draft, transcript=None), dict(draft, content=[])):
            with pytest.raises(ValueError, match="대본"):
                preparation.save_text(conn, event, dispatch, invalid)
        preparation.save_text(conn, event, dispatch, draft)
        raw = conn.execute(text('SELECT content,ai_original FROM consultation_notes WHERE id=:id'), dict(id=event.source_id)).one()
        assert MARKER not in json.dumps(list(raw), ensure_ascii=False)
        assert read_value(raw.ai_original, 'consultation_notes.ai_original') == draft
        summary = preparation.text_summary(conn, seed.ORG, scope, event.source_id)
        assert summary == dict(status='draft', content=draft['content'])
    command.downgrade(alembic_config, '0053')
    with seeded_db.begin() as conn:
        from sqlalchemy.exc import IntegrityError
        original = conn.execute(text('SELECT content,ai_original FROM consultation_notes WHERE id=:id'), dict(id=event.source_id)).one()
        assert original.content == draft['content'] and original.ai_original == draft
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(text("UPDATE consultation_notes SET ai_original=jsonb_set(ai_original,'{transcript}','\" \"') WHERE id=:id"), dict(id=event.source_id))
    command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        raw = conn.scalar(text('SELECT ai_original FROM consultation_notes WHERE id=:id'), dict(id=event.source_id))
        assert MARKER not in json.dumps(raw, ensure_ascii=False)
        assert read_value(raw, 'consultation_notes.ai_original') == draft


def test_edit_average_preserves_postgres_numeric_rounding(seeded_db):
    from app.core import users
    from app.core.pii_fields import event_write
    from app.modules.audit.insights import edit_insights
    with seeded_db.begin() as conn:
        for ratio in (0.1, 0.2):
            event_write(conn, """INSERT INTO events(org_id,actor_type,actor_id,action,detail,secure_detail)
                VALUES (:org,'user',:actor,'sent',CAST(:detail AS jsonb),:secure_detail)""",
                dict(org=seed.ORG, actor=seed.TEACHER,
                     detail=dict(feature='reply', edit=dict(unchanged=False, edit_distance=1, edit_ratio=ratio))))
        expected = float(conn.scalar(text('SELECT avg(n) FROM (VALUES (0.1::numeric),(0.2::numeric)) x(n)')))
    item, = edit_insights(users.get_user(seed.DIRECTOR)).items
    assert item.avg_edit_ratio == expected == 0.15
    assert item.avg_edit_distance == 1.0 and item.count == 2
