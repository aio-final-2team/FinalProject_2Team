"""[제안] 담당 범위 자료만 검색하고 요청·카드 없이 호출 이력을 남겨요."""

from datetime import datetime

from sqlalchemy import text

from app.core import users
from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST
from app.core.staff_ask import respond, staff_offers
from app.modules.documents import calendar
from app.modules.documents.answer import other_child_names
from app.modules.memories.memories import care_notes_to_ask, load_allergy_notes
from app.modules.documents.ask_audit import staff_question
from app.modules.documents.documents import list_documents
from app.modules.documents.search import search_documents
from app.modules.requests.ports import open_care


def ask(user, question, writer=None, checker=None):
    docs = {d["id"]: d for d in list_documents(user, 1, 2147483647, "-created_at")["items"]}
    with transaction() as connection:
        rows = connection.execute(text("""
            SELECT ch.id,ch.document_id,ch.location,d.effective_from FROM document_chunks ch
            JOIN documents d ON (d.id,d.org_id)=(ch.document_id,ch.org_id)
            WHERE ch.org_id=:org AND ch.document_id=ANY(CAST(:ids AS uuid[]))
        """), {"org": user.org_id, "ids": list(docs)}).mappings().all()
        names = other_child_names(connection, dict(org_id=user.org_id, child_id=None))  # 한 아이의 요청이 아니라 명부 전체를 가려요
        named, kids, mine = None, [], []
        if user.role == "teacher":
            roster = connection.execute(text("""
                SELECT id,display_name,classroom_id,withdrawn_at FROM children WHERE org_id=:org ORDER BY id
            """), {"org": user.org_id}).mappings().all()
            classrooms = set(users.classroom_ids_of(user.id, connection=connection))
            mine = [row for row in roster if row["classroom_id"] in classrooms and row["withdrawn_at"] is None]
            mine_names = {row["display_name"] for row in mine}
            mentioned = {name for name in set(names)
                         if mask_child_names(question, [name], replacement="[아이]") != question}
            kids = [{"id": row["id"], "name": row["display_name"], "classroom_id": row["classroom_id"]}
                    for row in mine if row["display_name"] in mentioned]
            named = {"mine": sorted(mentioned & mine_names), "other": bool(mentioned - mine_names)}
    sources = {r["id"]: {"document_id": r["document_id"], "title": docs[r["document_id"]]["title"],
                          "location": r["location"] or "본문",
                          "effective_date": r["effective_from"]} for r in rows}

    def search(kind, query):
        return search_documents(user, str(user.org_id), kind, query, top_k=8, allowed_chunk_ids=sources)["chunks"]

    def allergies():
        if user.role != "teacher":
            return None
        with transaction() as connection:
            classrooms = users.classroom_ids_of(user.id, connection=connection)
            children = connection.execute(text("""
                SELECT id,display_name FROM children
                WHERE org_id=:org AND classroom_id=ANY(:classrooms) AND withdrawn_at IS NULL ORDER BY id
            """), {"org": user.org_id, "classrooms": classrooms}).mappings().all()
            rows = [{"child_name": row["display_name"],
                     "notes": load_allergy_notes(connection, user.org_id, row["id"], user.id)} for row in children]
        return [row for row in rows if row["notes"]]

    def notes():
        with transaction() as connection:
            return care_notes_to_ask(connection, user.org_id, [row["id"] for row in mine])

    offers = staff_offers(user, question, datetime.now(KST).date(), lambda start, end: calendar.listing(user, start, end)["items"],
                          sources, [d["id"] for d in docs.values() if d["classroom_ids"]], kids, bool(named and named["other"]))
    result = None
    try:
        with ai_run("request", "gather", org_id=user.org_id, target_type="staff_ask"):
            result = respond(question, search, sources, writer, checker, names, care=lambda: open_care(user),
                             allergies=allergies, notes=notes, named=named, offers=offers, role=user.role)
        return result
    finally:
        staff_question(user, question, result)
