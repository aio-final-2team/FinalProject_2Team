"""암호화할 컬럼의 단일 목록(SSOT). 마이그레이션·회전 도구·평문 검사 시험이 모두 이 목록을 읽는다.

마이그레이션은 작성 시점 목록을 복사해 두고 이후 목록 변경의 영향을 받지 않는다.
"""

from dataclasses import dataclass
from datetime import date, datetime
import re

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
    # 미등록 인계자 알림에만 적용한다. 다른 종류의 알림 키는 기존 형식을 유지한다.
    PiiField("notifications", "dedupe_key", "text", index_column="dedupe_key", normalize="exact"),
)

# 스키마는 프로세스 동안 고정이다. 행마다 SSOT 전체를 훑지 않는다.
_BY_NAME = {item.name: item for item in FIELDS}
_BY_TABLE = {table: tuple(item for item in FIELDS if item.table == table and not item.index_only)
             for table in {item.table for item in FIELDS}}
_READ_FIELDS = {table: {item.column: item.name for item in items} for table, items in _BY_TABLE.items()}


def index_value(value, field):
    """SSOT의 정규화 규칙으로 검색값을 만들어요. 카카오 ID는 대소문자를 보존해요."""
    spec = _BY_NAME[field]
    normalize = normalize_phone if spec.normalize == "phone" else (str if spec.normalize == "exact" else normalize_text)
    return blind_index(value, field=field, normalize=normalize)


def read_value(value, field):
    """SQL 별칭 대신 원본 표·열을 AAD로 쓰고 날짜는 date로 복원해요."""
    spec = _BY_NAME[field]
    value = decrypt(value, field=field)
    return date.fromisoformat(value) if value is not None and spec.kind == "date" else value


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
            result[item.column] = encrypt(value, field=item.name)
            if item.index_column and not item.index_only:
                result[item.index_column] = index_value(value, item.name)
    return result
