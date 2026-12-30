"""T11 가상 원 자료(`data/fixtures/kg-demo-01`)를 DB `documents`·`document_chunks`·`document_classrooms`에 넣는다(T20).

저장소 루트에서 `PYTHONPATH=apps/api python -m db.seeds.documents`로 실행해요. 데모 시드(`db.seeds.demo`) 뒤에 써요.
- 적재 대상은 README 'T20 적재 규칙'의 다섯 폴더 Markdown 66개뿐이에요(README·알림장 데이터는 넣지 않음).
- 반 키는 시드 반으로 이어요: C4 → 만 4세 별빛반(`…0101`), C5 → 만 5세 햇님반(`…0102`). 시드에 없는 반(C3)만
  대상인 문서는 원 전체로 잘못 보이지 않게 넣지 않아요.
- 같은 내용(`content_sha256`)이 이미 있으면 건너뛰고, 현재 원 자료에 없는 옛 가상 문서는 superseded로 내려요.
  원 자료끼리 일부러 넣은 충돌(겨울방학 12/24 vs 12/26)은
  평가용이라 충돌 검사를 하지 않고 둘 다 사용 중(active)으로 넣어요.
"""

import json
from pathlib import Path

from sqlalchemy import text

from app.core.constants import MAX_DISPLAY_TITLE
from app.mock import seed
from agents.menu_book import Reading
from app.modules.documents import menu_check, menu_jobs
from app.modules.documents.parsing import parse_document

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "data" / "fixtures" / "kg-demo-01"
FOLDERS = ("notice", "schedule", "menu", "policy", "consult_timetable")
CLASSROOMS = {"C4": seed.CLASS_STAR, "C5": seed.CLASS_SUN}


def fixture_files() -> list[Path]:
    return [path for folder in FOLDERS for path in sorted((FIXTURES / folder).glob("*.md"))]


def booked(parsed, reading):
    """시연 식단은 미리 읽어 둔 결과(`menu/book.json`)를 써요. 원문 대조는 올린 자료와 같은 코드가 해요."""
    meta = parsed.meta
    data, positions, left = menu_check.source(meta.title, meta.effective_from, [(c.index, c.content) for c in parsed.chunks])
    return menu_check.check(data, positions, Reading.model_validate(reading), left=left)


def seed_documents(connection) -> dict[str, list[str]]:
    """넣은 문서 id·건너뛴 문서 id를 돌려줘요."""
    added, skipped = [], []
    readings = json.loads((FIXTURES / "menu/book.json").read_text(encoding="utf-8"))
    current_shas = []
    for path in fixture_files():
        parsed = parse_document(path.read_text(encoding="utf-8"))
        current_shas.append(parsed.content_sha256)
        meta = parsed.meta
        classrooms = [CLASSROOMS[key] for key in meta.classroom_keys if key in CLASSROOMS]
        if meta.classroom_keys and not classrooms:
            skipped.append(meta.id)
            continue
        display_title = (meta.title.strip()[:MAX_DISPLAY_TITLE].strip() or None) if meta.doc_type == "menu" else None
        document_id = connection.scalar(text("""
            INSERT INTO documents (org_id, title, display_title, doc_type, visibility, source, effective_from, status,
                                   ingest_status, content_sha256, is_virtual)
            VALUES (:org, :title, :display_title, :doc_type, :visibility, 'virtual', :effective_from, 'active',
                    'succeeded', :sha, true)
            ON CONFLICT (org_id, content_sha256) DO NOTHING
            RETURNING id
        """), {"org": seed.ORG, "title": meta.title, "display_title": display_title, "doc_type": meta.doc_type,
               "visibility": meta.visibility, "effective_from": meta.effective_from, "sha": parsed.content_sha256})
        if document_id is None:
            if display_title:
                connection.execute(text("""
                    UPDATE documents SET display_title=:display_title
                    WHERE org_id=:org AND content_sha256=:sha AND is_virtual=true AND display_title IS NULL
                """), {"org": seed.ORG, "sha": parsed.content_sha256, "display_title": display_title})
            skipped.append(meta.id)
            continue
        for classroom_id in classrooms:
            connection.execute(text("""
                INSERT INTO document_classrooms (document_id, classroom_id, org_id) VALUES (:d, :c, :org)
            """), {"d": document_id, "c": classroom_id, "org": seed.ORG})
        for chunk in parsed.chunks:
            connection.execute(text("""
                INSERT INTO document_chunks (document_id, org_id, chunk_index, location, content)
                VALUES (:d, :org, :i, :loc, :content)
            """), {"d": document_id, "org": seed.ORG, "i": chunk.index, "loc": chunk.location,
                   "content": chunk.content})
        if meta.id in readings:
            menu_jobs.insert(connection, seed.ORG, document_id, booked(parsed, readings[meta.id]))
        added.append(meta.id)
    connection.execute(text("""
        UPDATE documents SET status='superseded'
        WHERE org_id=:org AND is_virtual=true AND status='active'
          AND id <> ALL(CAST(:demo_ids AS uuid[]))
          AND content_sha256 <> ALL(CAST(:shas AS text[]))
    """), {"org": seed.ORG, "demo_ids": [seed.MENU, seed.NOTICE, seed.OLD_NOTICE], "shas": current_shas})
    # 새 판이 참조하는 가상 문서는 재시드 때 active로 복구하지 않아요.
    connection.execute(text("""
        UPDATE documents AS d SET status='active'
        WHERE d.org_id=:org AND d.is_virtual=true AND d.status='superseded'
          AND d.id <> ALL(CAST(:demo_ids AS uuid[]))
          AND d.content_sha256 = ANY(CAST(:shas AS text[]))
          AND NOT EXISTS (SELECT 1 FROM documents n WHERE n.org_id=d.org_id AND n.supersedes_id=d.id)
    """), {"org": seed.ORG, "demo_ids": [seed.MENU, seed.NOTICE, seed.OLD_NOTICE], "shas": current_shas})
    # demo 시드의 날짜 없는 대역 자료는 실제 가상 원 자료가 들어오면 지난 판으로 내려요.
    # 같이 사용 중이면 "오늘 점심 메뉴"에 식단표가 둘 검색돼 '자료마다 내용이 달라요'가 나와요.
    if current_shas:
        connection.execute(text("""
            UPDATE documents SET status='superseded'
            WHERE org_id=:org AND status='active' AND id = ANY(CAST(:standins AS uuid[]))
        """), {"org": seed.ORG, "standins": [seed.MENU, seed.NOTICE]})
    seed_events(connection)
    return {"added": added, "skipped": skipped}


def seed_events(connection):
    """원장이 확인한 원 일정(seed.DEMO_EVENTS)을 넣어요. 출처 자료가 없으면 그 일정은 건너뛰어요."""
    for document_title, title, day, end, closed in seed.DEMO_EVENTS:
        connection.execute(text("""
            INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,kind,confirmed_by)
            SELECT :org,d.id,:title,:day,:end,:closed,CASE WHEN :closed THEN 'period' ELSE 'event' END,:director FROM documents d
            WHERE d.org_id=:org AND d.title=:document AND d.status='active'
              AND EXISTS (SELECT 1 FROM users WHERE id=:director AND org_id=:org)
            ORDER BY d.created_at DESC,d.id LIMIT 1
            ON CONFLICT (org_id,document_id,date,title) WHERE status='confirmed' DO NOTHING
        """), {"org": seed.ORG, "document": document_title, "title": title, "day": day, "end": end,
               "closed": closed, "director": seed.DIRECTOR})


def seed_vectors(connection, org_id=seed.ORG):
    """전역 fill_missing은 업로드까지 처리하므로 가상 원 시드 조각으로 한정해요."""
    from app.modules.documents import embedding

    rows = connection.execute(text("""
        SELECT c.id,c.content FROM document_chunks c JOIN documents d ON (d.id,d.org_id)=(c.document_id,c.org_id)
        WHERE d.org_id=:org AND d.source='virtual' AND d.is_virtual AND d.uploaded_by IS NULL
          AND c.embedding IS NULL ORDER BY c.id
    """), {"org": org_id}).all()
    if not rows:
        return
    vectors = embedding.embed([row.content for row in rows])
    if len(vectors) != len(rows) or any(len(v) != 1024 for v in vectors):
        print(f"가상 문서 조각 {len(rows)}개 벡터 보류. EMBEDDING_MODEL과 모델 설치를 확인해 주세요.")
        return
    connection.execute(text("""
        UPDATE document_chunks SET embedding=CAST(:vector AS vector),embedding_model=:model,embedding_version=:version
        WHERE id=:id AND org_id=:org AND embedding IS NULL AND content=:content
    """), [{"id": row.id, "org": org_id, "content": row.content, "vector": str(vector),
            "model": embedding.MODEL, "version": embedding.VERSION} for row, vector in zip(rows, vectors, strict=True)])


if __name__ == "__main__":
    from app.core.db import transaction

    with transaction() as connection:
        result = seed_documents(connection)
        seed_vectors(connection)
    print(f"원 자료 적재: {len(result['added'])}개 넣음, 건너뜀 {result['skipped']}")
