"""[TEST] Persisted output, recoverability, and exact input literal checks."""
import json
from dataclasses import replace
from uuid import uuid4

import pytest
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from tests.integration.db.test_daily_note_graph_writer import echo_writer, graph_models as graph_models, teacher as teacher
from tests.integration.db.test_daily_notes_runner import BASE, draft, notes
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_cards import auth
from agents.graphs import answer as writing
from app.core import config, users
from app.mock import seed
from app.modules.documents import answer, reply_service as reply
from app.modules.requests import commands, agent_stub, supervisor


@pytest.mark.parametrize('design', ['legacy', 'a'])
@pytest.mark.parametrize('literal', ['○○', '⟪'])
@pytest.mark.parametrize('other_names', [False, True])
def test_note_keeps_teacher_literal_in_saved_output(db_client, seeded_db, monkeypatch, teacher, graph_models, design, literal, other_names):
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design=design))
    monkeypatch.delenv('NOTE_GATHER', raising=False)
    graph_models(echo_writer, lambda _: dict(checks=[]))
    memo = f'[TEST] {literal} 표시를 그렸어요.' + (' 노을과 바다가 놀았어요.' if other_names else '')
    response = draft(db_client, teacher, supplies='', child_memos=[dict(child_id=str(seed.CHILD), memo=memo)])
    assert response.status_code == 202, response.text
    target = next(n for n in notes(db_client, teacher) if n['child_id'] == str(seed.CHILD))
    with seeded_db.connect() as conn:
        stored = conn.execute(pii_json('SELECT content,ai_original,open_checks FROM daily_notes WHERE id=:id', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')), dict(id=target['id'])).one()
    print('[TEST] literal-note', design, literal, target['status'], stored)
    assert not any(c['kind'] == 'draft_failed' for c in target['open_checks']), target
    assert memo in str(stored.content) and memo in str(stored.ai_original), stored


@pytest.mark.parametrize('design', ['legacy', 'a'])
@pytest.mark.parametrize('literal', ['○○', '⟪'])
@pytest.mark.parametrize('other_names', [False, True])
def test_reply_keeps_teacher_literal_in_saved_output(db_client, seeded_db, monkeypatch, design, literal, other_names):
    content = f'[TEST] {EVENT}에서 {literal} 표시를 그렸어요.' + (' 노을과 바다가 놀았어요.' if other_names else '')
    upload(content)
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            seen.append((self.role, data))
            if self.role == 'SUPERVISOR':
                return dict(risk_level='normal', intent='ask', out_of_scope_kind=None)
            if self.role == 'CHECKER':
                return dict(passed=True, issues=[])
            source = data['chunks'][0]
            value = source['content']
            return dict(text=value, evidence=[dict(chunk_id=source['chunk_id'], quote=source['content'])])

    monkeypatch.setenv('ANSWER_GATHER', 'fixed')
    monkeypatch.setenv('ANSWER_WRITER', 'graph')
    monkeypatch.setenv('LLM_MODEL_SUPERVISOR', '[TEST]')
    monkeypatch.setattr(writing, 'OpenAIModel', Model)
    monkeypatch.setattr(supervisor, 'OpenAIModel', Model)
    monkeypatch.setattr(reply._Model, 'json', lambda self, system, user: Model(self.role).json(system, user))
    monkeypatch.setattr(answer, 'references', lambda req, **_: {})
    monkeypatch.setattr(agent_stub, 'prefetch_public', lambda *a, **kw: {})
    with seeded_db.begin() as conn:
        if design == 'a':
            rid = start(conn, body=f'[TEST] {EVENT} 활동은 어땠나요?')
        else:
            req, _ = commands.intake(conn, users.get_user(seed.PARENT), type='inquiry', child_id=seed.CHILD,
                body=f'[TEST] {EVENT} 활동은 어땠나요?', client_request_id=str(uuid4()), trace_id='[TEST]', design='legacy')
            rid = req['id']
    if design == 'a':
        [result] = run(seeded_db, rid)
    else:
        agent_stub.run_request(rid)
    with seeded_db.connect() as conn:
        card = conn.execute(pii_json("SELECT * FROM cards WHERE request_id=:rid AND kind='reply_draft'", reads=('cards.draft', 'cards.check_result')), dict(rid=rid)).mappings().one()
    assert seen and all('노을' not in str(data) and '바다' not in str(data) for _, data in seen)
    assert card['draft']['text'] == content
    assert card['check_result']['passed'], card
    with seeded_db.connect() as conn:
        quote = conn.scalar(pii_text('SELECT quote FROM card_evidence WHERE card_id=:id', reads=('card_evidence.quote',)), dict(id=card['id']))
        assert quote == content
        assert not [m for m in commands.messages(conn, seed.ORG, rid) if m['sender_role'] == 'teacher']
    approved = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
        json=dict(version=card['version'], decision='approve'))
    assert approved.status_code == 200, approved.text
    with seeded_db.connect() as conn:
        outgoing = [m['body'] for m in commands.messages(conn, seed.ORG, rid) if m['sender_role'] == 'teacher']
    assert outgoing == [content]
