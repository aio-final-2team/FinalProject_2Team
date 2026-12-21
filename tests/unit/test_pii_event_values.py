"""일반 이력의 허용 목록·AAD·엄격한 상세 복원을 확인해요."""

import json
from uuid import uuid4

import pytest

from app.core.field_crypto import encrypt
from app.core.pii_fields import event_params, read_event_detail, split_event_detail


@pytest.mark.parametrize('detail', [
    {'pickup_snapshot': {'pickup_name': '[TEST] 홍길동', 'pickup_relation': '이모'}},
    {'new_key': {'new_nested': ['[TEST] 새 내용', 42, None, True]}},
    {'reason_text': '[TEST] 반려', 'reason': '[TEST] 정정', 'instruction': '[TEST] 재배정'},
    {'flags': {'reason': '[TEST] 사유'}, 'review_result': {'id': str(uuid4()), 'action': 'release'}},
    {'queue_wait_ms': 100, 'attempt': 2, 'requeued_at': '2026-12-17T12:00:00+00:00'},
    {'document_id': str(uuid4()), 'message': '[TEST] 오류', 'conflicts': [{'text': '[TEST] 충돌'}]},
    {'request_id': '[TEST] 이름', 'code': '[TEST] 비공개', 'version': {'text': '[TEST] 비공개'}},
    {'message_id': '123', 'card_version': 2, 'review_action': 'recheck', 'withdrawn': True},
    {},
])
def test_event_details_round_trip_without_plaintext(detail):
    public, private = split_event_detail(detail)
    params = event_params({'detail': json.dumps(detail), 'other': 7})
    assert json.loads(params['detail']) == public
    assert params['other'] == 7 and params['secure_detail'].startswith('enc:v1:')
    assert '[TEST]' not in params['detail'] and '[TEST]' not in params['secure_detail']
    assert read_event_detail({'detail': public, 'secure_detail': params['secure_detail']}) == detail
    assert public.keys() | private.keys() == detail.keys()


def test_private_plaintext_and_wrong_aad_fail():
    with pytest.raises(ValueError):
        read_event_detail({'detail': {'reason': '[TEST] 원문'}, 'secure_detail': None})
    with pytest.raises(Exception):
        read_event_detail({'detail': {}, 'secure_detail': encrypt('{}', field='requests.body')})
    with pytest.raises(ValueError):
        read_event_detail({'detail': {}, 'secure_detail': '[TEST] 평문'})
    with pytest.raises(ValueError):
        read_event_detail({'detail': {'version': 1}, 'secure_detail': encrypt('{"version": 2}', field='events.secure_detail')})


def test_id_only_events_and_absent_outer_event():
    assert read_event_detail(None) is None
    assert read_event_detail({'detail': {'request_id': str(uuid4())}, 'secure_detail': None})['request_id']
    with pytest.raises(ValueError):
        split_event_detail(['[TEST] 잘못된 입력'])
