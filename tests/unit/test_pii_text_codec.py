"""본문 SQL 경계와 열린 JSON의 타입·AAD·평문 거부를 확인해요."""

import json
from datetime import date

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy import create_engine, text

from app.core.field_crypto import decrypt, encrypt
from app.core.pii_fields import PiiField, codec_row, decode_value, encode_value, json_value, pii_text


@pytest.mark.parametrize('value', [None, {}, [], '', 0, False, '원문', ['원문', 1, True, None],
    {'새 개인정보 키': {'새 값': ['약 이름', 3]}, 'child_id': 'same-id', 'items': [{'child_id': 'child', 'memo': '메모'}]}])
def test_open_json_keeps_only_explicit_links_and_round_trips(value):
    spec = PiiField('test', 'json', 'json', json_keys=('*', '!child_id', '!items.*.child_id'))
    sealed = json_value(value, spec)
    assert json_value(sealed, spec, decrypting=True) == value
    encoded = json.dumps(sealed, ensure_ascii=False)
    for marker in ('원문', '새 개인정보 키', '새 값', '약 이름', '메모'):
        assert marker not in encoded
    if isinstance(value, dict) and 'child_id' in value:
        assert sealed['child_id'] == value['child_id']
        assert sealed['items'][0]['child_id'] == 'child'


@pytest.mark.parametrize('value', ['평문', {'unknown': '평문'}, [False], {'__pii__': '평문'}, {'__pii__': None}])
def test_json_rejects_unprotected_content(value):
    with pytest.raises((ValueError, AttributeError)):
        decode_value(value, PiiField('test', 'json', 'json'))


def test_json_aad_rejects_transplant_and_user_envelope_key_round_trips():
    spec = PiiField('test', 'json', 'json')
    original = {'__pii__': '사용자가 넣은 키', 'new': '문장'}
    sealed = encode_value(original, spec)
    assert decode_value(sealed, spec) == original
    with pytest.raises(InvalidTag):
        decode_value(sealed, PiiField('other', 'json', 'json'))


def test_generic_rows_preserve_date_null_and_skip_blind_index():
    original = {'display_name': '아이', 'birth_date': date(2020, 3, 4), 'other': 3}
    assert codec_row(codec_row(original, 'children'), 'children', decrypting=True) == original
    assert codec_row({'dedupe_key': 'hmac'}, 'notifications', decrypting=True) == {'dedupe_key': 'hmac'}
    assert codec_row(None) is None
    assert decode_value(encode_value(b'file', PiiField('t', 'b', 'bytes')), PiiField('t', 'b', 'bytes')) == b'file'


def test_sql_binds_and_returning_restore_plaintext_without_changing_raw_storage():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE requests(id integer, title text, body text)'))
        saved = conn.execute(pii_text('INSERT INTO requests VALUES (1,:title,:body) RETURNING *',
            writes={'title': 'requests.title', 'body': 'requests.body'},
            reads=('requests.title', 'requests.body')), {'title': '제목', 'body': '본문'}).mappings().one()
        assert dict(saved) == {'id': 1, 'title': '제목', 'body': '본문'}
        raw = conn.execute(text('SELECT * FROM requests')).mappings().one()
        assert raw['title'].startswith('enc:v1:')
        assert decrypt(raw['body'], field='requests.body') == '본문'
        aliased = conn.execute(pii_text('SELECT body AS answer FROM requests',
                                       reads=('answer=requests.body',))).scalar_one()
        assert aliased == '본문'
        conn.execute(pii_text('UPDATE requests SET body=:empty', writes={'empty': 'requests.body'}, defaults={'empty': ''}))
        assert conn.scalar(pii_text('SELECT body FROM requests', reads=('requests.body',))) == ''
        conn.execute(text("UPDATE requests SET body='평문'"))
        with pytest.raises(ValueError, match='암호화되지'):
            conn.scalar(pii_text('SELECT body FROM requests', reads=('requests.body',)))
    engine.dispose()


def test_sql_rejects_unregistered_fields_and_aad_mismatch():
    with pytest.raises(StopIteration):
        pii_text('SELECT body', reads=('other.body',))
    with pytest.raises(ValueError):
        pii_text('SELECT dedupe_key', reads=('notifications.dedupe_key',))
    with pytest.raises(InvalidTag):
        decode_value(encrypt('본문', field='requests.body'), 'request_messages.body')


def test_json_keeps_postgresql_nonfinite_number_rejection():
    spec = PiiField('test', 'json', 'json')
    for value in (float('nan'), float('inf'), {'number': float('nan')}):
        with pytest.raises(ValueError):
            encode_value(value, spec)


def test_seed_codec_rejects_missing_revision_instead_of_writing_plaintext():
    from types import SimpleNamespace
    from db.seeds.pii import seed_text

    with pytest.raises(RuntimeError, match='마이그레이션 버전'):
        seed_text(SimpleNamespace(scalar=lambda statement: None), 'SELECT body FROM requests', reads=('requests.body',))
