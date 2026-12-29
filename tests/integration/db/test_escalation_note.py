"""[TEST] 같은 업무의 원장 보고 말만 교직원 상세에서 읽고 AI·보호자에게는 주지 않아요."""
import json

from sqlalchemy import text

from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.orchestration.interfaces import CardDraft, RoleResult
from app.modules.requests import commands
from tests.integration.db.test_a_reply import run_all, start
from tests.integration.db.test_cards import BASE, auth

NOTE = '[TEST] 보호자에게 답하기 전에 원장님만 비용 예외를 확인해 주세요.'
FIRST, SECOND = '[TEST] 준비물 안내를 확인하고 싶어요.', '[TEST] 등원 시각도 알려 주세요.'
NORMAL = dict(urgency='normal', risk_level='normal', risk_category=None, out_of_scope_kind=None, intent='ask', child_info=None)


def test_report_note_is_scoped_to_its_work_and_absent_from_parent_and_ai(db_client, seeded_db, monkeypatch):
    inputs = []
    class Planner:
        def __init__(self, *parts):
            self.parts = parts
        def json(self, system, user):
            inputs.append(system + user)
            return dict(NORMAL, items=[dict(NORMAL, work_type='inquiry', quote=q) for q in self.parts])
    monkeypatch.setattr(reply, 'draft_answer', lambda event, item, sources: RoleResult(item, cards=(
        CardDraft('reply_draft', 'inquiry', dict(text='[TEST] 확인해서 알려 드릴게요.', evidence=[])),)))
    with seeded_db.begin() as conn:
        rid = start(conn, 'inquiry', FIRST + ' ' + SECOND)
    run_all(seeded_db, rid, Planner(FIRST, SECOND))
    with seeded_db.connect() as conn:
        cards = conn.scalars(text("SELECT r.card_id FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id WHERE d.incident_id=:rid AND r.kind='reply_draft' ORDER BY d.seq"), dict(rid=rid)).all()
    assert len(cards) == 2
    source = db_client.get(f'{BASE}/cards/{cards[0]}', headers=auth(seed.TEACHER)).json()
    result = db_client.post(f'{BASE}/cards/{cards[0]}/decisions', headers=auth(seed.TEACHER),
                           json=dict(version=source['card']['version'], decision='escalate', reason_text=NOTE))
    assert result.status_code == 200, result.text
    report = result.json()['next_card_id']
    shown = db_client.get(f'{BASE}/cards/{report}', headers=auth(seed.DIRECTOR)).json()
    assert shown['escalation_note']['text'] == NOTE
    assert shown['escalation_note']['by']['id'] == str(seed.TEACHER) and shown['escalation_note']['at']
    other = db_client.get(f'{BASE}/cards/{cards[1]}', headers=auth(seed.TEACHER)).json()
    assert other['escalation_note'] is None
    parent = db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT))
    assert NOTE not in parent.text and 'escalation_note' not in parent.json()
    assert NOTE not in json.dumps(shown['card']['draft'], ensure_ascii=False)
    assert NOTE not in json.dumps(shown['evidence'], ensure_ascii=False)
    fresh = '[TEST] 내일 챙길 것도 알려 주세요.'
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, fresh)
    inputs.clear()
    run_all(seeded_db, rid, Planner(fresh))
    assert inputs and all(NOTE not in sent for sent in inputs)
    with seeded_db.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM approvals WHERE card_id=:cid AND reason_text=:note'), dict(cid=cards[0], note=NOTE)) == 1
        assert not conn.scalar(text('SELECT count(*) FROM request_messages WHERE request_id=:rid AND body=:note'), dict(rid=rid, note=NOTE))
