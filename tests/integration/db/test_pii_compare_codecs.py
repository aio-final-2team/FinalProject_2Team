"""비교용 복사본도 원본 AAD로 복원하고 새 관찰은 암호화해요."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from agents.compare import registry
from agents.compare.design_a import events, ports
from app.core.field_crypto import decrypt
from app.core.pii_fields import pii_text
from app.mock import seed
from app.core.schedule import KST


@pytest.fixture(autouse=True)
def comparison_schema(seeded_db):
    try:
        yield
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text('DROP SCHEMA IF EXISTS design_a CASCADE'))


def test_comparison_queries_restore_original_columns(seeded_db):
    with seeded_db.begin() as conn:
        conn.execute(text('DROP SCHEMA IF EXISTS design_a CASCADE'))
        record = conn.scalar(pii_text('''INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:class,:child,:day,:body,:teacher) RETURNING id''', writes={'body': 'daily_records.body'}),
            dict(org=seed.ORG, **{'class': seed.CLASS_STAR}, child=seed.CHILD, teacher=seed.TEACHER,
                 day='2026-12-10', body='[TEST] 관찰 비교'))
    with seeded_db.begin() as conn:
        conn.execute(pii_text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status)
            VALUES (:org,:teacher,NULL,'tone',:tone,'confirmed'),
                   (:org,:teacher,:child,'care_note',:care,'confirmed')""",
            writes={'tone': 'memories.content', 'care': 'memories.content'}),
            dict(org=seed.ORG, teacher=seed.TEACHER, child=seed.CHILD,
                 tone='[TEST] 부드럽게 말해요', care='[TEST] 낮잠 돌봄'))
    events.install(seeded_db)
    scope = registry.Scope(str(seed.ORG), str(seed.CLASS_STAR), str(seed.TEACHER),
                           datetime(2026, 12, 10, 12, tzinfo=KST), None,
                           child_id=str(seed.CHILD), guardian_id=str(seed.PARENT))
    a = ports.Ports(scope, seeded_db, SimpleNamespace(request_types=(), id='[TEST]'), 'inquiry')
    b = registry.Toolbox(scope, seeded_db, SimpleNamespace(request_types=()), None, ())
    for box in (a, b):
        assert any('[TEST] 관찰 비교' in r['content'] for r in box.child_records())
        assert all('enc:v1:' not in r['content'] for r in box.care())
        box.group_inquiries()
    assert any(row['content'] == '[TEST] 부드럽게 말해요' for row in a._tones())
    assert '[TEST] 낮잠 돌봄' in str(a._child_notes(str(seed.CHILD)))
    payload = a.note_payload('[TEST] 물병')
    assert payload['children'][0]['memo'] == '[TEST] 관찰 비교'
    assert all('enc:v1:' not in r['text'] for child in payload['children'] for r in child['requests'])
    assert payload['menu'] is None or not payload['menu']['title'].startswith('enc:v1:')
    with seeded_db.connect() as conn:
        raw = conn.scalar(text('SELECT body FROM design_a.daily_records WHERE id=:id'), dict(id=record))
        assert decrypt(raw, field='daily_records.body') == '[TEST] 관찰 비교'
        row = conn.execute(text('SELECT d.title,c.location FROM design_a.documents d JOIN design_a.document_chunks c '
                                'ON c.document_id=d.id ORDER BY c.id LIMIT 1')).one()
    doc = a._chunks(['notice', 'schedule', 'menu', 'policy', 'public_data'])
    assert doc
    assert all(not r['document_title'].startswith('enc:v1:') for r in doc)
    assert any(r['document_title'] == decrypt(row.title, field='documents.title') and
               r['location'] == decrypt(row.location, field='document_chunks.location') for r in doc)
