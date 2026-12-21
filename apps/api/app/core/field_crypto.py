"""개인정보 컬럼·파일 암호화. 키 없이는 DB·파일·백업에서 원문을 읽지 못하게 한다.

- 컬럼 값: AES-256-GCM. 저장 형식 `enc:v1:<키 id>:<base64(nonce12 + 암호문 + 태그16)>`
- AAD = 필드 이름("children.display_name" 같은 테이블.컬럼) → 다른 컬럼으로 옮겨 붙인 암호문은 안 풀린다
- 같은 값 찾기(전화 로그인·초대 대조·중복 알림 키): 원문 대신 blind_index(HMAC-SHA256, 별도 키)
- 키: PII_KEYS="k1:<base64 32바이트>,k2:..." · PII_ACTIVE_KEY="k2" · PII_INDEX_KEY="<base64 32바이트>"
  키를 바꿀 땐 새 키를 추가하고 ACTIVE만 옮긴 뒤 회전 도구로 다시 암호화한다. 옛 키는 회전이 끝난 뒤에 뺀다
- 평문을 조용히 통과시키지 않는다: decrypt는 접두어가 없으면 예외. 마이그레이션이 기존 행을 한 번에 다 바꾼다
"""

import base64
import hashlib
import hmac
import os
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "enc:v1:"
FILE_MAGIC = b"YCE1"
_NONCE = 12


@dataclass(frozen=True)
class KeyRing:
    active: str
    keys: dict[str, bytes] = field(repr=False)
    index_key: bytes = field(repr=False)
    ciphers: dict[str, AESGCM] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        # 키 캐시와 수명을 같이해 reset_keyring 뒤 옛 키 객체를 재사용하지 않는다.
        object.__setattr__(self, "ciphers", {kid: AESGCM(key) for kid, key in self.keys.items()})


def _key(raw: str, name: str) -> bytes:
    try:
        key = base64.b64decode(raw.strip(), validate=True)
    except ValueError:
        raise RuntimeError(f"{name}: 올바른 base64 키가 필요해요") from None
    if len(key) != 32:
        raise RuntimeError(f"{name}: 32바이트 키가 필요해요")
    return key


_ephemeral = False


def enable_ephemeral_keys() -> None:
    """mock 저장소가 초기화될 때만 부른다. 세 키가 모두 비어 있으면 프로세스 전용 임시 키를 쓴다."""
    global _ephemeral
    if not _ephemeral:
        _ephemeral = True
        keyring.cache_clear()


@lru_cache(maxsize=1)
def keyring() -> KeyRing:
    raw = os.getenv("PII_KEYS", "")
    active = os.getenv("PII_ACTIVE_KEY", "")
    index = os.getenv("PII_INDEX_KEY", "")
    if _ephemeral and os.getenv("DATA_BACKEND", "mock") != "db" and not any((raw, active, index)):
        # 가상 자료와 수명이 같은 프로세스 전용 키이며 환경·파일·로그에 남기지 않는다.
        return KeyRing("mock", {"mock": secrets.token_bytes(32)}, secrets.token_bytes(32))
    if not raw or not active or not index:
        raise RuntimeError("PII_KEYS·PII_ACTIVE_KEY·PII_INDEX_KEY가 필요해요")
    keys = {}
    for part in raw.split(","):
        kid, sep, value = part.partition(":")
        # 파일 형식에서 키 ID 길이는 한 바이트다. 같은 ID로 옛 키를 덮어쓰지 않는다.
        if not sep or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", kid) or kid in keys:
            raise RuntimeError("PII_KEYS 형식: id:base64,id:base64")
        keys[kid] = _key(value, "PII_KEYS")
    if len(set(keys.values())) != len(keys):
        raise RuntimeError("PII_KEYS: 같은 키를 두 ID에 넣을 수 없어요")
    if active not in keys:
        raise RuntimeError("PII_ACTIVE_KEY가 PII_KEYS에 없어요")
    index_key = _key(index, "PII_INDEX_KEY")
    if index_key in keys.values():
        raise RuntimeError("PII_INDEX_KEY는 암호화 키와 다른 키가 필요해요")
    return KeyRing(active, keys, index_key)


def reset_keyring() -> None:
    keyring.cache_clear()


def encrypt(value: str | None, *, field: str) -> str | None:
    if value is None:
        return None
    ring = keyring()
    nonce = os.urandom(_NONCE)
    sealed = ring.ciphers[ring.active].encrypt(nonce, value.encode(), field.encode())
    return f"{PREFIX}{ring.active}:{base64.b64encode(nonce + sealed).decode()}"


def decrypt(token: str | None, *, field: str) -> str | None:
    if token is None:
        return None
    if not token.startswith(PREFIX):
        raise ValueError(f"{field}: 암호화되지 않은 값이에요")
    kid, sep, body = token[len(PREFIX):].partition(":")
    try:
        if not sep or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", kid):
            raise ValueError
        raw = base64.b64decode(body, validate=True)
        if len(raw) < _NONCE + 16:
            raise ValueError
    except ValueError:
        raise ValueError(f"{field}: 암호문 형식이 올바르지 않아요") from None
    return keyring().ciphers[kid].decrypt(raw[:_NONCE], raw[_NONCE:], field.encode()).decode()


def is_encrypted(token: str | None) -> bool:
    return isinstance(token, str) and token.startswith(PREFIX)


def rotate(token: str | None, *, field: str) -> str | None:
    """옛 키로 된 값을 지금 키로 다시 암호화한다(회전 도구용)."""
    return encrypt(decrypt(token, field=field), field=field)


def encrypt_bytes(data: bytes, *, field: str) -> bytes:
    """파일·얼굴 특징값용. 형식: YCE1 + 키 id 길이(1) + 키 id + nonce12 + 암호문."""
    ring = keyring()
    kid = ring.active.encode()
    nonce = os.urandom(_NONCE)
    sealed = ring.ciphers[ring.active].encrypt(nonce, data, field.encode())
    return FILE_MAGIC + bytes([len(kid)]) + kid + nonce + sealed


def decrypt_bytes(blob: bytes, *, field: str) -> bytes:
    if not blob.startswith(FILE_MAGIC) or len(blob) < 5:
        raise ValueError(f"{field}: 암호화되지 않은 파일이에요")
    n = blob[4]
    try:
        if n == 0 or len(blob) < 5 + n + _NONCE + 16:
            raise ValueError
        kid = blob[5:5 + n].decode("ascii")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", kid):
            raise ValueError
    except ValueError:
        raise ValueError(f"{field}: 암호화 파일 형식이 올바르지 않아요") from None
    rest = blob[5 + n:]
    return keyring().ciphers[kid].decrypt(rest[:_NONCE], rest[_NONCE:], field.encode())


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def normalize_phone(value: str) -> str:
    return "".join(ch for ch in value if ch.isascii() and ch.isdigit())


def blind_index(value: str | None, *, field: str, normalize=normalize_text) -> str | None:
    """같은 값인지 찾을 때 쓰는 해시. 원문 대신 이 값으로 WHERE를 건다."""
    if value is None:
        return None
    msg = f"{field}\x00{normalize(value)}".encode()
    return hmac.new(keyring().index_key, msg, hashlib.sha256).hexdigest()
