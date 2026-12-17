"""업무 JSON의 연결 ID·열린 내용·자료형과 strict 경계를 확인해요."""

import json

import pytest
from cryptography.exceptions import InvalidTag

from app.core.pii_fields import FIELDS, decode_value, encode_value, pii_json

JSON_FIELDS = [f for f in FIELDS if f.kind == 'json' and f.table != 'checkpoints']


@pytest.mark.parametrize('spec', JSON_FIELDS, ids=lambda f: f.name)
def test_new_content_keys_and_nested_types_are_protected(spec):
    value = {'[TEST] 새 개인정보 키': {'memo': '[TEST] 약 3ml', 'when': 3, 'ok': False, 'empty': None},
             'future_key': ['[TEST] 할머니 인계', 3.5, {}, []]}
    stored = encode_value(value, spec)
    assert '[TEST]' not in json.dumps(stored, ensure_ascii=False)
    assert decode_value(stored, spec) == value
    with pytest.raises((ValueError, InvalidTag)):
        decode_value(stored, JSON_FIELDS[(JSON_FIELDS.index(spec)+1) % len(JSON_FIELDS)])
    with pytest.raises(ValueError):
        decode_value(value, spec)


def test_public_connections_survive_and_array_shape_stays():
    value = [{'child_id': '00000000-0000-0000-0000-000000000001', 'memo': '[TEST] 복약'}]
    stored = encode_value(value, 'daily_note_inputs.child_memos')
    assert stored[0]['child_id'] == '00000000-0000-0000-0000-000000000001'
    assert len(stored) == 1 and '[TEST]' not in str(stored)
    assert decode_value(stored, 'daily_note_inputs.child_memos') == value
    for field in ('daily_notes.open_checks', 'event_checks.conflicts', 'class_missed_reads.summary'):
        assert encode_value([], field) == []
        assert encode_value(None, field) is None
        assert decode_value(None, field) is None
    summary = ['[TEST] 하나', '[TEST] 둘', '[TEST] 셋']
    sealed = encode_value(summary, 'class_missed_reads.summary')
    assert len(sealed) == 3 and decode_value(sealed, 'class_missed_reads.summary') == summary


def test_json_sql_codec_handles_dict_and_serialized_inputs():
    query = pii_json('SELECT CAST(:value AS jsonb) AS draft', reads=('cards.draft',), writes={'value': 'cards.draft'})
    kind = query.element._bindparams['value'].type
    stored = kind.process_bind_param(json.dumps({'text': '[TEST] 새 문안'}), None)
    assert '[TEST]' not in stored
    assert kind.process_result_value(json.loads(stored), None) == {'text': '[TEST] 새 문안'}


def test_id_named_keys_cannot_expose_arbitrary_content():
    value = {'request_id': '[TEST] 이름', 'evidence_ids': ['[TEST] 약'], 'child_id': {'nested': '[TEST] 보호자'}}
    stored = encode_value(value, 'cards.draft')
    assert '[TEST]' not in str(stored)
    assert decode_value(stored, 'cards.draft') == value


def test_hold_evidence_keeps_only_valid_scalar_and_nested_ids():
    link = '00000000-0000-0000-0000-000000000001'
    value = [17, link, '[TEST] 보류 근거', {'chunk_id':4,'quote':'[TEST] 문장'}]
    stored = encode_value(value, 'agent_holds.evidence')
    assert stored[:2] == value[:2] and stored[3]['chunk_id'] == 4
    assert '[TEST]' not in str(stored)
    assert decode_value(stored, 'agent_holds.evidence') == value


def test_fixed_field_snapshot_stays_strict_without_current_registry(monkeypatch):
    from app.core import pii_fields
    spec = next(f for f in JSON_FIELDS if f.name == 'cards.draft')
    monkeypatch.setattr(pii_fields, 'FIELDS', ())
    value = {'request_id':'[TEST] 사적인 값', 'future_key':'[TEST] 새 내용'}
    stored = encode_value(value,spec)
    assert '[TEST]' not in str(stored)
    assert decode_value(stored,spec) == value


def test_phone_number_strings_do_not_pass_as_public_connection_ids():
    value = {'request_id':'01012345678', 'evidence_ids':['01012345678'], 'text':'본문'}
    stored = encode_value(value,'cards.draft')
    assert '01012345678' not in str(stored)
    assert decode_value(stored,'cards.draft') == value
