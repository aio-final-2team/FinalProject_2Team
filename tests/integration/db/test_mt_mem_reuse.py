"""[TEST] 승인 답 검색 구간·실패·수정률을 같은 카드 판으로 연결해요."""
import json

from app.core.pii_fields import pii_json, event_query

from app.mock import seed
from app.modules.documents import embedding
from app.modules.memories.saved_answers import find_saved_answer
from tests.integration.db.test_answer_t33 import create_card
from tests.integration.db.test_memory_learning import approve, saved_draft as saved_draft


def request(engine, rid):
    with engine.connect() as c:
        return dict(c.execute(pii_json('SELECT * FROM requests WHERE id=:id', reads=('requests.title', 'requests.body', 'requests.care_detail')), dict(id=rid)).mappings().one())


def test_used_answer_approval_carries_similarity_and_edit(db_client, seeded_db, saved_draft, caplog):
    card, writer = saved_draft
    next_card, _, _ = create_card(db_client, '행사 안내 알려 주세요')
    approve(db_client, next_card)
    assert 'design=legacy read_messages=1' in caplog.text
    assert '행사 안내 알려 주세요' not in caplog.text
    with seeded_db.connect() as c:
        row = c.execute(event_query("SELECT card_id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='saved_answer_approved' AND card_id=:id"),
                        dict(id=next_card['id'])).one()
        assert row.card_id == next_card['id']
        assert row.detail['card_version'] == next_card['version']
        assert row.detail['similarity_band'] == 10 and row.detail['prior_answer_used'] is True
        assert row.detail['edit']['edit_distance'] > 0 and row.detail['edit']['edit_ratio'] > 0
        assert card['draft']['text'] not in str(row.detail)
        assert '행사 안내 알려 주세요' not in str(row.detail)


def test_below_threshold_differs_from_search_failure(db_client, seeded_db, saved_draft, monkeypatch):
    card, _ = saved_draft
    req = request(seeded_db, card['request_id'])
    monkeypatch.setattr(embedding, 'embed', lambda _: [[0.0,1.0]+[0.0]*1022])
    assert find_saved_answer(req) is None
    monkeypatch.setattr(embedding, 'embed', lambda _: (_ for _ in ()).throw(RuntimeError('원문비밀')))
    assert find_saved_answer(req) is None
    with seeded_db.connect() as c:
        details = c.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='saved_answer_selected' ORDER BY id"), dict(id=card['request_id'])).all()
    assert details[-2]['outcome']=='below_threshold' and details[-2]['similarity_band']==0
    assert details[-1]['outcome']=='search_failed' and details[-1]['prior_answer_used'] is False
    assert '원문비밀' not in json.dumps(details, ensure_ascii=False)
    assert str(seed.PARENT) not in json.dumps(details)
