"""성능 시험의 고정 문의 카드를 초기 자료로 준비해요."""

from sqlalchemy import text


def seed_inquiry_cards(connection, teacher):
    connection.execute(text("""INSERT INTO cards(id,org_id,request_id,kind,status,assignee_id,draft,due_at,created_at,updated_at)
        SELECT md5('pii-perf:'||id::text)::uuid,org_id,id,'reply_draft','pending',:teacher,
          '{"body":"[TEST] 성능 시험 초안"}'::jsonb,'2026-12-18T09:00:00+09:00',
          '2026-12-15T09:00:00+09:00','2026-12-15T09:00:00+09:00'
        FROM requests WHERE type='inquiry'"""), {"teacher": teacher})
