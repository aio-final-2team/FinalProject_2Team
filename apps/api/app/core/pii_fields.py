"""암호화할 컬럼의 단일 목록(SSOT). 마이그레이션·회전 도구·평문 검사 시험이 모두 이 목록을 읽는다.

마이그레이션은 작성 시점 목록을 복사해 두고 이후 목록 변경의 영향을 받지 않는다.
"""

from dataclasses import dataclass
from datetime import date, datetime
import re
import json

from sqlalchemy import Text, bindparam, text
from sqlalchemy.types import TypeDecorator

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.core.field_crypto import blind_index, decrypt, encrypt, normalize_phone, normalize_text


@dataclass(frozen=True)
class PiiField:
    table: str
    column: str
    kind: str              # "text" | "date" | "json" | "bytes"
    index_column: str | None = None   # 같은 값 찾기가 필요하면 blind_index를 담는 컬럼
    normalize: str = "text"           # "text" | "phone" | "exact"
    json_keys: tuple[str, ...] = ()   # kind="json"일 때 암호화할 내용 키(연결 ID는 그대로)

    @property
    def name(self) -> str:
        return f"{self.table}.{self.column}"

    @property
    def index_only(self) -> bool:
        """같은 칸에 검색값만 저장하는 경우 암호문 회전에서 제외한다."""
        return self.index_column == self.column


FIELDS: tuple[PiiField, ...] = (
    PiiField("children", "display_name", "text"),
    PiiField("children", "birth_date", "date"),
    PiiField("users", "display_name", "text"),
    PiiField("accounts", "display_name", "text"),
    PiiField("accounts", "phone", "text", index_column="phone_index", normalize="phone"),
    PiiField("accounts", "kakao_id", "text", index_column="kakao_id_index", normalize="exact"),
    PiiField("phone_verifications", "phone", "text", index_column="phone_index", normalize="phone"),
    PiiField("invites", "phone", "text", index_column="phone_index", normalize="phone"),
    PiiField("class_photo_faces", "embedding", "bytes"),
    PiiField("face_gallery", "embedding", "bytes"),
    # 미등록 인계자 알림에만 적용한다. 다른 종류의 알림 키는 기존 형식을 유지한다.
    PiiField("notifications", "dedupe_key", "text", index_column="dedupe_key", normalize="exact"),
    PiiField("requests", "title", "text"),
    PiiField("requests", "body", "text"),
    PiiField("request_messages", "body", "text"),
    PiiField("card_evidence", "quote", "text"),
    PiiField("approvals", "reason_text", "text"),
    PiiField("notifications", "title", "text"),
    PiiField("notifications", "body", "text"),
    PiiField("daily_note_inputs", "activities", "text"),
    PiiField("daily_note_inputs", "supplies", "text"),
    PiiField("daily_records", "body", "text"),
    PiiField("memories", "content", "text"),
    PiiField("memory_rules", "rule_text", "text"),
    PiiField("consultation_bookings", "video_room", "text"),
    PiiField("consultation_notes", "failure_reason", "text"),
    PiiField("class_meetups", "title", "text"),
    PiiField("class_meetups", "place", "text"),
    PiiField("feed_posts", "body", "text"),
    PiiField("feed_comments", "body", "text"),
    PiiField("documents", "title", "text"),
    PiiField("documents", "source_url", "text"),
    PiiField("document_chunks", "location", "text"),
    PiiField("agent_holds", "reason", "text"),
    PiiField("requests", "care_detail", 'json', json_keys=('*', '!pickup_guardian_id')),
    PiiField("daily_note_inputs", "child_memos", 'json', json_keys=('*', '!*.child_id')),
    PiiField("daily_note_inputs", "activity_items", 'json', json_keys=('*', '!*.cover_photo_id', '!*.photo_ids')),
    PiiField("daily_notes", "content", 'json', json_keys=('*', '!items.*.source.document_id', '!items.*.source.request_id', '!items.*.source.photo_id')),
    PiiField("daily_notes", "ai_original", 'json', json_keys=('*', '!items.*.source.document_id', '!items.*.source.request_id', '!items.*.source.photo_id')),
    PiiField("daily_notes", "open_checks", 'json', json_keys=('*', '!*.id', '!*.request_id')),
    PiiField("cards", "draft", 'json', json_keys=('*', '!request_id', '!child_id', '!document_id', '!evidence_ids',
        '!note_evidence.*.note_id', '!record_evidence.*.record_id', '!care_evidence.*.request_id',
        '!evidence.*.chunk_id', '!evidence.*.document_id', '!slots.*.id', '!slots.*.room_id')),
    PiiField("cards", "check_result", 'json', json_keys=('*', '!request_id', '!document_id', '!evidence_ids', '!issues.*.chunk_id')),
    PiiField("approvals", "edited_content", 'json', json_keys=('*', '!request_id', '!child_id', '!document_id')),
    PiiField("memories", "structured", 'json', json_keys=('*', '!request_id', '!replaces', '!superseded_by')),
    PiiField("memory_rules", "rule_json", 'json', json_keys=('*',)),
    PiiField("consultation_notes", "content", 'json', json_keys=('*',)),
    PiiField("consultation_notes", "ai_original", 'json', json_keys=('*',)),
    PiiField("class_missed_reads", "summary", 'json', json_keys=('*',)),
    PiiField("agent_holds", "evidence", 'json', json_keys=('*', '!*', '!*.document_id', '!*.chunk_id', '!*.request_id', '!*.child_id')),
    PiiField("agent_reviews", "payload", 'json', json_keys=('*', '!evidence_ids')),
    PiiField("event_checks", "facts", 'json', json_keys=('*', '!*.id', '!*.ids', '!*.document_id')),
    PiiField("event_checks", "conflicts", 'json', json_keys=('*', '!*.id', '!*.ids', '!*.document_id')),
    PiiField("event_checks", "event_key", "text", index_column="event_key_index", normalize="identity"),
    PiiField("checkpoints", "checkpoint", 'json', json_keys=('*', '!v', '!id', '!channel_versions')),
    PiiField("checkpoints", "metadata", 'json', json_keys=('*',)),
    PiiField("checkpoint_blobs", "blob", 'bytes'),
    PiiField("checkpoint_writes", "blob", 'bytes'),
    PiiField("events", "secure_detail", "text"),
    PiiField("document_chunks", "content", "text"),
    PiiField("saved_answers", "question", "text"),
    PiiField("saved_answers", "answer", "text"),
    PiiField("document_chunks", "pii_search_restore", "text"),
    PiiField("saved_answers", "pii_search_restore", "text"),
    PiiField("daily_note_sent_versions", "content", "json", json_keys=('*', '!items.*.source.document_id', '!items.*.source.request_id', '!items.*.source.photo_id')),
    PiiField("daily_note_revisions", "activities", "text"),
)

# 스키마는 프로세스 동안 고정이다. 행마다 SSOT 전체를 훑지 않는다.
_BY_NAME = {item.name: item for item in FIELDS}
_BY_TABLE = {table: tuple(item for item in FIELDS if item.table == table and not item.index_only)
             for table in {item.table for item in FIELDS}}
_READ_FIELDS = {table: {item.column: item.name for item in items} for table, items in _BY_TABLE.items()}


def index_value(value, field):
    """SSOT의 정규화 규칙으로 검색값을 만들어요. 카카오 ID는 대소문자를 보존해요."""
    spec = _BY_NAME[field]
    normalize = normalize_phone if spec.normalize == "phone" else (str if spec.normalize in ("exact", "identity") else normalize_text)
    return blind_index(value, field=field, normalize=normalize)


def read_value(value, field):
    """SQL 별칭 대신 원본 표·열을 AAD로 쓰고 날짜는 date로 복원해요."""
    spec = _BY_NAME[field]
    return decode_value(value, spec)


def read_row(row, table=None, **aliases):
    fields = {} if table is None else _READ_FIELDS[table]
    for field in aliases.values():
        if field not in _BY_NAME:
            raise KeyError(field)
    if row is None:
        return None
    result = dict(row)
    for column, field in (fields | aliases).items():
        if column in result:
            result[column] = read_value(result[column], field)
    return result


def read_rows(rows, table=None, **aliases):
    return [read_row(row, table, **aliases) for row in rows]


def write_row(row, table, *columns):
    """평문 입력을 저장용으로 바꿔요. 이미 암호화한 행을 다시 넘기지 않아요."""
    items = _BY_TABLE[table]
    if any(f"{table}.{column}" not in _BY_NAME for column in columns):
        raise KeyError("등록되지 않은 개인정보 컬럼이에요")
    result = dict(row)
    for item in items:
        if (not columns or item.column in columns) and item.column in result:
            value = result[item.column]
            if value is not None and item.normalize == "phone" and not re.fullmatch(r"010[0-9]{8}", value):
                raise ValueError("전화번호는 010으로 시작하는 숫자 11자리여야 해요")
            if value is not None and item.kind == "date":
                if isinstance(value, datetime):
                    raise ValueError("생일에는 시각 없는 날짜가 필요해요")
                value = value.isoformat() if isinstance(value, date) else date.fromisoformat(value).isoformat()
            result[item.column] = encode_value(value, item)
            if item.index_column and not item.index_only:
                result[item.index_column] = index_value(value, item.name)
    return result


def field_spec(field):
    return _BY_NAME[field]


def json_value(value, spec, *, decrypting=False, strict_connections=False):
    """json_keys=('*', '!items.*.child_id', ...)는 명시한 연결 경로만 공개해요.

    열린 객체의 새 키도 값과 함께 봉인해요. 외곽 객체·배열과 공개 연결 경로는
    유지하고, 복호화 때 평문 내용이나 봉인값과 겹친 키는 거부해요.
    encode/decode_value는 strict_connections로 연결 ID 형식도 확인해요.
    """
    public = [tuple(key[1:].split('.')) for key in spec.json_keys if key.startswith('!')]
    if any(not key or key[0] != '!' for key in spec.json_keys if key != '*'):
        raise ValueError('JSON 공개 경로는 !로 시작해야 해요')

    if any(any(not part or part == '__pii__' for part in path) for path in public):
        raise ValueError('비어 있거나 예약된 JSON 공개 경로예요')

    def walk(node, paths):
        if any(not path for path in paths):
            if not strict_connections or spec.name == 'checkpoints.checkpoint' or _connection_value(node):
                return node
            paths = [path for path in paths if path]
        if node is None:
            return None
        if isinstance(node, list):
            return [walk(item, [p[1:] for p in paths if p[0] == '*']) for item in node]
        if isinstance(node, dict):
            allowed = {key: [p[1:] for p in paths if p[0] == key and p[0] != '*' and
                            (len(p) > 1 or not strict_connections or spec.name == 'checkpoints.checkpoint' or _connection_value(node[key]))] for key in node}
            result = {key: walk(item, allowed[key]) for key, item in node.items() if allowed[key]}
            if decrypting:
                extra = set(node) - set(result) - {'__pii__'}
                if extra:
                    raise ValueError(f'{spec.name}: 암호화되지 않은 JSON이에요')
                sealed = node.get('__pii__')
                if '__pii__' in node:
                    if not isinstance(sealed, str):
                        raise ValueError(f'{spec.name}: 암호화되지 않은 JSON이에요')
                    private = json.loads(decrypt(sealed, field=spec.name))
                    if not isinstance(private, dict) or set(private) & set(result):
                        raise ValueError(f'{spec.name}: JSON 키가 겹쳐요')
                    result.update(private)
                return result
            private = {key: item for key, item in node.items() if not allowed[key]}
            if private:
                result['__pii__'] = encrypt(json.dumps(private, ensure_ascii=False, allow_nan=False), field=spec.name)
            return result
        if decrypting:
            if not isinstance(node, str):
                raise ValueError(f'{spec.name}: 암호화되지 않은 JSON이에요')
            return json.loads(decrypt(node, field=spec.name))
        return encrypt(json.dumps(node, ensure_ascii=False, allow_nan=False), field=spec.name)

    return walk(value, public)


def encode_value(value, field):
    spec = field if isinstance(field, PiiField) else field_spec(field)
    if value is None:
        return None
    if spec.kind == 'json':
        return json_value(value, spec, strict_connections=True)
    if spec.kind == 'bytes':
        from app.core.field_crypto import encrypt_bytes
        return encrypt_bytes(value, field=spec.name)
    if spec.kind == 'date':
        value = value.isoformat() if isinstance(value, date) else date.fromisoformat(value).isoformat()
    return encrypt(value, field=spec.name)


def decode_value(value, field):
    spec = field if isinstance(field, PiiField) else field_spec(field)
    if value is None:
        return None
    if spec.kind == 'json':
        return json_value(value, spec, decrypting=True, strict_connections=True)
    if spec.kind == 'bytes':
        from app.core.field_crypto import decrypt_bytes
        return decrypt_bytes(value, field=spec.name)
    plain = decrypt(value, field=spec.name)
    return date.fromisoformat(plain) if spec.kind == 'date' else plain


def codec_row(row, table=None, *, decrypting=False, **aliases):
    """E1 도우미는 그대로 두고 JSON·bytes와 index_only 제외를 지원해요."""
    if row is None:
        return None
    result = dict(row)
    fields = _READ_FIELDS.get(table, {})
    convert = decode_value if decrypting else encode_value
    for column, field in (fields | aliases).items():
        if column in result:
            value = result[column]
            result[column] = convert(value, field)
            spec = field_spec(field)
            if not decrypting and spec.index_column and not spec.index_only:
                result[spec.index_column] = index_value(value, field)
    return result


class _PiiText(TypeDecorator):
    """SQLAlchemy의 정식 바인딩·반환 변환. SQL을 해석하거나 추측하지 않아요."""
    impl = Text
    cache_ok = True

    def __init__(self, field):
        super().__init__()
        spec = field_spec(field)
        if spec.kind != 'text' or spec.index_only:
            raise ValueError('본문 text 컬럼만 SQL codec에 지정해요')
        self.field = field

    def process_bind_param(self, value, dialect):
        return encrypt(value, field=self.field)

    def process_result_value(self, value, dialect):
        return decrypt(value, field=self.field)


def pii_text(statement, *, reads=(), writes=None, defaults=None):
    """원본 필드를 명시해요. reads는 '별칭=표.열' 또는 '표.열'이에요.

    입력은 평문, 반환도 평문이고 DB 원문만 암호문이에요. 평문 반환 fallback은 없어요.
    """
    if not set(defaults or {}) <= set(writes or {}):
        raise ValueError('기본값도 암호화 쓰기 필드로 지정해야 해요')
    query = text(statement)
    for name, field in (writes or {}).items():
        query = query.bindparams(bindparam(name, type_=_PiiText(field)))
    if defaults:
        query = query.bindparams(**defaults)
    if reads:
        columns = {}
        for item in reads:
            alias, separator, field = item.partition('=')
            field = field if separator else alias
            column = alias if separator else field.split('.')[1]
            if column in columns:
                raise ValueError('반환 컬럼 이름이 겹쳐요')
            columns[column] = _PiiText(field)
        query = query.columns(**columns)
    return query


class _PiiJson(TypeDecorator):
    """CAST(:value AS jsonb)와 psycopg의 JSON 반환을 같은 경계에서 처리해요."""
    impl = Text
    cache_ok = True

    def __init__(self, field):
        super().__init__()
        self.field = field

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            value = json.loads(value)
        return json.dumps(encode_value(value, self.field), ensure_ascii=False, allow_nan=False)

    def process_result_value(self, value, dialect):
        if isinstance(value, str) and not value.startswith('enc:v1:'):
            value = json.loads(value)
        return decode_value(value, self.field)


def pii_json(statement, *, reads=(), writes=None, defaults=None):
    """본문 codec을 확장하되 E1/E2a의 함수와 저장 인터페이스는 유지해요."""
    query = text(statement)
    def kind(field):
        return _PiiJson(field) if field_spec(field).kind == 'json' else _PiiText(field)
    for name, field in (writes or {}).items():
        query = query.bindparams(bindparam(name, type_=kind(field)))
    if defaults:
        query = query.bindparams(**defaults)
    columns = {}
    for item in reads:
        alias, separator, field = item.partition('=')
        field = field if separator else alias
        columns[alias if separator else field.split('.')[1]] = kind(field)
    return query.columns(**columns) if columns else query


def patch_json(connection, field, where, params, changes):
    """호출자가 정한 범위의 행을 잠그고 복호화한 객체에만 병합해요."""
    spec = field_spec(field)
    if spec.kind != 'json':
        raise ValueError('JSON 객체만 병합해요')
    rows = connection.execute(pii_json(
        f'SELECT id,{spec.column} FROM {spec.table} WHERE {where} ORDER BY id FOR UPDATE', reads=(field,)), params).all()
    saved = []
    for key, value in rows:
        if not isinstance(value, dict):
            raise ValueError('JSON 객체만 병합해요')
        patch = changes(value) if callable(changes) else changes
        merged = {**value, **patch}
        connection.execute(pii_json(f'UPDATE {spec.table} SET {spec.column}=CAST(:value AS jsonb) WHERE id=:id',
                                    writes={'value': field}), dict(id=key, value=merged))
        saved.append(merged)
    return saved


def _connection_value(value):
    """열린 JSON에서 ID라는 키에 자유 글을 넣어도 평문 허용을 얻지 못해요."""
    from uuid import UUID
    if value is None or type(value) is int:
        return True
    if isinstance(value, list):
        return all(_connection_value(item) and not isinstance(item, list) for item in value)
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
        return True
    except ValueError:
        return False


# 이력의 일반 상세는 명시한 연결 ID와 결과 코드만 공개해요.
EVENT_IDS = frozenset("input_version target_id recipient_id consent_id batch_id shared_check event_incident event_version event_dispatch event_attempt pending_check from to followup_request_id face_id request_id card_id daily_note_id input_id child_id classroom_id document_id chunk_id notification_id review_id dispatch_id incident_id message_id hold_id replaces post_id comment_id photo_id meetup_id run_id slot_id resource_id trace_id card_version draft_version review_version version".split())
EVENT_CODES = {
    "record_only": (True,),
    "feature": ("daily_note", "reply", "consultation_note", "consultation_slots", "face_enrollment"),
    "tool": ("guardian_delivery", "photo_analysis", "staff_ask", "photo_group_review"),
    "dispatch_status": ("open", "done", "held", "escalated", "failed"),
    "started_design": ("a", "legacy"),

    "scope_notice_kind": tuple(OUT_OF_SCOPE_MESSAGES),
    "withdrawn": (True,),
    "handoff_reason": ("ai_timeout", "ai_failed", "card_missing", "write_failed", "check_failed"),
    "review_action": ("recheck", "release", "dismiss", "link"),
    "outcome": ("superseded",),
    "code": ("UPSTREAM_UNAVAILABLE", "DELIVERY_FAILED", "RECIPIENT_UNAVAILABLE"),
}


def split_event_detail(detail, *, ids=EVENT_IDS, codes=EVENT_CODES):
    """모르는 키·중첩 객체·코드 자리에 들어온 자유 글은 전부 비공개로 옮겨요."""
    if isinstance(detail, str):
        detail = json.loads(detail)
    if not isinstance(detail, dict):
        raise ValueError('이력 상세는 객체여야 해요')
    public, private = {}, {}
    for key, value in detail.items():
        allowed = key in ids and not isinstance(value, (dict, list)) and _connection_value(value)
        allowed = allowed or (key == 'message_id' and isinstance(value, str) and value.isascii() and value.isdecimal())
        allowed = allowed or (key in codes and type(value) is type(codes[key][0]) and value in codes[key])
        (public if allowed else private)[key] = value
    return public, private


def event_write(connection, statement, params, *, returning=False):
    """명시한 INSERT의 두 저장 칸을 같은 트랜잭션에서 써요. SQL을 해석하지 않아요."""
    if isinstance(params, list):
        values = [event_params(item) for item in params]
    else:
        values = event_params(params)
    return connection.execute(event_query(statement) if returning else text(statement), values)


def event_params(params):
    public, private = split_event_detail(params['detail'])
    return dict(params, detail=json.dumps(public, ensure_ascii=False, allow_nan=False),
                secure_detail=encode_value(json.dumps(private, ensure_ascii=False, allow_nan=False), 'events.secure_detail'))


def read_event_detail(value):
    if value is None:
        return None
    if split_event_detail(value['detail'])[1]:
        raise ValueError('일반 이력에 비공개 상세가 있어요')
    private = json.loads(decode_value(value['secure_detail'], 'events.secure_detail')) if value['secure_detail'] is not None else {}
    if not isinstance(private, dict) or private.keys() & value['detail'].keys():
        raise ValueError('이력 상세의 키가 겹쳐요')
    return {**value['detail'], **private}


class _EventDetail(TypeDecorator):
    impl = Text
    cache_ok = True

    def process_result_value(self, value, dialect):
        return read_event_detail(json.loads(value) if isinstance(value, str) else value)


def event_query(statement, *, columns=('detail',)):
    types = {}
    if hasattr(statement, 'selected_columns'):
        types = {column.key: column.type for column in statement.selected_columns}
        statement = statement.element
    query = text(statement) if isinstance(statement, str) else statement
    return query.columns(**(types | dict.fromkeys(columns, _EventDetail())))


def event_value(connection, key, where, params, *, present=False):
    rows = connection.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE "+where), params)
    return next((value.get(key) for value in rows if not present or key in value), None)


@dataclass(frozen=True)
class PiiMedia:
    table: str
    column: str
    field: str


# 경로 자체는 암호화하지 않는다. 파일 종류의 AAD를 경로 컬럼과 함께 고정한다.
MEDIA_FIELDS: tuple[PiiMedia, ...] = (
    PiiMedia("class_photos", "storage_path", "media.class_photo"),
    PiiMedia("feed_photos", "storage_path", "media.feed_photo"),
    PiiMedia("children", "profile_photo_path", "media.profile_photo"),
    PiiMedia("meal_photos", "storage_path", "media.meal_photo"),
    PiiMedia("growth_videos", "storage_path", "media.growth_video"),
    PiiMedia("consultation_notes", "audio_path", "media.consultation_audio"),
)
