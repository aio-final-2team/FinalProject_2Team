"""[TEST] 원래 표시는 보존하고 새 손상과 복원 이름의 조사만 처리해요."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.guardrails.child_names import NameModel
from agents.llm import ModelError


@pytest.mark.parametrize('name,wrong,right', [
    ('지안', '와', '과'), ('지안', '는', '은'), ('지안', '가', '이'),
    ('지아', '과', '와'), ('지아', '은', '는'), ('지아', '이', '가'),
    ('지안', '를', '을'), ('지아', '을', '를'), ('지안', '로', '으로'),
    ('하늘', '으로', '로'), ('지안', '랑', '이랑'), ('지아', '이랑', '랑'),
    ('지안', '야', '아'), ('지아', '아', '야'),
])
def test_restored_name_corrects_only_attached_particle(name, wrong, right):
    original = dict(body=f'[TEST] {name}에게 물었어요.', chunk_id=name)
    before = deepcopy(original)

    def respond(system, user):
        data = json.loads(user)
        assert name not in data['body']
        assert data['chunk_id'] == name
        token = data['body'].split()[1].split('에게')[0]
        return dict(text=token + wrong + ' 놀아요. 지아과 일반 문장은 그대로.',
                    quote=token + right, chunk_id=name)

    result = NameModel(SimpleNamespace(json=respond), [name]).json('[TEST]', json.dumps(original))
    assert result == dict(text=name + right + ' 놀아요. 지아과 일반 문장은 그대로.',
                          quote=name + right, chunk_id=name)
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
