"""검색 가림의 원 범위와 원문 보존·필수 범위를 확인해요."""

from contextlib import nullcontext

import pytest

from app.core.field_crypto import encrypt
from app.modules.documents import embedding, search


class Connection:
    def scalars(self, query, params):
        assert params == {'org': 'org'}
        field = ('accounts' if 'FROM accounts' in str(query) else
                 'users' if 'FROM users' in str(query) else 'children')
        return [encrypt({'accounts': '계정이름', 'users': '교사이름', 'children': '아이이름'}[field], field=f'{field}.display_name')]


def test_masks_all_roster_sources_without_changing_caller_text():
    raw = '아이이름은 교사이름과 계정이름에게 010-0000-4321 a@example.com'
    result = embedding.masked(Connection(), 'org', raw)
    assert result == '○○은 ○○과 ○○에게 [전화번호] [이메일]'
    assert '아이이름' in raw


def test_query_vector_requires_scope_and_uses_same_mask(monkeypatch):
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    seen = []
    monkeypatch.setattr(embedding, 'embed', lambda values: seen.extend(values) or [[1.0]+[0.0]*1023])
    with pytest.raises(ValueError):
        search.query_vector('아이이름')
    assert search.query_vector('아이이름', connection=Connection(), org_id='org').startswith('[1.0,')
    assert seen == ['○○']


def test_saved_answer_storage_mask_keeps_existing_child_only_contract(monkeypatch):
    from app.modules.memories import saved_answers
    class Children:
        def scalars(self, *args):
            return [encrypt('아이이름', field='children.display_name')]
    monkeypatch.setattr(saved_answers, 'transaction', lambda: nullcontext(Children()))
    assert saved_answers.masked('org', '아이이름과 교사이름 010-0000-4321') == '○○과 교사이름 [전화번호]'


def test_extra_saved_answer_seed_rebuilds_supplied_vector_from_masked_text(monkeypatch):
    import json
    from tools.eval_compare.seed_extra import insert_rows
    class Store(Connection):
        def execute(self, query, params):
            self.written = json.loads(params['data'])
    connection = Store()
    seen = []
    monkeypatch.setattr(embedding, 'embed', lambda values: seen.extend(values) or [[1.0]+[0.0]*1023])
    insert_rows(connection, {'saved_answers': [{'org_id': 'org', 'question': '아이이름 010-0000-4321', 'answer': '[TEST]',
                                              'question_embedding': '[99]'}]})
    assert seen == ['○○ [전화번호]']
    assert connection.written['question'].startswith('enc:v1:')
    assert len(json.loads(connection.written['question_embedding'])) == 1024
