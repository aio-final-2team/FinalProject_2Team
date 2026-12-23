"""[제안] 담당 범위 자료만 검색하고 요청·카드 없이 호출 이력을 남겨요."""

from sqlalchemy import text

from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.staff_ask import respond
from app.modules.documents.answer import other_child_names
from app.modules.documents.ask_audit import staff_question
from app.modules.documents.documents import list_documents
from app.modules.documents.search import search_documents
from app.modules.requests.care import listing as care_requests


def ask(user, question, writer=None, checker=None):
    docs = {d["id"]: d for d in list_documents(user, 1, 2147483647, "-created_at")["items"]}
    with transaction() as connection:
        rows = connection.execute(text("""
            SELECT ch.id,ch.document_id,ch.location,d.effective_from FROM document_chunks ch
            JOIN documents d ON (d.id,d.org_id)=(ch.document_id,ch.org_id)
            WHERE ch.org_id=:org AND ch.document_id=ANY(CAST(:ids AS uuid[]))
        """), {"org": user.org_id, "ids": list(docs)}).mappings().all()
        names = other_child_names(connection, dict(org_id=user.org_id, child_id=None))  # 한 아이의 요청이 아니라 명부 전체를 가려요
    sources = {r["id"]: {"document_id": r["document_id"], "title": docs[r["document_id"]]["title"],
                          "location": r["location"] or "본문",
                          "effective_date": r["effective_from"]} for r in rows}

    def search(kind, query):
        return search_documents(user, str(user.org_id), kind, query, top_k=8, allowed_chunk_ids=sources)["chunks"]

    result = None
    try:
        with ai_run("request", "gather", org_id=user.org_id, target_type="staff_ask"):
            result = respond(question, search, sources, writer, checker, names,
                             care=lambda: [row for status in ("received", "assigned")
                                           for row in care_requests(user, None, status, 1, 100, "created_at")["items"]])
        return result
    finally:
        staff_question(user, question, result)
