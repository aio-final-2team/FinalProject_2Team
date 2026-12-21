"""legacy 그래프의 JSONB와 직렬화 바이트를 원본 컬럼 AAD로 봉인해요."""

from langgraph.checkpoint.base import get_serializable_checkpoint_metadata
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.types.json import Jsonb

from app.core.field_crypto import decrypt_bytes, encrypt_bytes
from app.core.pii_fields import decode_value, encode_value


def _contains(value, subset, *, array_item=False):
    """JSONB @>의 객체 부분 일치와 배열 포함 규칙을 복호화한 값에 적용해요."""
    if isinstance(subset, dict):
        return isinstance(value, dict) and all(k in value and _contains(value[k], v, array_item=True) for k, v in subset.items())
    if isinstance(subset, list):
        return isinstance(value, list) and all(any(_contains(v, s, array_item=True) for v in value) for s in subset)
    if isinstance(value, list):
        return not array_item and any(_contains(v, subset, array_item=True) for v in value)
    if type(value) is bool or type(subset) is bool:
        return type(value) is type(subset) and value == subset
    return value == subset


class PiiPostgresSaver(PostgresSaver):
    def __init__(self, conn):
        super().__init__(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))

    def put(self, config, checkpoint, metadata, new_versions):
        # primitive 채널도 blob으로 보내요. JSONB에 직접 쓰는 원문 우회를 없애요.
        values = checkpoint['channel_values']
        # 과거 primitive 판에는 blob이 없어요. 바뀌지 않은 판도 최초 재개 때 옮겨요.
        versions = {k: v for k, v in checkpoint['channel_versions'].items() if k in values}
        stored = dict(checkpoint, channel_values={k: v for k, v in values.items() if k not in versions})
        configurable = config['configurable']
        thread = configurable['thread_id']
        namespace = configurable.get('checkpoint_ns', '')
        with self._cursor(pipeline=True) as cur:
            if versions:
                cur.executemany(self.UPSERT_CHECKPOINT_BLOBS_SQL,
                                self._dump_blobs(thread, namespace, values, versions))
            cur.execute(self.UPSERT_CHECKPOINTS_SQL, (
                thread, namespace, checkpoint['id'], configurable.get('checkpoint_id'),
                Jsonb(encode_value(stored, 'checkpoints.checkpoint')),
                Jsonb(encode_value(get_serializable_checkpoint_metadata(config, metadata), 'checkpoints.metadata')),
            ))
        return {'configurable': dict(thread_id=thread, checkpoint_ns=namespace, checkpoint_id=checkpoint['id'])}

    def _dump_blobs(self, *args):
        return [(*row[:-1], encrypt_bytes(row[-1], field='checkpoint_blobs.blob') if row[-1] is not None else None)
                for row in super()._dump_blobs(*args)]

    def _dump_writes(self, *args):
        return [(*row[:-1], encrypt_bytes(row[-1], field='checkpoint_writes.blob'))
                for row in super()._dump_writes(*args)]

    def _load_blobs(self, rows):
        return super()._load_blobs([
            (channel, kind, decrypt_bytes(bytes(blob), field='checkpoint_blobs.blob') if blob is not None else None)
            for channel, kind, blob in rows or []])

    def _load_writes(self, rows):
        return super()._load_writes([
            (task, channel, kind, decrypt_bytes(bytes(blob), field='checkpoint_writes.blob'), path, index)
            for task, channel, kind, blob, path, index in rows or []])

    def _load_checkpoint_tuple(self, value):
        return super()._load_checkpoint_tuple(dict(value,
            checkpoint=decode_value(value['checkpoint'], 'checkpoints.checkpoint'),
            metadata=decode_value(value['metadata'], 'checkpoints.metadata')))

    def _migrate_pending_sends(self, sends, checkpoint, channels):
        # pre-v4 재개 시 writes에서 가져온 합성 blob도 컬럼별 AAD를 바꿔 봉인해요.
        decoded = [(kind, decrypt_bytes(bytes(blob), field='checkpoint_writes.blob')) for kind, blob in sends]
        super()._migrate_pending_sends(decoded, checkpoint, channels)
        if sends:
            channel, kind, blob = channels[-1]
            channels[-1] = (channel, kind, encrypt_bytes(blob, field='checkpoint_blobs.blob'))

    def list(self, config, *, filter=None, before=None, limit=None):
        # metadata @> 암호문 비교 대신 복호화 뒤 필터하고, 그다음 limit을 적용해요.
        count = 0
        for value in super().list(config, before=before):
            if filter and not _contains(value.metadata, filter):
                continue
            if limit is not None and count >= limit:
                break
            yield value
            count += 1
