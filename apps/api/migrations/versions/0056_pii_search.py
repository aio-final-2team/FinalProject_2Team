"""검색 원문을 보호하고 이름·연락처를 가린 입력으로 벡터를 다시 만들어요."""

import json
import math
import os
import re

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import decrypt, encrypt, keyring
from app.modules.documents import embedding

revision = '0056'
down_revision = '0055'
branch_labels = depends_on = None
# 이 판의 필드·입력 정책은 runtime SSOT나 가림 함수 변경과 독립이에요.
FIELDS = (('document_chunks', 'content'), ('saved_answers', 'question'), ('saved_answers', 'answer'))
MODEL = 'BAAI/bge-m3'
VERSION = 'bge-m3@2-pii'
LEGACY_VERSION = 'bge-m3@1'
RESTORE = 'pii_search_restore'
SENSITIVE = re.compile(r'(?P<phone>(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d))|(?P<resident>(?<!\d)\d{6}[- ]?[1-4]\d{6}(?!\d))|(?P<account>(?<!\d)\d{3,6}[- ]\d{2,6}[- ]\d{3,6}(?!\d))|(?P<email>[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})')
UUID = re.compile(r'((?<![0-9A-Fa-f-])[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}(?![0-9A-Fa-f-]))')
LABELS = {'phone': '전화번호', 'resident': '주민등록번호', 'account': '계좌번호', 'email': '이메일'}


def masker(connection, org):
    names = []
    for table in ('children', 'users'):
        names.extend(decrypt(v, field=f'{table}.display_name') for v in connection.scalars(
            text(f'SELECT display_name FROM {table} WHERE org_id=:org'), {'org': org}))
    names.extend(decrypt(v, field='accounts.display_name') for v in connection.scalars(text('''
        SELECT a.display_name FROM accounts a WHERE EXISTS(
            SELECT 1 FROM users u WHERE u.account_id=a.id AND u.org_id=:org)
    '''), {'org': org}))
    names = sorted({n for n in names if n}, key=lambda n: (-len(n), n))
    pattern = None
    if names:
        suffix = r'(?:이?(?:가|은|는|을|를|의|에게|한테|랑|와|과|도|만|아|야|님)|이네|이)?'
        pattern = r'(?<![가-힣])(?:' + '|'.join(map(re.escape, names)) + r')(?=' + suffix + r'(?:\W|$))'
    def mask(value):
        if pattern:
            value = re.sub(pattern, '○○', value)
        return ''.join(p if i % 2 else SENSITIVE.sub(lambda m: f'[{LABELS[m.lastgroup]}]', p)
                       for i, p in enumerate(UUID.split(value)))
    return mask


def masked(connection, org, value):
    return masker(connection, org)(value)


def convert(connection, decrypting=False, *, reindex=True):
    # 배치 크기와 무관하게 중간 실패는 전체 트랜잭션을 롤백해요.
    batch = int(os.getenv("PII_SEARCH_BATCH_SIZE", "100"))
    if batch < 1:
        raise RuntimeError("PII_SEARCH_BATCH_SIZE는 양수여야 해요")
    masks = {}
    for table, content, vector_column in (('document_chunks', 'content', 'embedding'),
                                           ('saved_answers', 'question', 'question_embedding')):
        last = None
        while True:
            predicate = 'WHERE id>:last' if last is not None else ''
            columns = ','.join(['id', 'org_id', vector_column, 'embedding_model', 'embedding_version', RESTORE] + [c for t, c in FIELDS if t == table])
            rows = connection.execute(text(f'SELECT {columns} FROM {table} {predicate} ORDER BY id LIMIT :batch FOR UPDATE'),
                                      {'last': last, 'batch': batch}).mappings().all()
            if not rows:
                break
            plain = [{**r, **{c: decrypt(r[c], field=f'{t}.{c}') if decrypting else r[c]
                      for t, c in FIELDS if t == table}} for r in rows]
            # 되돌릴 때 보호 사본이 없는 행은 현재 벡터·메타데이터를 유지해요.
            selected = plain if not decrypting and reindex else []
            if not decrypting:
                for org in {r['org_id'] for r in selected}:
                    if org not in masks:
                        masks[org] = masker(connection, org)
            inputs = [r[content] if decrypting else masks[r['org_id']](r[content]) for r in selected]
            if inputs and embedding.MODEL != MODEL:
                raise RuntimeError('0056에 고정한 검색 모델이 필요해요')
            vectors = embedding.embed(inputs) if inputs else []
            if len(vectors) != len(inputs) or any(len(v) != 1024 or any(not math.isfinite(x) for x in v) for v in vectors):
                raise RuntimeError('검색 벡터를 모두 만들지 못했어요')
            by_id = {r['id']: v for r, v in zip(selected, vectors, strict=True)}
            for r in plain:
                values = {'id': r['id'], 'vector': json.dumps(by_id[r['id']]) if r['id'] in by_id else None,
                          'model': MODEL, 'version': LEGACY_VERSION if decrypting else VERSION}
                if not decrypting and not reindex:
                    values.update(vector=None, model=None, version=None)
                    if r[vector_column] is None:
                        values.update(vector=None, model=r['embedding_model'], version=r['embedding_version'])
                if decrypting:
                    values.update(json.loads(decrypt(r[RESTORE], field=f'{table}.{RESTORE}')) if r[RESTORE] is not None
                                  else dict(vector=r[vector_column], model=r['embedding_model'], version=r['embedding_version']))
                if not decrypting:
                    values['restore'] = (encrypt(json.dumps(dict(vector=r[vector_column],
                        model=r['embedding_model'], version=r['embedding_version'])), field=f'{table}.{RESTORE}')
                        if reindex or r[vector_column] is not None else None)
                assignments = [f'{vector_column}=CAST(:vector AS vector)', 'embedding_model=:model', 'embedding_version=:version']
                if not decrypting:
                    assignments.append(f'{RESTORE}=:restore')
                for t, c in FIELDS:
                    if t == table:
                        values[c] = r[c] if decrypting else encrypt(r[c], field=f'{t}.{c}')
                        assignments.append(f'{c}=:{c}')
                connection.execute(text(f"UPDATE {table} SET {','.join(assignments)} WHERE id=:id"), values)
            last = rows[-1]['id']


def upgrade():
    keyring()
    reindex = embedding.enabled()
    if reindex:
        if embedding.MODEL != MODEL:
            raise RuntimeError('0056 검색 모델 환경이 준비되지 않았어요: EMBEDDING_MODEL=BAAI/bge-m3가 필요해요')
        probe = embedding.embed(['0056 model readiness'])
        if len(probe) != 1 or len(probe[0]) != 1024 or any(not math.isfinite(x) for x in probe[0]):
            raise RuntimeError('0056 검색 벡터 사전 추론에 실패했어요: 모델·메모리를 확인해요')
    for column in ('question_embedding', 'embedding_model'):
        op.alter_column('saved_answers', column, nullable=True)
    for table in ('document_chunks', 'saved_answers'):
        op.execute(f'ALTER TABLE {table} ADD COLUMN {RESTORE} text')
    convert(op.get_bind(), reindex=reindex)
    checks(True)


def downgrade():
    keyring()
    checks(False)
    convert(op.get_bind(), decrypting=True)
    for column in ('question_embedding', 'embedding_model'):
        op.alter_column('saved_answers', column, nullable=False)
    for table in ('document_chunks', 'saved_answers'):
        op.execute(f'ALTER TABLE {table} DROP COLUMN {RESTORE}')


def checks(adding):
    for table, column in (*FIELDS, ('event_checks', 'event_key'), ('document_chunks', RESTORE), ('saved_answers', RESTORE)):
        name = f'{table}_{column}_pii_check'
        if adding:
            op.create_check_constraint(name, table, f"{column} IS NULL OR {column} ~ '^enc:v1:[^:]+:.+$'")
        else:
            op.drop_constraint(name, table, type_='check')
