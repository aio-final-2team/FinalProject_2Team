"""사건 DB 설치와 실행기에서 주입하는 외부 변화만 다뤄요."""

from datetime import datetime
from pathlib import Path

from sqlalchemy import bindparam, text

from app.core.constants import CONSENT_VERSION
from app.core.pii_fields import pii_json
from app.mock import seed
from app.modules.documents.parsing import parse_document


def install(engine):
    sql = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    # 뷰 정의에 현재 약관 버전을 SQL 문자열 리터럴로 고정해요. 동의 행은 매번 다시 읽어요.
    with engine.begin() as conn:
        conn.execute(text(sql).bindparams(bindparam("consent_version", CONSENT_VERSION, literal_execute=True)))


def _notice(conn, fixtures, delayed):
    path = fixtures.ROOT / "data/fixtures/kg-demo-01/notice/NT-2026-36.md"
    source = parse_document(path.read_text(encoding="utf-8"))
    changed = []
    for chunk in source.chunks:
        original = chunk.content
        shifted = original.replace("2026-12-10(목)", "2026-12-11(금)")
        shifted = shifted.replace("12/10(목)", "12/11(금)").replace("12/10 급식", "12/11 급식")
        before, after = (original, shifted) if delayed else (shifted, original)
        row, content = conn.execute(pii_json("""
            SELECT c.id,c.content FROM design_b.document_chunks c
            JOIN design_b.documents d ON (d.id,d.org_id)=(c.document_id,c.org_id)
            WHERE d.org_id=:org AND d.content_sha256=:sha AND d.doc_type='notice'
              AND c.chunk_index=:idx FOR UPDATE
        """, reads=("document_chunks.content",)), dict(org=seed.ORG, sha=source.content_sha256, idx=chunk.index)).one()
        if content != before:
            raise ValueError("변경 전 통신문이 달라요")
        conn.execute(pii_json("UPDATE design_b.document_chunks SET content=:after WHERE id=:id",
                              writes={"after": "document_chunks.content"}), dict(after=after, id=row))
        changed.append(row)
    return {"document": source.meta.id, "chunks": changed, "date": "2026-12-11" if delayed else "2026-12-10"}


def _recital_notice(conn, action):
    before, after = "재롱잔치는 12/18(금)", "재롱잔치는 12/17(목)"
    if action == "recital_confirm":
        before, after = after, before
    elif action == "weekday_error":
        before, after = "크리스마스 행사는 12/23(수)", "크리스마스 행사는 12/23(목)"
    content = conn.scalar(pii_json("SELECT content FROM design_b.document_chunks WHERE org_id=:org AND id=30 FOR UPDATE",
                                   reads=("document_chunks.content",)), dict(org=seed.ORG))
    if content is None or before not in content:
        raise ValueError("변경 전 행사 문구가 없어요")
    chunk = conn.scalar(pii_json("UPDATE design_b.document_chunks SET content=:after WHERE org_id=:org AND id=30 RETURNING id",
                                 writes={"after": "document_chunks.content"}), dict(org=seed.ORG, after=content.replace(before, after)))
    if action == "pending_correction":
        conn.execute(pii_json("""
            UPDATE design_b.cards SET draft=CAST(:draft AS jsonb)
            WHERE org_id=:org AND id='bd3521c2-dd34-53b4-8210-3ccc9fe11524'
              AND kind='reply_draft' AND status='pending' RETURNING id
        """, writes={"draft": "cards.draft"}), dict(org=seed.ORG,
            draft={"purpose": "correction", "text": "재롱잔치 12/17과 12/18 불일치, 원장 확인 후 정정 예정"})).scalar_one()
    return {"document": "NT-2026-34", "chunks": [chunk], "before": before, "after": after}


def apply_action(engine, action, scope, history):
    """단계에 합칠 필드만 반환해요. human이 있으면 그 단계의 처리가 끝나요."""
    if not action:
        return {}
    if action == "teacher_confirm":
        slots = (slot for step in history for card in step.get("cards", []) if card["kind"] == "consult_slots"
                 and card["child_id"] == scope.child_id and card["classroom_id"] == scope.classroom_id
                 for slot in card["draft"]["slots"] if datetime.fromisoformat(slot["start"]) > scope.now)
        return {"human": action, "selected": next(slots, None)}
    with engine.begin() as conn:
        if action in ("notice_shift", "director_confirm"):
            notice = _notice(conn, scope.fixtures, action == "notice_shift")
        elif action in ("recital_shift", "recital_confirm", "weekday_error", "pending_correction"):
            notice = _recital_notice(conn, action)
        elif action == "face_withdrawn":
            conn.execute(text("""
                DELETE FROM public.user_consents WHERE org_id=:org AND user_id=:parent
                  AND item='child_face' RETURNING id
            """), dict(org=seed.ORG, parent=seed.demo_id("4503"))).scalar_one()
            return {"action": action}
        else:
            raise ValueError("등록되지 않은 사건이에요")
    if action in ("director_confirm", "recital_confirm"):
        return {"notice": notice, "human": action}
    return {"notice": notice}
