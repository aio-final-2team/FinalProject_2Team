"""앱 쓰기를 멈춘 동안 SSOT의 DB 값을 현재 키로 회전해요. 미디어는 pii_media가 맡아요."""

import argparse
import base64
import hashlib
import hmac
import json
from pathlib import Path

from sqlalchemy import MetaData, Table, select, text, tuple_, inspect
from sqlalchemy.exc import SQLAlchemyError

from app.core import field_crypto as crypto
from app.core.db import transaction
from app.core.pii_fields import FIELDS, index_value, decode_value, encode_value, event_query


def _pickup_index(connection, row, previous_index_key, cache):
    # 요청별로 당시 이력을 한 번 읽고 이전/현재 검색값을 함께 계산해요.
    request = (row["org_id"], row["request_id"])
    if request not in cache:
        candidates = {}
        for detail in connection.scalars(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE org_id=:org AND request_id=:request ORDER BY id"""),
            {"org": request[0], "request": request[1]}):
            snapshot = detail.get('pickup_snapshot')
            if not detail.get('unregistered_pickup') or not isinstance(snapshot, dict):
                continue
            identity = json.dumps([snapshot.get("pickup_name"), snapshot.get("pickup_relation")],
                                  ensure_ascii=False, separators=(",", ":"))
            source = f"{row['request_id']}:{identity}"
            digest = crypto.blind_index(source, field="notifications.dedupe_key", normalize=str)
            old = hmac.new(previous_index_key, f"notifications.dedupe_key\x00{source}".encode(),
                           hashlib.sha256).hexdigest() if previous_index_key else digest
            for token in (digest, old):
                candidates["unregistered_pickup:h1:" + token] = "unregistered_pickup:h1:" + digest
        cache[request] = candidates
    if row["dedupe_key"] not in cache[request]:
        raise RuntimeError("미등록 인계자 중복키의 원본 이력이 없어요")
    return cache[request][row["dedupe_key"]]


def _rotate(value, spec, *, verify=False):
    if value is None:
        return None
    if spec.kind == "bytes":
        plain = crypto.decrypt_bytes(bytes(value), field=spec.name)
        return None if verify else crypto.encrypt_bytes(plain, field=spec.name)
    transform = crypto.decrypt if verify else crypto.rotate
    if spec.kind == "json":
        if "*" in spec.json_keys:
            plain = decode_value(value, spec)
            return None if verify else encode_value(plain, spec)
        def walk(node):
            if isinstance(node, list):
                return [walk(item) for item in node]
            if isinstance(node, dict):
                return {key: transform(item, field=spec.name) if key in spec.json_keys and isinstance(item, str)
                        else walk(item) for key, item in node.items()}
            return node
        return walk(value)
    return transform(value, field=spec.name)


def rotate_database(connection, *, batch_size=500, reindex=False, previous_index_key=None, verify=False):
    """호출자가 트랜잭션을 소유해요. 완료 전 예외는 전체 변경을 취소해야 해요."""
    crypto.keyring()
    if verify and (reindex or previous_index_key is not None):
        raise ValueError("읽기 전용 검증은 검색키 변경과 함께 실행할 수 없어요")
    if batch_size < 1 or (previous_index_key is not None and (len(previous_index_key) != 32 or not reindex)):
        raise ValueError("배치 크기·이전 검색키 설정을 확인해 주세요")
    for spec in FIELDS:
        if spec.index_only and spec.name != "notifications.dedupe_key":
            error = NotImplementedError("등록되지 않은 단방향 개인정보 필드예요")
            error.pii_category, error.pii_target = "설정", spec.name
            raise error
    tables = sorted({spec.table for spec in FIELDS} | ({"events"} if reindex else set()))
    # legacy 저장소는 최초 그래프 실행 때 생겨 아직 없을 수 있어요.
    optional = {"checkpoints", "checkpoint_blobs", "checkpoint_writes"}
    tables = [name for name in tables if name not in optional or inspect(connection).has_table(name)]
    quote = connection.dialect.identifier_preparer.quote_identifier
    # 운영 중 쓰기와 섞여 옛 검색키·새 검색키가 공존하지 않도록 같은 순서로 표를 잠가요.
    if not verify:
        connection.execute(text("LOCK TABLE " + ",".join(quote(t) for t in tables) + " IN SHARE ROW EXCLUSIVE MODE"))
    metadata = MetaData()
    reflected = {name: Table(name, metadata, autoload_with=connection, resolve_fks=False) for name in tables}
    counts = {"verified": 0} if verify else {"rotated": 0, "reindexed": 0}
    pickup_cache = {}
    for spec in FIELDS:
        if spec.table not in reflected or (spec.index_only and not reindex):
            continue
        try:
            table, column = quote(spec.table), quote(spec.column)
            last = None
            while True:
                source = reflected[spec.table]
                keys = list(source.primary_key.columns)
                query = select(source).order_by(*keys).limit(batch_size)
                if not verify:
                    query = query.with_for_update()
                if last is not None:
                    query = query.where(tuple_(*keys) > tuple_(*last))
                rows = connection.execute(query).mappings().all()
                if not rows:
                    break
                for row in rows:
                    value = row[spec.column]
                    if value is None:
                        continue
                    if verify:
                        _rotate(value, spec, verify=True)
                        counts["verified"] += 1
                        continue
                    if spec.index_only:
                        if not value or not value.startswith("unregistered_pickup:h1:"):
                            continue
                        updated = _pickup_index(connection, row, previous_index_key, pickup_cache)
                        counts["reindexed"] += 1
                    else:
                        updated = _rotate(value, spec)
                        counts["rotated"] += value is not None
                    params = {**{f"pk_{key.name}": row[key.name] for key in keys}, "value": json.dumps(updated) if spec.kind == "json" else updated}
                    assignment = f"{column}=" + ("CAST(:value AS jsonb)" if spec.kind == "json" else ":value")
                    if reindex and spec.index_column and not spec.index_only:
                        params["index"] = index_value(decode_value(value, spec), spec.name)
                        assignment += f",{quote(spec.index_column)}=:index"
                        counts["reindexed"] += value is not None
                    predicate = " AND ".join(f"{quote(key.name)}=:pk_{key.name}" for key in keys)
                    connection.execute(text(f"UPDATE {table} SET {assignment} WHERE {predicate}"), params)
                last = tuple(rows[-1][key.name] for key in keys)
        except Exception as exc:
            exc.pii_target = spec.name
            exc.pii_category = "DB" if isinstance(exc, SQLAlchemyError) else ("원본이력" if spec.index_only else "복호화")
            raise
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--reindex", action="store_true")
    parser.add_argument("--verify", action="store_true", help="값을 쓰지 않고 전체 복호화만 검증해요")
    parser.add_argument("--previous-index-key-file", type=Path,
                        help="검색키도 바꿀 때 이전 검색키(base64)를 담은 권한 600 파일")
    args = parser.parse_args()
    category = "설정"
    try:
        crypto.keyring()
        if args.batch_size < 1:
            raise ValueError("배치 크기는 양수여야 해요")
        previous = None
        if args.previous_index_key_file:
            category = "권한"
            if args.previous_index_key_file.stat().st_mode & 0o077:
                raise ValueError("검색키 파일은 소유자만 읽을 수 있어야 해요")
            previous = base64.b64decode(args.previous_index_key_file.read_text().strip(), validate=True)
        category = "설정"
        if previous is not None and (len(previous) != 32 or not args.reindex):
            raise ValueError("이전 검색키 설정을 확인해 주세요")
        category = "DB"
        with transaction() as connection:
            counts = rotate_database(connection, batch_size=args.batch_size, reindex=args.reindex,
                                     previous_index_key=previous, verify=args.verify)
        print(" ".join(f"{key}={value}" for key, value in counts.items()))
    except Exception as exc:
        # SQL·파서·복호화 오류에도 값이나 키·경로를 출력하지 않아요.
        parser.exit(1, "개인정보 회전을 취소했어요. "
                    f"범주={getattr(exc, 'pii_category', category)} 예외={type(exc).__name__} "
                    f"대상={getattr(exc, 'pii_target', '-')}\n")


if __name__ == "__main__":
    main()
