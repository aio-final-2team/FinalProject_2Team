"""문서 업로드·조각·근거의 메모리 구현."""

from hashlib import sha256
from pathlib import PurePath
from uuid import uuid4

from app.core import config
from app.core.errors import ApiError
from app.core.document_withdraw import WITHDRAWN, check_document_target, own_digest
from app.core.document_text import IMAGE_SUFFIXES, UNREAD_DOCUMENT, extract_text
from app.modules.documents.parsing import DocumentFormatError, split_chunks
from app.modules.documents.public_title import new_display_title, public_title
from app.mock import store
from app.mock.records import Document, Chunk, Evidence


def daily_note_chunks(req, days=()):
    from agents.graphs.answer import note_chunk
    child = store.state().children.get(req.get("child_id"))
    if (req["type"] != "inquiry" or not child or child.org_id != req["org_id"]
            or req["requester_id"] not in child.guardian_ids or not (days or req.get("source_note_id"))):
        return []
    today = store.now().date()
    rows = sorted((n for n in store.state().notes.values() if n.org_id == req["org_id"] and n.child_id == child.id
                   and n.status == "sent" and (n.note_date in days or n.id == req.get("source_note_id")) and n.note_date <= today),
                  key=lambda n: (n.note_date, n.id), reverse=True)[:3]
    return [chunk for row in rows if (chunk := note_chunk(row.id, row.note_date, row.content))]


def _staff_sees(user, document_id):
    targets = store.state().document_classrooms.get(document_id, [])
    return user.role != "teacher" or not targets or bool(set(targets).intersection(store.classroom_ids_of(user.id)))


def in_scope(user, document_id):
    doc = store.state().documents.get(document_id)
    targets = store.state().document_classrooms.get(document_id, [])
    if doc is None or doc.org_id != user.org_id or not _staff_sees(user, document_id) or (user.role == "parent" and (
            doc.status != "active" or doc.visibility == "staff" or targets and not set(targets).intersection(
                c.classroom_id for c in store.children_of(user.id)))):
        store.deny(user)
    return doc


def visible(user):
    if user.role == "parent":
        # 상세(in_scope)와 같은 범위에서 통신문·식단표만, 적재가 끝난 것만 보여요.
        classes = {c.classroom_id for c in store.children_of(user.id)}
        return [d for d in store.state().documents.values() if d.org_id == user.org_id and d.status == "active"
                and d.ingest_status == "succeeded" and d.visibility != "staff" and d.doc_type in ("notice", "menu")
                and (not store.state().document_classrooms.get(d.id)
                     or classes.intersection(store.state().document_classrooms[d.id]))]
    allowed = set(store.classroom_ids_of(user.id))
    return [d for d in store.state().documents.values() if d.org_id == user.org_id and not d.content_sha256.endswith(WITHDRAWN) and (user.role == "director"
            or not store.state().document_classrooms.get(d.id)
            or allowed.intersection(store.state().document_classrooms[d.id]))]


def list_documents(user, page, size, sort):
    with store._lock:
        items = sorted(visible(user), key=lambda doc: doc.created_at, reverse=sort.startswith("-"))
        return {"items": [view(doc, parent=user.role == "parent") for doc in items[(page-1)*size:page*size]],
                "total": len(items), "page": page, "size": size}


def discard_failed(user, document_id):
    with store._lock:
        doc = store.state().documents.get(document_id)
        if doc and doc.org_id == user.org_id and doc.ingest_status == "failed":
            del store.state().documents[document_id]
            store.state().document_classrooms.pop(document_id, None)


def chunks(doc):
    return [c for c in store.state().chunks.values() if c.document_id == doc.id]


def add_chunks(doc, text):
    # shortcut: 텍스트 길이로만 조각을 나눔, 실제 적재 작업에서 문서 파서로 교체
    for index, offset in enumerate(range(0, max(len(text), 1), 500)):
        chunk = Chunk(store.state().next_int(), doc.org_id, doc.id, index, f"{index + 1}쪽", text[offset:offset+500])
        store.state().chunks[chunk.id] = chunk


def upload(user, filename, data, doc_type, visibility, classroom_ids, effective_from, replaces_document_id,
           display_title=None):
    with store._lock:
        for classroom_id in classroom_ids:
            store.classroom_in_scope(user, classroom_id)
        old = in_scope(user, replaces_document_id) if replaces_document_id else None
        check_document_target(user, classroom_ids, store.state().document_classrooms.get(old.id, []) if old else None)
        digest = sha256(data).hexdigest()
        def same():
            return next((d for d in store.state().documents.values()
                         if d.org_id == user.org_id and d.content_sha256 == digest), None)

        existing = same()
        if existing and not _staff_sees(user, existing.id):
            digest = own_digest(digest, classroom_ids)
            existing = same()
        if existing:
            return in_scope(user, existing.id), False
        if old and old.status != "active":
            raise ApiError(409, "INVALID_TRANSITION")
        message = None
        try:
            if "[실패]" in filename:
                raise DocumentFormatError("자료를 읽지 못했어요.")
            content = extract_text(filename, data)
            if not content and PurePath(filename).suffix.lower() in IMAGE_SUFFIXES:
                raise DocumentFormatError(UNREAD_DOCUMENT)
        except DocumentFormatError as error:
            message = str(error)
        failed = message is not None
        doc = Document(uuid4(), user.org_id, filename, doc_type, visibility, digest, effective_from, store.now(),
                       source="uploaded", supersedes_id=old.id if old and not failed else None, uploaded_by=user.id,
                       ingest_status="failed" if failed else "succeeded",
                       display_title=new_display_title(display_title, filename))
        store.state().documents[doc.id] = doc
        store.state().document_classrooms[doc.id] = classroom_ids
        check_events = config.settings.agent_design == "a" and doc_type in ("schedule", "notice")
        if old and not failed:
            old.status = "superseded"
        if failed:
            store.add_event(None, "tool_failed", org_id=user.org_id, document_id=doc.id,
                            code="UPSTREAM_UNAVAILABLE", message=message)
        elif check_events:
            for part in split_chunks(content):
                chunk = Chunk(store.state().next_int(), doc.org_id, doc.id, part.index, part.location, part.content)
                store.state().chunks[chunk.id] = chunk
        else:
            add_chunks(doc, content)
        if old and old.status == "superseded":
            from app.mock.calendar import carry_events, sync_reminders
            carry_events(user.org_id, old.id, doc.id, rooms=classroom_ids)
            sync_reminders(user.org_id)
        return doc, True


def rename(user, document_id, display_title):
    with store._lock:
        doc = in_scope(user, document_id)
        if user.role == "teacher" and not store.state().document_classrooms.get(doc.id):
            raise ApiError(403, "FORBIDDEN_ROLE")
        if doc.ingest_status != "succeeded":
            raise ApiError(409, "INVALID_TRANSITION")
        doc.display_title = display_title
        return doc


def view(doc, *, include_chunks=False, parent=False):
    error = next((e.detail for e in reversed(store.state().events)
                  if e.action == "tool_failed" and e.detail.get("document_id") == doc.id), None)
    item = {"id": doc.id, "title": doc.title, "display_title": doc.display_title,
            "doc_type": doc.doc_type, "visibility": doc.visibility,
            "classroom_ids": store.state().document_classrooms.get(doc.id, []), "status": doc.status,
            "effective_from": doc.effective_from, "effective_to": doc.effective_to,
            "ingest_status": doc.ingest_status, "supersedes_id": doc.supersedes_id,
            "conflicts": [], "chunk_count": len(chunks(doc)),
            "error": {k: error[k] for k in ("code", "message")} if error and doc.ingest_status == "failed" else None}
    if parent:
        item["title"] = public_title(doc.doc_type, doc.effective_from)
    if include_chunks:
        from agents.guardrails.injection import suspicious_chunk

        item["chunks"] = [{"index": c.chunk_index, "location": c.location, "content": c.content,
                           "suspicious": suspicious_chunk(c.content)}
                          for c in sorted(chunks(doc), key=lambda c: c.chunk_index)]
    return item


# 모의에는 식단 장부가 없어요. 확인할 식단과 읽기 작업이 없는 것으로 답해요.
def menu_review(user, doc):
    return None


def menu_job(org_id, document_id):
    return None


# 모의는 AI로 자료를 맞춰 보지 않아요. 다르게 적힌 곳과 다시 맞춰 볼 자료가 없는 것으로 답해요.
def comparison(user, doc):
    return {"comparison": None, "checking": []}


def event_job(org_id, document_id):
    return None


def event_review(user, doc):
    return None


def compare_job(org_id, document_id):
    return None


def choose_conflict(user, document_id, check_id, choice):
    raise ApiError(404, "NOT_FOUND")


def compare_again(user, document_id):
    in_scope(user, document_id)
    raise ApiError(409, "INVALID_TRANSITION")


def meals(user, first, last, child_id, classroom_id):
    return {"items": []}


def confirm_menu(user, document_id, change):
    raise ApiError(404, "NOT_FOUND")


def answer_menu(user, document_id, change):
    raise ApiError(404, "NOT_FOUND")


def prepare_questions(org_id):
    """대역에는 식단 장부가 없어 준비할 물음도 없다."""


def attach_evidence(card):
    req = store.state().requests[card.request_id]
    notes = daily_note_chunks(req.__dict__)
    if notes:
        card.draft["note_evidence"] = [{k: notes[0][k] for k in ("chunk_id", "source", "note_id", "note_date", "title", "quote")}]
        if card.draft.get("text"):
            card.draft["text"] = notes[0]["quote"]
        card.draft["no_evidence"] = False
        return
    docs = [d for d in store.state().documents.values() if d.org_id == req.org_id and d.status == "active"
            and d.effective_from <= store.now().date() and (not d.effective_to or d.effective_to >= store.now().date())
            and (not store.state().document_classrooms.get(d.id)
                 or req.classroom_id in store.state().document_classrooms[d.id])]
    if docs:
        chunk = next(iter(chunks(docs[0])), None)
        if chunk:
            store.state().evidence.append(Evidence(card.id, card.org_id, chunk.id, 1, chunk.content[:120]))
    card.draft["no_evidence"] = not any(e.card_id == card.id for e in store.state().evidence)


def evidence(card, parent=False):
    result = []
    for link in sorted(store.state().evidence, key=lambda e: e.rank):
        if link.card_id != card.id:
            continue
        chunk = store.state().chunks[link.chunk_id]
        doc = store.state().documents[chunk.document_id]
        if parent and doc.visibility not in ("parents", "all"):
            continue
        item = {"document_title": public_title(doc.doc_type, doc.effective_from) if parent else doc.title,
                "location": chunk.location,
                "effective_from": doc.effective_from, "quote": link.quote,
                # 시행 전 문서도 지금 판이에요. 옛 판·충돌 대기·기간 만료만 거짓(API 설계 문서 3.3 evidence)
                "is_current": doc.status == "active"
                              and (doc.effective_to is None or doc.effective_to >= store.now().date())}
        if not parent:
            draft_text = str((card.draft or {}).get("text") or "")
            law_ok = doc.doc_type != "law" or doc.source != "public_api" or (
                bool(doc.title.split(" ", 1)[0]) and doc.title.split(" ", 1)[0] in draft_text
            )
            item["chunk_id"] = link.chunk_id
            item["parent_visible"] = doc.visibility in ("parents", "all") and law_ok
        result.append(item)
    return result


def search_chunks(docs, chunks, kind, query, *, top_k=8):
    from app.modules.documents.search import score, terms
    from agents.guardrails.injection import without_commands

    found = []
    for c in chunks:
        doc, content = docs[c.document_id], without_commands(c.content)
        value = score(terms(query), doc.title, c.location or "", content)
        if doc.doc_type == kind and value > 0:
            found.append({"chunk_id": c.id, "document_title": doc.title, "location": c.location or "본문",
                          "effective_from": doc.effective_from, "content": content, "score": value})
    return sorted(found, key=lambda c: (-c["score"], c["chunk_id"]))[:top_k]


def _withdraw_materials(user, doc):
    from app.core.document_withdraw import plan
    state = store.state()
    rows = [e for e in state.org_events.values() if e["org_id"] == user.org_id and e["status"] != "replaced"
            and (e["document_id"] == doc.id or state.documents[e["document_id"]].status == "active")]
    rows = [e | dict(visibility=state.documents[e["document_id"]].visibility,
                     classroom_ids=state.document_classrooms.get(e["document_id"], [])) for e in rows]
    document = dict(id=doc.id, status=doc.status, classroom_ids=state.document_classrooms.get(doc.id, []))
    return document, rows, plan(user, document, rows, classrooms=[c.id for c in state.classrooms.values() if c.org_id == user.org_id])


def withdraw_info(user, doc):
    if user.role == "parent":
        return None
    with store._lock:
        return _withdraw_materials(user, doc)[2][0]


def withdraw(user, document_id):
    from app.core.document_withdraw import permission, released
    from app.mock.calendar import sync_reminders
    with store._lock:
        doc = in_scope(user, document_id)
        document, rows, (counts, transfers) = _withdraw_materials(user, doc)
        permission(user, document, rows)
        if doc.status == "superseded":
            return
        for source, target in transfers:
            store.state().org_events[target["id"]].update(status="confirmed", confirmed_by=source["confirmed_by"], confirmed_at=source.get("confirmed_at"))
        doc.status, doc.content_sha256 = "superseded", released(doc.id, doc.content_sha256)
        state = store.state()
        state.events.append(store.Event(state.next_int(), user.org_id, "checked", actor_type="user", actor_id=user.id,
                            detail=dict(operation="document_withdrawn", document_id=str(document_id), **counts)))
        state.notifications = {k: n for k, n in state.notifications.items() if not (
            n.org_id == user.org_id and n.status == "pending" and any(n.dedupe_key.startswith(f"{kind}:{document_id}:")
            for kind in ("event_read", "menu_read", "doc_compare")))}
        sync_reminders(user.org_id)
