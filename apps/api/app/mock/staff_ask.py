"""[제안] 자료 목록과 기존 낱말 점수를 쓰는 메모리 대역이에요."""

from datetime import timedelta

from app.core.memory_rules import mask_child_names
from app.core.staff_ask import RECENT_DAYS, RECENT_SHOWN, note_summary_text, offered, respond, staff_offers
from app.mock import calendar, care, documents, memories, store
from app.modules.documents.tools import StaffToolbox


def _pick_room_matches(question, rows):
    by_name = {}
    for row in rows:
        by_name.setdefault(row.display_name, []).append(row)
    picked = []
    classrooms = store.state().classrooms
    for same in by_name.values():
        if len(same) > 1:
            narrowed = [c for c in same if (room := classrooms.get(c.classroom_id)) and any(
                part and part in question for part in (room.name, room.name.split()[-1]))]
            picked.extend(narrowed or same)
        else:
            picked.extend(same)
    return picked

# AI 없이 확인 카드 화면을 보는 고정 문항이에요. AI가 고를 도구를 차례대로 적어 두고 카드는 같은 코드가 만들어요.
FIXED = {
    "하늘이 오늘 블록 놀이에 오래 집중했어요. 기록해 주세요": lambda today: [
        ("add_record", {"operation": "create", "child": "하늘", "body": "오늘 블록 놀이에 오래 집중했어요."})],
    "내일 오후 2시부터 3시까지 회의라서 바쁜 시간으로 넣어 주세요": lambda today: [
        ("add_busy", {"date": str(today + timedelta(days=1)), "start": "14:00", "end": "15:00", "kind": "meeting"})],
    "내일 바쁜 시간 넣어 주세요": lambda today: [("add_busy", {"date": str(today + timedelta(days=1))})],
    "다음 주 월요일 휴원으로 해 주세요": lambda today: [("set_closed_day", {})],
}


def ask(user, question, writer=None, checker=None):
    with store._lock:
        docs = {d.id: d for d in documents.visible(user) if d.status == "active" and d.ingest_status == "succeeded"
                and (d.effective_to is None or d.effective_to >= store.now().date())}
        chunks = [c for c in store.state().chunks.values() if c.document_id in docs and c.org_id == user.org_id]
        sources = {c.id: {"document_id": c.document_id, "title": docs[c.document_id].title,
                           "location": c.location or "본문", "effective_date": docs[c.document_id].effective_from}
                   for c in chunks}
        named = [c for c in store.state().children.values() if c.org_id == user.org_id
                 and mask_child_names(question, [c.display_name]) != question]
        mine = set(store.classroom_ids_of(user.id)) if user.role == "teacher" else set(store.state().classrooms)
        mine_names = {c.display_name for c in store.state().children.values() if c.org_id == user.org_id and c.classroom_id in mine}
        mentioned_names = {c.display_name for c in named}
        has_other = user.role == "teacher" and bool(mentioned_names - mine_names)
        allowed_named = _pick_room_matches(question, sorted((c for c in named if c.classroom_id in mine),
                                                            key=lambda c: (c.display_name, str(c.id))))
        kids = ([{"id": c.id, "name": c.display_name, "classroom_id": c.classroom_id} for c in allowed_named]
                if user.role == "teacher" else [])
        names = [c.display_name for c in store.state().children.values() if c.org_id == user.org_id]
        ours = {c.id for c in store.state().children.values() if c.org_id == user.org_id and c.classroom_id in mine}
        today = store.now().date()
        offers = staff_offers(user, question, today, lambda start, end: calendar.listing(user, start, end)["items"], sources,
                              [d for d in docs if store.state().document_classrooms.get(d)], kids, has_other)

        def search(kind, query):
            return documents.search_chunks(docs, chunks, kind, query)

        def recent():
            if not allowed_named:
                return []
            since = today - timedelta(days=RECENT_DAYS - 1)
            for cid in {c.classroom_id for c in allowed_named}:
                store.classroom_in_scope(user, cid)
            out = []
            for child in allowed_named:
                recs = sorted(
                    (r for r in store.state().daily_records.values()
                     if r["org_id"] == user.org_id and r["child_id"] == child.id
                     and r["deleted_at"] is None and since <= r["note_date"] <= today and (r["body"] or "").strip()),
                    key=lambda r: (r["note_date"], r["created_at"], str(r["id"])),
                    reverse=True,
                )
                child_notes = sorted(
                    (n for n in store.state().notes.values()
                     if n.org_id == user.org_id and n.child_id == child.id and since <= n.note_date <= today),
                    key=lambda n: (n.note_date, n.created_at, str(n.id)),
                    reverse=True,
                )
                sent = [(n.note_date, line) for n in child_notes if n.status == "sent" and (line := note_summary_text(n.content))]
                today_status = next((n.status for n in child_notes if n.note_date == today and n.status != "sent"), None)
                room = store.state().classrooms.get(child.classroom_id)
                out.append({
                    "child_id": child.id,
                    "child_name": child.display_name,
                    "classroom_name": room.name if room else None,
                    "observations": [(r["note_date"], r["body"].strip()) for r in recs[:RECENT_SHOWN]],
                    "notes": sent[:RECENT_SHOWN],
                    "today_note_status": today_status,
                })
            return out

        named_scope = {"mine": sorted({c.display_name for c in allowed_named}), "other": has_other}

        result = None
        try:
            if question in FIXED:
                toolbox = StaffToolbox(search, offers)
                for name, args in FIXED[question](today):
                    toolbox.prepare(())
                    toolbox.call(name, args)
                result = offered(toolbox)
                return result
            result = respond(question, search, sources, writer, checker, names, care=lambda: [
                row for status in ("received", "assigned")
                for row in care.listing(user, None, status, 1, 100, "created_at")["items"]], notes=lambda: memories.care_notes_to_ask(user.org_id, ours),
                named=named_scope, offers=offers, role=user.role, recent=recent)
            return result
        finally:
            store.add_event(None, "tool_called" if result is not None else "tool_failed",
                            org_id=user.org_id, actor_type="user", actor_id=user.id,
                            agent_name="document", tool="staff_ask", evidence_count=len(result["evidence"]) if result else 0,
                            **({"code": "UPSTREAM_UNAVAILABLE"} if result is None else {}))
