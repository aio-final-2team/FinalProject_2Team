"""묶음별 가상 자료를 기본 시드가 끝난 템플릿에만 추가해요."""

import json
import re
from unittest.mock import patch

from app.core.pii_fields import codec_row
from sqlalchemy import text

# daily_notes → requests → cards → slots → bookings 순으로 외래 키를 만족해요.
TABLES = (
    "rooms", "daily_records", "daily_notes", "requests", "request_messages", "cards",
    "staff_busy_blocks", "consultation_slots", "consultation_bookings",
    "class_photos", "class_photo_faces", "memories", "saved_answers",
)


def parts(folder):
    def number(path):
        match = re.search(r"\d+", path.name)
        return (int(match[0]) if match else 0, path.name)

    return sorted((p for p in (folder / "parts").glob("*") if p.is_dir()), key=number)


def documents_in(folder):
    return [path for part in parts(folder) for path in sorted((part / "seed/docs").glob("*.md"))]


def add_transcripts(folder, scripts):
    for part in parts(folder):
        for path in sorted((part / "seed/transcripts").glob("*.txt")):
            if path.stem in scripts:
                raise ValueError(f"대본 키 중복 {path.stem}")
            scripts[path.stem] = path.read_text(encoding="utf-8").rstrip("\n")


def insert_rows(conn, rows):
    if unknown := rows.keys() - set(TABLES):
        raise ValueError(f"지원하지 않는 시드 표 {sorted(unknown)}")
    for table in TABLES:
        for row in rows.get(table, []):
            if table == "saved_answers":
                from app.modules.documents import embedding

                vector, = embedding.embed([embedding.masked(conn, row["org_id"], row["question"])])
                row = dict(row, question_embedding=str(vector), embedding_model=embedding.MODEL,
                           embedding_version=embedding.VERSION)
            if not row or not all(re.fullmatch("[a-z][a-z0-9_]*", key) for key in row):
                raise ValueError(f"{table} 열 이름을 확인해 주세요")
            # 제공한 열만 지정해 DB 기본값을 살리고 범위·UUID·jsonb 등은 표의 실제 형으로 읽어요.
            columns = ", ".join(f'"{key}"' for key in row)
            conn.execute(text(f"""
                INSERT INTO {table} ({columns}) OVERRIDING SYSTEM VALUE
                SELECT {columns} FROM jsonb_populate_record(NULL::{table}, CAST(:data AS jsonb))
            """), {"data": json.dumps(codec_row(row, table), ensure_ascii=False)})


def apply(conn, folder):
    from db.seeds import documents

    if paths := documents_in(folder):
        # 원본 파일도 함께 넘겨 기존 문서가 구판으로 내려가지 않게 해요. 같은 SHA는 건너뛰어요.
        with patch.object(documents, "fixture_files", return_value=documents.fixture_files() + paths):
            added = documents.seed_documents(conn)["added"]
        if len(set(added)) != len(paths):
            raise ValueError(f"추가 문서 누락 또는 코드 중복 {added}")
        documents.seed_vectors(conn)
    for part in parts(folder):
        path = part / "seed/rows.json"
        if path.exists():
            insert_rows(conn, json.loads(path.read_text(encoding="utf-8")))
