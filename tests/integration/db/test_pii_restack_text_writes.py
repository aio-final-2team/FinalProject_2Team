"""[TEST] 개발 기준판에서 분리한 본문 쓰기도 원본 컬럼 codec을 사용해요."""
from sqlalchemy import text

from app.core.field_crypto import decrypt
from app.modules.cards.commands import append_legacy_law
from app.modules.requests.commands import append_scope_notice
from app.modules.requests.agent_stub import new_card


def test_new_text_writers_seal_scope_notice_and_law_quote(seeded_db):
    marker = '[TEST] 재배치 본문 표지'
    with seeded_db.begin() as conn:
        request = conn.execute(text("SELECT * FROM requests WHERE type='inquiry' LIMIT 1")).mappings().one()
        mid = append_scope_notice(conn, request['org_id'], request['id'], marker)
        raw = conn.scalar(text('SELECT body FROM request_messages WHERE id=:id'), {'id': mid})
        assert marker not in raw and decrypt(raw, field='request_messages.body') == marker
        card = new_card(conn, request, 'reply_draft', None, {'text': marker})
        chunk = conn.scalar(text('SELECT id FROM document_chunks WHERE org_id=:org LIMIT 1'), {'org': card['org_id']})
        conn.execute(text('DELETE FROM card_evidence WHERE card_id=:card AND chunk_id=:chunk'), {'card': card['id'], 'chunk': chunk})
        append_legacy_law(conn, card, dict(chunk_id=chunk, score=0.5, quote=marker))
        raw = conn.scalar(text('SELECT quote FROM card_evidence WHERE card_id=:card AND chunk_id=:chunk'),
                          {'card': card['id'], 'chunk': chunk})
        assert marker not in raw and decrypt(raw, field='card_evidence.quote') == marker
        append_legacy_law(conn, card, dict(chunk_id=chunk, score=0.7, quote='[TEST] 중복'))
        assert conn.scalar(text('SELECT count(*) FROM card_evidence WHERE card_id=:card AND chunk_id=:chunk'),
                           {'card': card['id'], 'chunk': chunk}) == 1
