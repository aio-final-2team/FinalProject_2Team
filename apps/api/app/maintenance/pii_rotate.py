"""앱 쓰기를 멈춘 동안 SSOT의 DB 값을 현재 키로 회전해요. 미디어는 pii_media가 맡아요."""

import argparse
import base64
import hashlib
import hmac
import json
from pathlib import Path

from sqlalchemy import MetaData, Table, select, text

from app.core import field_crypto as crypto
from app.core.db import transaction
from app.core.pii_fields import FIELDS, index_value


def _pickup_index(connection, row, previous_index_key):
    # 해시를 복호화하지 않고 당시 이력에서 원본을 찾아요. 이력이 없으면 전량 롤백해요.
    for snapshot in connection.scalars(text("""SELECT detail->'pickup_snapshot' FROM events
        WHERE org_id=:org AND request_id=:request AND detail->>'unregistered_pickup'='true' ORDER BY id"""),
        {"org": row["org_id"], "request": row["request_id"]}):
        identity = json.dumps([snapshot.get("pickup_name"), snapshot.get("pickup_relation")],
                              ensure_ascii=False, separators=(",", ":"))
        source = f"{row['request_id']}:{identity}"
        digest = crypto.blind_index(source, field="notifications.dedupe_key", normalize=str)
        old = hmac.new(previous_index_key, f"notifications.dedupe_key\x00{source}".encode(),
                       hashlib.sha256).hexdigest() if previous_index_key else digest
        if row["dedupe_key"] in ("unregistered_pickup:h1:" + digest, "unregistered_pickup:h1:" + old):
            return "unregistered_pickup:h1:" + digest
    raise RuntimeError("미등록 인계자 중복키의 원본 이력이 없어요")


def _rotate(value, spec):
    if value is None:
        return None
    if spec.kind == "bytes":
        return crypto.encrypt_bytes(crypto.decrypt_bytes(bytes(value), field=spec.name), field=spec.name)
    if spec.kind == "json":
        def walk(node):
            if isinstance(node, list):
                return [walk(item) for item in node]
            if isinstance(node, dict):
                return {key: crypto.rotate(item, field=spec.name) if key in spec.json_keys
                        else walk(item) for key, item in node.items()}
            return node
        return walk(value)
    return crypto.rotate(value, field=spec.name)


def rotate_database(connection, *, batch_size=500, reindex=False, previous_index_key=None):
    """호출자가 트랜잭션을 소유해요. 완료 전 예외는 전체 변경을 취소해야 해요."""
    crypto.keyring()
    if batch_size < 1 or (previous_index_key is not None and (len(previous_index_key) != 32 or not reindex)):
        raise ValueError("배치 크기·이전 검색키 설정을 확인해 주세요")
    tables = sorted({spec.table for spec in FIELDS})
    quote = connection.dialect.identifier_preparer.quote_identifier
    # 운영 중 쓰기와 섞여 옛 검색키·새 검색키가 공존하지 않도록 같은 순서로 표를 잠가요.
    connection.execute(text("LOCK TABLE " + ",".join(quote(t) for t in tables) + " IN SHARE ROW EXCLUSIVE MODE"))
    metadata = MetaData()
    reflected = {name: Table(name, metadata, autoload_with=connection, resolve_fks=False) for name in tables}
    counts = {"rotated": 0, "reindexed": 0}
    for spec in FIELDS:
        if spec.index_only and not reindex:
            continue
        table, column = quote(spec.table), quote(spec.column)
        last = None
        while True:
            source = reflected[spec.table]
            query = select(source).order_by(source.c.id).limit(batch_size).with_for_update()
            if last is not None:
                query = query.where(source.c.id > last)
            rows = connection.execute(query).mappings().all()
            if not rows:
                break
            for row in rows:
                value = row[spec.column]
                if spec.index_only:
                    if not value or not value.startswith("unregistered_pickup:h1:"):
                        continue
                    updated = _pickup_index(connection, row, previous_index_key)
                    counts["reindexed"] += 1
                else:
                    updated = _rotate(value, spec)
                    counts["rotated"] += value is not None
                params = {"id": row["id"], "value": json.dumps(updated) if spec.kind == "json" else updated}
                assignment = f"{column}=" + ("CAST(:value AS jsonb)" if spec.kind == "json" else ":value")
                if reindex and spec.index_column and not spec.index_only:
                    params["index"] = index_value(crypto.decrypt(value, field=spec.name), spec.name)
                    assignment += f",{quote(spec.index_column)}=:index"
                    counts["reindexed"] += value is not None
                connection.execute(text(f"UPDATE {table} SET {assignment} WHERE id=:id"), params)
            last = rows[-1]["id"]
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--reindex", action="store_true")
    parser.add_argument("--previous-index-key-file", type=Path,
                        help="검색키도 바꿀 때 이전 검색키(base64)를 담은 권한 600 파일")
    args = parser.parse_args()
    try:
        previous = None
        if args.previous_index_key_file:
            if args.previous_index_key_file.stat().st_mode & 0o077:
                raise ValueError("검색키 파일은 소유자만 읽을 수 있어야 해요")
            previous = base64.b64decode(args.previous_index_key_file.read_text().strip(), validate=True)
        with transaction() as connection:
            counts = rotate_database(connection, batch_size=args.batch_size, reindex=args.reindex,
                                     previous_index_key=previous)
        print(f"rotated={counts['rotated']} reindexed={counts['reindexed']}")
    except Exception:
        # SQL·파서·복호화 오류에도 값이나 키·경로를 출력하지 않아요.
        parser.exit(1, "개인정보 회전을 취소했어요. 키·스키마·원본 이력을 확인해 주세요.\n")


if __name__ == "__main__":
    main()
