"""[TEST] 원래 표시는 보존하고 새 손상만 사람 확인으로 넘겨요."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.guardrails.child_names import NameModel
from agents.llm import ModelError


@pytest.mark.parametrize('suffix', ['가방', '과자', '이름', '와플', '과', '와', '는'])
def test_restore_puts_back_the_name_and_keeps_the_following_text(suffix):
    """[TEST] 되돌리기는 이름만 바꿔요. 뒤에 붙은 글자는 낱말이든 조사든 손대지 않아요(인용 원문 대조를 지켜요)."""
    original = dict(body='[TEST] 노을에게 물었어요.', chunk_id='노을')
    before = deepcopy(original)

    def respond(system, user):
        data = json.loads(user)
        assert '노을' not in data['body'] and data['chunk_id'] == '노을'
        token = data['body'].split()[1].split('에게')[0]
        return dict(text=token + suffix + ' 놀아요.', quote=token + suffix, chunk_id='노을')

    result = NameModel(SimpleNamespace(json=respond), ['노을']).json('[TEST]', json.dumps(original))
    assert result == dict(text='노을' + suffix + ' 놀아요.', quote='노을' + suffix, chunk_id='노을')
    assert original == before


@pytest.mark.parametrize('literal', ['○○', '⟪', '⟫', '아이0', '아이999'])
def test_input_allowance_rejects_extra_markers_in_a_returned_string(literal):
    model = NameModel(SimpleNamespace(json=lambda *a: dict(text=literal + literal, nested=[literal])), ['노을'])
    with pytest.raises(ModelError, match='자리표'):
        model.json('[TEST]', json.dumps(dict(body=literal + ' 노을에게')))


def test_unmasked_call_preserves_original_arguments_and_result_identity():
    user = '{"body": "[TEST] ○○ ⟪ 아이0"}'
    response = dict(text='○○ ○○ ⟪ 아이123')
    calls = []
    raw = SimpleNamespace(json=lambda *args: calls.append(args) or response)
    assert NameModel(raw, ['노을']).json('[TEST]', user) is response
    assert calls == [('[TEST]', user)]


def test_system_literals_and_numbers_are_allowed_but_new_numbers_are_rejected():
    raw = SimpleNamespace(json=lambda *a: dict(text='○○ ⟪ ⟫ 아이999'))
    model = NameModel(raw, ['노을'])
    assert model.json('○○ ⟪ ⟫ 아이999', json.dumps(dict(body='노을에게')))['text'] == '○○ ⟪ ⟫ 아이999'
    raw.json = lambda *a: dict(text='아이0')
    with pytest.raises(ModelError, match='자리표'):
        model.json('[TEST] 아이999', json.dumps(dict(body='노을에게')))


def test_original_literal_can_be_copied_to_text_and_its_exact_quote():
    literal = '○○ ⟪ 아이999'
    raw = SimpleNamespace(json=lambda *a: dict(text=literal, evidence=[dict(quote=literal)]))
    result = NameModel(raw, ['노을']).json('[TEST]', json.dumps(dict(body=literal + ' 노을에게')))
    assert result == dict(text=literal, evidence=[dict(quote=literal)])
