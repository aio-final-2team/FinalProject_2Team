"""E2b 메모리 판정·병합 가드·추론 트랜잭션 경계를 확인해요."""
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import pytest

from app.core.pii_fields import patch_json
from app.maintenance.after_restore import _jsonb_equal
from app.modules.documents import embedding, search


@pytest.mark.parametrize('left,right,equal', [
    ({'b': [1, {'x': True}], 'a': 1}, {'a': 1.0, 'b': [1.0, {'x': True}]}, True),
    (True, 1, False), (False, 0.0, False), ([True], [1], False),
    ({'x': False}, {'x': 0}, False), ([], {}, False), (None, None, True),
    ([1, 2], [2, 1], False), ({'a': 1}, {'b': 1}, False),
])
def test_jsonb_semantics(left, right, equal):
    assert _jsonb_equal(left, right) is equal


@pytest.mark.parametrize('value', [None, [], 'text', 1])
def test_patch_rejects_non_objects_before_writing(value):
    class Connection:
        def execute(self, query, params):
            assert 'ORDER BY id FOR UPDATE' in str(query)
            return SimpleNamespace(all=lambda: [(1, value)])
    with pytest.raises(ValueError, match='JSON 객체'):
        patch_json(Connection(), 'cards.draft', 'id=:id', {'id': 1}, {'a': 2})


def test_search_infers_after_roster_transaction_closes(monkeypatch):
    state = {'open': False}
    @contextmanager
    def transaction():
        state['open'] = True
        try:
            yield object()
        finally:
            state['open'] = False
    def embed(values):
        assert not state['open'] and values == ['masked']
        return [[1.0]+[0.0]*1023]
    monkeypatch.setattr(search, 'transaction', transaction)
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    monkeypatch.setattr(embedding, 'masked', lambda *args: 'masked')
    monkeypatch.setattr(embedding, 'embed', embed)
    monkeypatch.setattr(search, 'active_chunks', lambda *args, **kwargs: [])
    user = SimpleNamespace(org_id='org', role='teacher')
    assert search.search_documents(user, 'org', 'notice', '식단', on_date=date(2026, 12, 21)) == {'chunks': []}


def test_confirmed_null_summary_keeps_sql_null_behavior():
    from app.modules.consultations.notes import confirmed_summaries
    class Connection:
        def scalars(self, *args):
            return SimpleNamespace(all=lambda: [None, {}, {'summary': '요약'}])
    assert confirmed_summaries(Connection(), 'org', 'teacher', []) == [None, None, '요약']
