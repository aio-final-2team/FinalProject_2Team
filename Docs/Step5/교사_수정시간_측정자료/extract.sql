-- [TEST] 입력 ID와 기관 ID로 이번 가상 반 실행 한 건만 한정한다.
SELECT n.*, i.classroom_id,
       coalesce((SELECT e.created_at FROM events e WHERE e.daily_note_id=n.id
                 AND e.action='daily_note_drafted' ORDER BY e.id DESC LIMIT 1), n.created_at) AS drafted_at,
       (SELECT count(*) FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_edited') AS edit_events,
       (SELECT min(e.created_at) FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_edited') AS first_edited_at,
       (SELECT max(e.created_at) FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_edited') AS last_edited_at,
       (SELECT count(*) FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_confirmed') AS confirm_events,
       (SELECT count(*) FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_sent') AS send_events,
       (SELECT count(*) FROM events e WHERE e.daily_note_id=n.id AND e.detail ? 'edit') AS native_edit_metrics_events
FROM daily_notes n JOIN daily_note_inputs i ON (i.org_id,i.id)=(n.org_id,n.input_id)
WHERE n.input_id=:input AND n.org_id=:org ORDER BY n.child_id;
