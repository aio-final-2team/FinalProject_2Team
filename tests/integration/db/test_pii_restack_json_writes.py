"""[TEST] 새 카드 명령·이력 참조·가상 메모도 저장 보호와 기존 동작을 유지해요."""
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import text

from app.core.pii_fields import codec_row, patch_json, read_value, split_event_detail
from app.mock import seed
from app.modules.cards import commands
from app.modules.orchestration import entry
from app.modules.requests.agent_stub import new_card
from app.modules.requests.events import record
from db.seeds.care_notes import seed_care_notes


def test_legacy_note_commands_keep_metadata_sealed(seeded_db):
    with seeded_db.begin() as conn:
        note = conn.execute(text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
            VALUES (:org,:room,'2026-12-21',:author) RETURNING *"""),
            dict(org=seed.ORG, room=seed.CLASS_STAR, author=seed.TEACHER)).mappings().one()
        commands.create_legacy_note_batch(conn, note['org_id'], note['id'], note['author_id'], None)
        commands.requeue_legacy_note_batch(conn, note['id'], '[TEST] 재전달 표지')
        metadata = commands.start_legacy_note_batch(conn, note['org_id'], note['id'], note['created_at'])
        assert metadata['queue_wait_ms'] >= 0 and metadata['draft_trigger'] == '[TEST] 재전달 표지'
        commands.merge_legacy_note_batch(conn, note['id'], {'validation_result': '[TEST] 검사 표지'}, org_id=note['org_id'])
        raw = conn.scalar(text("SELECT draft FROM cards WHERE subject_type='daily_note_batch' AND subject_id=:id"), note)
        assert '[TEST]' not in str(raw)
        draft = read_value(raw, 'cards.draft')
        assert draft['validation_result'] == '[TEST] 검사 표지' and draft['draft_started_at']


def test_reopened_reply_and_expired_hold_return_plain_draft(seeded_db):
    with seeded_db.begin() as conn:
        req = conn.execute(text("SELECT * FROM requests WHERE type='inquiry' LIMIT 1")).mappings().one()
        card = new_card(conn, req, 'reply_draft', None, {'text': '[TEST] 기존 회신'})
        commands.mark_legacy_law_unchecked(conn, card)
        reopened = commands.reopen_legacy_reply(conn, req['org_id'], req['id'])
        assert reopened['draft'] == {'text': '', 'previous_text': '[TEST] 기존 회신', 'law_unchecked': True}
        conn.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE-1 WHERE id=:id"), card)
        resumed = commands.resume_expired_hold(conn, reopened)
        assert resumed['status'] == 'pending' and resumed['draft'] == reopened['draft']
        assert commands.resume_expired_hold(conn, resumed) is None
        assert '[TEST]' not in str(conn.scalar(text('SELECT draft FROM cards WHERE id=:id'), card))


def test_new_event_references_and_scope_notice_remain_usable(seeded_db):
    with seeded_db.begin() as conn:
        req = codec_row(conn.execute(text("SELECT * FROM requests WHERE type='inquiry' LIMIT 1")).mappings().one(), 'requests', decrypting=True)
        result = SimpleNamespace(holds=[SimpleNamespace(code='H7', evidence=['payment'])])
        notices = {'payment': '[TEST] 보호자 안내'}
        assert entry._scope_notice(conn, req, result, notices) == 'payment'
        assert entry._scope_notice(conn, req, result, notices) is None
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id AND sender_type='agent'"), req) == 1
        dispatch = uuid4()
        record(conn, req, 'agent_requeued', dispatch_id=str(dispatch), attempt=3)
        assert entry._first_requeue_attempt(conn, dict(org_id=req['org_id'], id=dispatch)) == 3
        refs = dict(shared_check=str(uuid4()), event_incident=str(uuid4()), event_version=2,
                    event_dispatch=str(dispatch), event_attempt=3, pending_check=str(uuid4()))
        assert split_event_detail(refs) == (refs, {})
        public, private = split_event_detail(dict.fromkeys(refs, '[TEST] 잘못된 ID'))
        assert not public and set(private) == set(refs)
        public, private = split_event_detail({'scope_notice_kind': '[TEST] 자유 글'})
        assert public == {} and private


def test_care_seed_restores_only_missing_category(seeded_db):
    with seeded_db.begin() as conn:
        seed_care_notes(conn)
        rows = [codec_row(r, 'memories', decrypting=True) for r in conn.execute(text("SELECT * FROM memories WHERE kind='care_note'")).mappings()]
        selected = next(r for r in rows if r['structured'].get('category'))
        patch_json(conn, 'memories.structured', 'id=:id', selected, lambda _: {'category': ''})
        seed_care_notes(conn)
        restored = read_value(conn.scalar(text('SELECT structured FROM memories WHERE id=:id'), selected), 'memories.structured')
        assert restored['category'] == selected['structured']['category']
        before = conn.execute(text('SELECT content,structured FROM memories ORDER BY id')).all()
        seed_care_notes(conn)
        assert conn.execute(text('SELECT content,structured FROM memories ORDER BY id')).all() == before


def test_compare_notice_changes_seal_content(seeded_db):
    from pathlib import Path
    from agents.compare.runner import _notice

    from db.seeds.documents import seed_documents
    with seeded_db.begin() as conn:
        seed_documents(conn)
    fixtures = SimpleNamespace(ROOT=Path(__file__).resolve().parents[3])
    shifted = _notice(seeded_db, fixtures, True)
    assert shifted['chunks']
    with seeded_db.connect() as conn:
        contents = list(conn.scalars(text('SELECT content FROM document_chunks WHERE id=ANY(:ids)'),
                                     {'ids': shifted['chunks']}))
        assert all(value.startswith('enc:v1:') for value in contents)
        assert any('2026-12-11' in read_value(value, 'document_chunks.content') for value in contents)
    restored = _notice(seeded_db, fixtures, False)
    assert restored['chunks'] == shifted['chunks']
