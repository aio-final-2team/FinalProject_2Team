"""기존 백엔드 부품을 호출하는 MCP 입구. 검색·권한·카드·상태 전이는 기존 부품을 불러요."""

from app.core.pii_fields import event_write, pii_json

import json

from sqlalchemy import text

from app import backend
from app.core.config import settings
from app.core.errors import ApiError


def transaction():
    from app.core.db import transaction as begin
    return begin()


def request(user, request_id, connection=None):
    if settings.data_backend == "mock":
        with backend.users._lock:
            return vars(backend.users.request_in_scope(user, request_id)).copy()
    from app.core.scope import request_in_scope
    return dict(request_in_scope(user, request_id, connection=connection))


def search(user, args, req):
    classroom = req["classroom_id"] if req else None
    if str(user.org_id) != args["kindergarten_id"]:
        raise ApiError(404, "NOT_FOUND")
    if settings.data_backend != "mock":
        return backend.document_search.search_documents(user, **args, classroom_id=classroom, top_k=5)
    store = backend.users
    with store._lock:
        classes = {child.classroom_id for child in store.children_of(user.id)} if user.role == "parent" else None
        if classes is not None and classroom is not None and classroom not in classes:
            raise ApiError(404, "NOT_FOUND")
        docs = {}
        for doc in store.state().documents.values():
            targets = store.state().document_classrooms.get(doc.id, [])
            if (doc.org_id != user.org_id or doc.status != "active" or doc.ingest_status != "succeeded"
                    or (doc.effective_to is not None and doc.effective_to < store.now().date())):
                continue
            if classes is not None and (doc.visibility not in ("parents", "all") or (targets and not classes.intersection(targets))):
                continue
            if classroom is None or not targets or classroom in targets:
                docs[doc.id] = doc
        chunks = [c for c in store.state().chunks.values() if c.document_id in docs and c.org_id == user.org_id]
        return {"chunks": backend.document_search.search_chunks(docs, chunks, args["doc_type"], args["query"], top_k=5)}


def _check(req, args, cards):
    if req["type"] != args["request_type"]:
        raise ApiError(422, "VALIDATION_FAILED")
    if req["status"] in ("completed", "rejected"):
        raise ApiError(409, "INVALID_TRANSITION")
    opened = [c for c in cards if c["status"] not in ("done", "rejected")]
    return next((c for c in opened if c["kind"] == "director_report"), next(iter(opened), None))


def create(user, request_id, args):
    mock = settings.data_backend == "mock"
    store = backend.users
    with (store._lock if mock else transaction()) as connection:
        req = request(user, request_id, None if mock else connection)
        if mock:
            cards = [vars(c) for c in store.cards_of(request_id)]
        else:
            req = backend.request_actions._lock(connection, request_id)
            cards = connection.execute(pii_json("SELECT * FROM cards WHERE request_id=:id ORDER BY created_at,id", reads=('cards.check_result', 'cards.draft')),
                                       {"id": request_id}).mappings().all()
        old = _check(req, args, cards)
        if old:
            return {"card_id": str(old["id"]), "deduped": True}
        draft = {"summary": args["summary"]}
        if mock:
            row = store.get_request(request_id)
            row.topic_key, row.urgency = args["topic_key"], args["urgency"]
            row.assignee_id = store.homeroom_teacher(row.classroom_id)
            card = store._new_card(row, "reply_draft", row.assignee_id, draft)
            # 기존 인계 경로처럼 원장이 없는 원은 원장 보고를 건너뛰고 담임 카드로만 넘겨요.
            if args["escalate_to_director"] and store.director_of(row.org_id):
                card = backend.cards.report(row)
                store.set_request_status(row, "escalated", action="escalated", card=card, reason="create_card")
            else:
                store.set_request_status(row, "awaiting_review", action="checked", card=card)
            return {"card_id": str(card.id)}
        from app.modules.requests.agent_stub import homeroom_teacher, new_card, save_fields, escalate_request, open_director_report
        from app.modules.requests.events import set_status
        teacher = homeroom_teacher(connection, req)
        # 분류의 위험 값은 그대로 보존해요. MCP는 주제·긴급도만 받아요.
        fields = {key: req[key] for key in ("risk_level", "risk_category")}
        fields.update(topic_key=args["topic_key"], urgency=args["urgency"])
        save_fields(connection, req, fields, teacher)
        card = new_card(connection, req, "reply_draft", teacher, draft)
        director = connection.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
        """), {"org": user.org_id}) if args["escalate_to_director"] else None
        # 기존 인계 경로(_handoff·run_request)처럼 원장이 없는 원은 원장 보고를 건너뛰어요.
        if director:
            escalate_request(connection, req, director, reason="create_card", draft=draft)
            card = open_director_report(connection, req)
        else:
            set_status(connection, req, "awaiting_review", action="checked", card=card)
        return {"card_id": str(card["id"])}


def event(user, req, card_id, action, detail):
    if settings.data_backend == "mock":
        store = backend.users
        with store._lock:
            store.add_event(store.get_request(req["id"]) if req else None, action,
                            card=store.state().cards.get(card_id),
                            actor_type="user", actor_id=user.id, agent_name="mcp",
                            **({"org_id": user.org_id} if req is None and card_id is None else {}), **detail)
        return
    with transaction() as connection:
        event_write(connection, """
            INSERT INTO events(org_id,request_id,card_id,actor_type,actor_id,agent_name,action,detail,secure_detail)
            VALUES (:org,:request,:card,'user',:actor,'mcp',:action,CAST(:detail AS jsonb),:secure_detail)
        """, {"org": user.org_id, "request": req["id"] if req else None, "card": card_id,
               "actor": user.id, "action": action, "detail": json.dumps(detail, ensure_ascii=False)})
