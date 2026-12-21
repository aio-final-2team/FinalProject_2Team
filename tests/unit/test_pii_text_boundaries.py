"""명시한 codec 경계·공개 경로·페이지 변환 계약을 확인해요."""

import json
from types import SimpleNamespace

import pytest

from app.core.pii_fields import PiiField, codec_row, decode_value, field_spec, index_value, json_value, pii_text


def test_codec_row_recomputes_indexes():
    row = {'phone': '01000000001', 'phone_index': 'stale', 'kakao_id': 'Case ID'}
    assert codec_row({'id': 1}, 'agent_dispatch') == {'id': 1}
    stored = codec_row(row, 'accounts')
    assert stored['phone_index'] == index_value(row['phone'], 'accounts.phone')
    assert stored['kakao_id_index'] == index_value(row['kakao_id'], 'accounts.kakao_id')
    assert codec_row(stored, 'accounts', decrypting=True)['phone'] == row['phone']
    assert codec_row({'phone': None}, 'accounts')['phone_index'] is None
    with pytest.raises(KeyError):
        field_spec('unknown.column')


@pytest.mark.parametrize('path', ['!', '!a..b', '!__pii__', '!a.__pii__'])
def test_invalid_public_paths_fail(path):
    spec = PiiField('test', 'json', 'json', json_keys=('*', path))
    with pytest.raises(ValueError):
        json_value({}, spec)


def test_dictionary_star_is_not_list_wildcard():
    spec = PiiField('test', 'json', 'json', json_keys=('*', '!items.*.child_id'))
    original = {'items': {'*': {'child_id': '[TEST] private'}}}
    stored = json_value(original, spec)
    assert '[TEST] private' not in json.dumps(stored)
    assert json_value(stored, spec, decrypting=True) == original


def test_sql_codec_rejects_ambiguous_reads_and_unprotected_defaults():
    with pytest.raises(ValueError):
        pii_text('SELECT body', reads=('requests.body', 'request_messages.body'))
    with pytest.raises(ValueError):
        pii_text('SELECT :empty', defaults={'empty': ''})
    assert decode_value(codec_row({'body': '[TEST]'}, 'requests')['body'], 'requests.body') == '[TEST]'


def test_page_decodes_only_returned_rows(monkeypatch):
    from app.modules.orchestration import review_actions as review

    monkeypatch.setattr(review, 'visible', lambda user, rooms, row: row['visible'])
    monkeypatch.setattr(review, 'active', lambda row: not row['stale'])
    monkeypatch.setattr(review, 'view', lambda user, row: row)
    rows = [dict(id=i, visible=i != 0, stale=i == 1, kind='x', classroom_id=1) for i in range(6)]
    seen = []

    def read(row):
        seen.append(row['id'])
        return row

    result = review.page_of(SimpleNamespace(), [1], rows, 'x', 1, 2, 1, read=read)
    assert result['total'] == 4 and seen == [3]


@pytest.mark.parametrize(('value', 'expected'), [
    ('Hello, world!_+=1@#$%^&*()[]{};:\"<>?/\\|~`', 'Helloworld1'),
    ('「한글」、영문。', '한글영문'),
    ('😀웃어요🎉', '웃어요'),
    ('가\u00a0나\u3000다\t라\n마', '가나다라마'),
    ('한글English0123', '한글English0123'),
    ('', ''),
])
def test_memory_normalization_uses_unicode_categories(value, expected):
    from app.modules.memories.memories import _normalized_content
    assert _normalized_content(value) == expected


def test_equivalent_memory_sentences_share_normalized_value():
    from app.modules.memories.memories import _normalized_content
    assert _normalized_content('「밥」을 잘 먹어요! 😀') == _normalized_content('밥을\t잘\n먹어요。')
