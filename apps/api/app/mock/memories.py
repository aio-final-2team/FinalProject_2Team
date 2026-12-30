from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
import os
from math import sqrt

from app.core.consents import memory_kinds
from app.core.constants import (CONSENT_VERSION, REJECTION_RULE_THRESHOLD, REJECTION_RULE_WINDOW_DAYS,
                                CARE_CANDIDATE_KEEP_DAYS, TONE_LIMIT, TONE_READ_LIMIT,
                                SAVED_ANSWER_MIN_SIMILARITY)
from app.core.errors import ApiError
from app.core.memory_rules import (allergy_check_message, clean_allergy_items, existing_allergy_snapshot,
                                    format_allergy_content, mask_child_names, validate_rule_json, parent_candidates,
                                    memory_page, fallback_parent_candidates, rejection_content)
from app.mock import store
from app.mock.records import Memory, Rule
from agents.guardrails.sensitive import mask_sensitive
from app.modules.documents.embedding import MODEL, VERSION


def remember_answer(user, card, req, content):
    if (os.getenv("EMBEDDING_MODEL", "") != MODEL or req.type != "inquiry"
            or card.draft.get("no_evidence") or card.draft.get("conflict") or card.draft.get("note_evidence")):
        return
    sources = {store.state().chunks[e.chunk_id].document_id for e in store.state().evidence
               if e.org_id == user.org_id and e.card_id == card.id}
    if not sources or any(store.state().documents[doc].status != "active" for doc in sources):
        return
    names = [c.display_name for c in store.state().children.values() if c.org_id == user.org_id]
    saved_id = uuid4()
    store.state().saved_answers[saved_id] = {
        "id": saved_id, "org_id": user.org_id, "classroom_id": req.classroom_id,
        "question": mask_sensitive(mask_child_names(req.body, names)), "answer": mask_sensitive(mask_child_names(content["text"], names)),
        "source_card_id": card.id, "approved_by": user.id, "status": "active",
        # 모의 고정 벡터. 모델 호출·질문 의미 판정은 하지 않아요.
        "question_embedding": [1.0] + [0.0] * 1023, "embedding_model": MODEL, "embedding_version": VERSION,
        "created_at": store.state().approvals[-1].created_at}
    store.state().saved_answer_sources[saved_id] = sources


def find_saved_answer(req, vector):
    if req.type != "inquiry" or os.getenv("EMBEDDING_MODEL", "") != MODEL:
        return None
    today, rows = store.now().date(), []
    for row in store.state().saved_answers.values():
        sources = store.state().saved_answer_sources.get(row["id"], set())
        docs = [store.state().documents[d] for d in sources]
        if (row["org_id"] != req.org_id or row["classroom_id"] not in (None, req.classroom_id)
                or row["status"] != "active" or not sources or row["embedding_model"] != MODEL
                or row["embedding_version"] != VERSION or any(d.org_id != req.org_id or d.status != "active"
                    or d.ingest_status != "succeeded" or d.visibility not in ("parents", "all")
                    or (d.effective_from and d.effective_from > today) or (d.effective_to and d.effective_to < today)
                    or (store.state().document_classrooms.get(d.id)
                        and req.classroom_id not in store.state().document_classrooms[d.id]) for d in docs)):
            continue
        norm = sqrt(sum(v*v for v in vector) * sum(v*v for v in row["question_embedding"]))
        similarity = sum(a*b for a, b in zip(vector, row["question_embedding"])) / norm if norm else 0
        if similarity >= SAVED_ANSWER_MIN_SIMILARITY:
            rows.append((similarity, row))
    if not rows:
        return None
    row = max(rows, key=lambda item: (item[0], item[1]["created_at"], item[1]["id"]))[1]
    return {"question": row["question"], "answer": row["answer"], "approved_at": row["created_at"]}


def load_tones(org_id, owner_id):
    rows = sorted((m for m in store.state().memories.values() if m.org_id == org_id and m.owner_id == owner_id
                   and m.kind == "tone" and m.deleted_at is None and m.confirm_status == "confirmed"), key=lambda m: (m.created_at, m.id), reverse=True)
    return [{"kind": m.kind, "content": m.content} for m in rows[:TONE_READ_LIMIT]]


def after_request(request_id):
    """모의엔 기억 AI가 없어 DB의 '모델 없음' 대역과 같은 낱말 후보를 같은 선으로 걸러 저장해요."""
    req = store.state().requests.get(request_id)
    if req is None or req.status not in ("sent_or_booked", "completed"):
        return
    names = [c.display_name for c in store.state().children.values() if c.org_id == req.org_id]
    save_parent_candidates({"id": req.id, "org_id": req.org_id, "requester_id": req.requester_id,
                            "child_id": req.child_id, "body": req.body}, fallback_parent_candidates(req.body), names)


def active_rules(org_id, owner_id, reason_codes=None):
    """DB active_rules와 같은 모양 [{id, reason_code, rule_text, rule_json}]이에요."""
    rows = sorted((r for r in store.state().rules.values() if r.org_id == org_id and r.owner_id == owner_id
                   and r.status == "active" and (not reason_codes or r.reason_code in reason_codes)),
                  key=lambda r: (r.created_at, str(r.id)))
    return [{"id": r.id, "reason_code": r.reason_code, "rule_text": r.rule_text, "rule_json": deepcopy(r.rule_json)}
            for r in rows]


def _current(m):
    return m.deleted_at is None and m.confirm_status != "discarded" and "superseded_by" not in m.structured


def _same(m, other):
    return (_current(m) and m.org_id == other.org_id and m.owner_id == other.owner_id
            and m.kind == other.kind and m.child_id == other.child_id)


def _supersede(old, new):
    if old and _same(old, new):
        old.structured.update(superseded_by=new.id, superseded_at=store.now().isoformat())


def load_preferences(org_id, owner_id):
    rows = sorted(store.state().memories.values(), key=lambda m: (m.created_at, m.id), reverse=True)
    return [{"kind": m.kind, "content": m.content, "structured": deepcopy(m.structured)} for m in rows
            if m.org_id == org_id and m.owner_id == owner_id and m.kind == "preference"
            and m.child_id is None and m.confirm_status == "confirmed" and _current(m)][:5]


def _allergy_targets(data):
    targets = []
    if type(data.get("replaces")) is int:
        targets.append(data["replaces"])
    for mid in data.get("replaces_ids") or ():
        if type(mid) is int and mid not in targets:
            targets.append(mid)
    return targets


def _active_child_allergies(org_id, child_id):
    return sorted(
        (m for m in store.state().memories.values()
         if m.org_id == org_id and m.child_id == child_id and m.kind == "care_note"
         and m.structured.get("category") == "알레르기" and _current(m)),
        key=lambda m: (m.created_at, m.id), reverse=True,
    )


def _record_allergy_check(req, alert):
    from app.mock.records import Notification
    reason = alert["reason"]
    dropped = list(alert.get("dropped_items") or [])
    ambiguous = list(alert.get("ambiguous_items") or [])
    message = allergy_check_message(reason, dropped, ambiguous)
    req_obj = store.state().requests.get(req["id"])
    ev = store.add_event(req_obj, "checked", actor_type="agent", agent_name="memory",
                         **({} if req_obj else {"org_id": req["org_id"]}),
                         kind="allergy_check", child_id=str(req["child_id"]), reason=reason,
                         message=message, existing_items=list(alert.get("existing_items") or []),
                         dropped_items=dropped, ambiguous_items=ambiguous,
                         proposed_items=list(alert.get("proposed_items") or []))
    if req_obj is None:
        ev.request_id = req["id"]
    key = f"memory_allergy_check:{req['id']}"
    if not any(n.dedupe_key == key for n in store.state().notifications.values()):
        notice = Notification(store.state().next_int(), req["org_id"], req["requester_id"], "memory_candidate",
                              "알레르기 내용을 확인해 주세요", message, key, store.now(), store.now(), request_id=req["id"])
        store.state().notifications[notice.id] = notice


def save_parent_candidates(req, candidates, names, existing=(), *, existing_allergies=None):
    from app.mock.records import Notification
    child = store.state().children.get(req["child_id"])
    if not child or child.org_id != req["org_id"] or req["requester_id"] not in child.guardian_ids:
        return
    with store._lock:
        kinds = memory_kinds({item for (org, uid, item, version) in store.state().consents
                              if (org, uid, version) == (req["org_id"], req["requester_id"], CONSENT_VERSION)})
        current_allergies = _active_child_allergies(req["org_id"], child.id) if "care_note" in kinds else []
        confirmed_allergies = [m for m in current_allergies if m.confirm_status == "confirmed"]
        pending_allergies = [m for m in current_allergies if m.confirm_status == "pending"]
        allergy_ctx = existing_allergies if existing_allergies is not None else [
            dict(id=m.id, kind="care_note", content=m.content, structured=m.structured) for m in confirmed_allergies
        ]
        alerts = []
        validated = list(parent_candidates(candidates, req["body"], names, existing,
                                           existing_allergies=allergy_ctx or None, alerts=alerts))
        if mask_child_names(req["body"], [n for n in names if n != child.display_name]) != req["body"]:
            allergy_touched = any(
                isinstance(c, dict) and c.get("kind") == "care_note"
                and (c.get("structured") or {}).get("category") == "알레르기"
                for c in (*validated, *candidates)
            ) or bool(alerts)
            if allergy_touched and "care_note" in kinds:
                cur_items, _, _ = existing_allergy_snapshot(allergy_ctx)
                _record_allergy_check(req, {"reason": "other_child", "existing_items": cur_items})
            return
        if alerts and "care_note" in kinds:
            _record_allergy_check(req, alerts[0])
        confirmed_items, confirmed_ids, _ = existing_allergy_snapshot(
            [dict(id=m.id, kind="care_note", content=m.content, structured=m.structured) for m in confirmed_allergies])
        for item in validated:
            if item["kind"] not in kinds:
                continue
            child_id = child.id if item["kind"] == "care_note" else None
            data = {**item["structured"], "request_id": str(req["id"])}
            is_allergy = bool(child_id and data.get("category") == "알레르기")
            if is_allergy:
                new_items = data.get("items")
                clear = data.get("clear_allergy") is True
                if isinstance(new_items, list):
                    if not clear and set(new_items) == set(confirmed_items) and len(confirmed_ids) == 1:
                        continue
                    if any(
                        (p.structured.get("clear_allergy") is True) == clear
                        and isinstance(p.structured.get("items"), list)
                        and set(p.structured["items"]) == set(new_items)
                        for p in pending_allergies
                    ):
                        continue
            row = Memory(0, req["org_id"], req["requester_id"], item["kind"], item["content"],
                         structured=data, child_id=child_id,
                         confirm_status="pending" if child_id else "confirmed")
            if any(_same(m, row) and "".join(c for c in m.content if c.isalnum()) == "".join(c for c in row.content if c.isalnum())
                   for m in store.state().memories.values()):
                continue
            row.id = store.state().next_int()
            store.state().memories[row.id] = row
            old = store.state().memories.get(item.get("replaces"))
            if not child_id:
                _supersede(old, row)
            elif is_allergy:
                targets = [mid for mid in _allergy_targets({"replaces": item.get("replaces"), **data})
                           if any(m.id == mid and m.confirm_status == "confirmed" for m in current_allergies)]
                row.structured.pop("replaces_ids", None)
                if targets:
                    row.structured["replaces"] = targets[0]
                    if len(targets) > 1:
                        row.structured["replaces_ids"] = targets
                pending_allergies.append(row)
            elif old and _same(old, row):
                row.structured["replaces"] = old.id
            if child_id:
                notice = Notification(store.state().next_int(), req["org_id"], req["requester_id"], "memory_candidate",
                                      "이 내용을 기억해 둘까요?", "요청 상세에서 돌봄 메모를 확인해 주세요.",
                                      f"memory_candidate:{row.id}", store.now(), store.now(), request_id=req["id"])
                store.state().notifications[notice.id] = notice


def save_tones(user, card, contents):
    # 모의는 저장만 흉내 내고 모델로 후보를 만들지 않아요.
    with store._lock:
        for content in contents:
            if any(m.org_id == user.org_id and m.owner_id == user.id and m.kind == "tone"
                   and m.deleted_at is None and m.content == content for m in store.state().memories.values()):
                continue
            row = Memory(store.state().next_int(), user.org_id, user.id, "tone", content,
                         structured={"source": "edit_approve", "card_version": card["version"]}, source_card_id=card["id"])
            store.state().memories[row.id] = row
        rows = sorted((m for m in store.state().memories.values() if m.org_id == user.org_id and m.owner_id == user.id
                       and m.kind == "tone" and m.deleted_at is None and m.confirm_status == "confirmed"), key=lambda m: (m.created_at, m.id), reverse=True)
        for row in rows[TONE_LIMIT:]:
            row.deleted_at = store.now()


def propose_rule(owner_id, reason_code, rule_text, rule_json, *, org_id):
    validate_rule_json(rule_json)
    with store._lock:
        existing = next((r.id for r in store.state().rules.values() if r.org_id == org_id
                         and r.owner_id == owner_id and r.reason_code == reason_code
                         and r.status in ("proposed", "active")), None)
        if existing is not None:
            return existing
        declined_at = max((r.decided_at for r in store.state().rules.values() if r.org_id == org_id
                           and r.owner_id == owner_id and r.reason_code == reason_code
                           and r.status in ("declined", "off") and r.decided_at is not None), default=None)
        since = store.now() - timedelta(days=REJECTION_RULE_WINDOW_DAYS)
        count = sum(m.org_id == org_id and m.owner_id == owner_id and m.kind == "rejection_reason"
                    and m.reason_code == reason_code and m.deleted_at is None and m.created_at > since
                    and (declined_at is None or m.created_at > declined_at) for m in store.state().memories.values())
        if count < REJECTION_RULE_THRESHOLD:
            return None
        rule = Rule(uuid4(), org_id, owner_id, reason_code, rule_text, deepcopy(rule_json))
        store.state().rules[rule.id] = rule
        card = store.Card(uuid4(), org_id, None, "rule_proposal", assignee_id=owner_id,
                          subject_type="memory_rule", subject_id=rule.id, draft={"summary": rule_text})
        store.state().cards[card.id] = card
        store.add_event(None, "created", card=card, actor_type="agent", agent_name="memory")
        return rule.id


def remember_rejection(user, card, decision, reason_code, reason_text):
    """모의엔 기억 AI가 없어 확인이 필요한 문장과 규칙 제안은 남기지 않아요."""
    if user.role != "teacher":
        return
    with store._lock:
        content = rejection_content(reason_code, reason_text,
                                    [c.display_name for c in store.state().children.values() if c.org_id == user.org_id])
        if not content:
            return
        memory = Memory(store.state().next_int(), user.org_id, user.id, "rejection_reason",
                        content, reason_code=reason_code,
                        structured={"decision": decision, "card_version": card.version,
                                    **({"reason_generated": True} if not reason_text else {})},
                        source_card_id=card.id, created_at=store.now())
        store.state().memories[memory.id] = memory


def classroom_care_notes(org_id, child_ids):
    """DB 모듈의 같은 이름 함수와 같아요."""
    notes = {}
    for m in sorted(store.state().memories.values(), key=lambda m: (m.created_at, m.id), reverse=True):
        if (m.org_id == org_id and m.child_id in child_ids and m.kind == "care_note"
                and m.confirm_status == "confirmed" and _current(m)):
            notes.setdefault(m.child_id, []).append({"id": m.id, "category": m.structured.get("category"),
                                                     "content": m.content, "confirmed_at": m.confirmed_at})
    return notes


def care_notes_to_ask(org_id, child_ids):
    """DB 모듈의 같은 이름 함수와 같아요. 모의 보호자는 모두 동의한 상태예요."""
    children = store.state().children
    rows = [m for m in store.state().memories.values()
            if m.org_id == org_id and m.child_id in child_ids and m.kind == "care_note" and m.confirm_status == "confirmed" and _current(m)]
    rows.sort(key=lambda m: (m.created_at, m.id), reverse=True)
    return [{"child_name": children[m.child_id].display_name, "content": m.content, "category": m.structured.get("category"),
             "agreed": True}
            for m in sorted(rows, key=lambda m: children[m.child_id].display_name)]


def _visible(user, memory):
    child = store.state().children.get(memory.child_id)
    return memory.org_id == user.org_id and memory.deleted_at is None and (
        (memory.child_id is None and memory.owner_id == user.id and (user.role != "parent" or memory.kind == "preference"))
        or (user.role == "parent" and memory.kind == "care_note" and child and child.org_id == user.org_id and user.id in child.guardian_ids))


def list_memories(user, kind, page, size, sort):
    with store._lock:
        items = [{**deepcopy(m.__dict__), "child_name": store.state().children[m.child_id].display_name if m.child_id else None}
                 for m in store.state().memories.values() if _visible(user, m)]
        saved = [{**deepcopy(row), "approved_at": row["created_at"]} for row in store.state().saved_answers.values()
                 if user.role == "teacher" and row["org_id"] == user.org_id and row["approved_by"] == user.id]
        rules = [deepcopy(r.__dict__) for r in store.state().rules.values()
                 if user.role == "teacher" and r.org_id == user.org_id and r.owner_id == user.id]
        return memory_page(items, saved, rules, kind, page, size, sort)


def delete(user, memory_id):
    with store._lock:
        memory = store.state().memories.get(memory_id)
        if memory is None or not _visible(user, memory):
            store.deny(user)
        memory.deleted_at = store.now()
        memory.content, memory.structured = "", {}


def confirm(user, memory_id, decision):
    with store._lock:
        memory = store.state().memories.get(memory_id)
        if not memory or not _visible(user, memory) or user.role != "parent" or memory.kind != "care_note":
            store.deny(user)
        if memory.confirm_status != "pending" or not _current(memory):
            raise ApiError(409, "INVALID_TRANSITION")
        is_allergy = memory.structured.get("category") == "알레르기"
        clear_allergy = is_allergy and memory.structured.get("clear_allergy") is True
        if decision == "remember":
            targets = _allergy_targets(memory.structured)
            if is_allergy:
                active = [m for m in _active_child_allergies(user.org_id, memory.child_id) if m.confirm_status == "confirmed"]
                active_ids = {m.id for m in active}
                if any(t not in active_ids for t in targets):
                    raise ApiError(409, "INVALID_TRANSITION")
                cur_items, _, _ = existing_allergy_snapshot(
                    [dict(id=m.id, kind="care_note", content=m.content, structured=m.structured) for m in active])
                known_before = set(memory.structured.get("existing_items") or [])
                if cur_items and any(item not in known_before for item in cur_items):
                    raise ApiError(409, "INVALID_TRANSITION")
                now_iso = store.now().isoformat()
                for tid in targets:
                    old = store.state().memories.get(tid)
                    if old and _current(old) and old.org_id == user.org_id and old.child_id == memory.child_id:
                        old.structured.update(superseded_by=memory.id, superseded_at=now_iso)
            else:
                _supersede(store.state().memories.get(memory.structured.get("replaces")), memory)
        memory.confirm_status = "confirmed" if decision == "remember" else "discarded"
        memory.confirmed_at = store.now() if decision == "remember" else None
        if decision == "remember" and clear_allergy:
            memory.deleted_at = memory.confirmed_at
        if decision == "discard":
            memory.content, memory.structured = "", {}
        return {key: getattr(memory, key) for key in ("id", "confirm_status", "confirmed_at")}


def save_allergies(user, child_id, items):
    with store._lock:
        child = store.state().children.get(child_id)
        if not child or child.org_id != user.org_id or user.role != "parent" or user.id not in child.guardian_ids:
            store.deny(user)
        agreed = {item for (org, uid, item, version) in store.state().consents
                  if (org, uid, version) == (user.org_id, user.id, CONSENT_VERSION)}
        if not {"child_info", "child_health"} <= agreed:
            raise ApiError(403, "CONSENT_REQUIRED")
        names = [c.display_name for c in store.state().children.values() if c.org_id == user.org_id]
        cleaned = clean_allergy_items(items, names=names)
        active = _active_child_allergies(user.org_id, child_id)
        now = store.now()
        if not cleaned:
            for m in active:
                m.deleted_at, m.content, m.structured = now, "", {}
            return {"child_id": child_id, "items": [], "memory_id": None, "content": None}
        content = format_allergy_content(cleaned)
        row = Memory(store.state().next_int(), user.org_id, user.id, "care_note", content,
                     structured={"category": "알레르기", "items": cleaned, "source": "parent_edit"},
                     child_id=child_id, confirm_status="confirmed", confirmed_at=now, created_at=now)
        store.state().memories[row.id] = row
        for m in active:
            m.structured.update(superseded_by=row.id, superseded_at=now.isoformat())
        return {"child_id": child_id, "items": cleaned, "memory_id": row.id, "content": content}


def set_saved_status(user, answer_id, status):
    with store._lock:
        row = store.state().saved_answers.get(answer_id)
        if not row or row["org_id"] != user.org_id or (user.role != "director" and row["approved_by"] != user.id):
            store.deny(user)
        if row["status"] == "invalidated":
            raise ApiError(409, "INVALID_TRANSITION")
        row["status"] = status
        return {"saved_answer": {**row, "approved_at": row["created_at"]}}


def expire_care_candidates():
    cutoff = store.now() - timedelta(days=CARE_CANDIDATE_KEEP_DAYS)
    with store._lock:
        expired = [m for m in store.state().memories.values() if m.kind == "care_note"
                   and m.confirm_status == "pending" and m.deleted_at is None and m.created_at <= cutoff]
        for m in expired:
            m.confirm_status, m.confirmed_at, m.content, m.structured = "discarded", None, "", {}
        return len(expired)


def candidates_for_request(user, request_id):
    return [{
        "id": m.id, "child_id": m.child_id,
        "child_name": store.state().children[m.child_id].display_name,
        "content": m.content,
        "category": m.structured.get("category"),
        "items": m.structured.get("items") if isinstance(m.structured.get("items"), list) else None,
        "existing_items": m.structured.get("existing_items") if isinstance(m.structured.get("existing_items"), list) else None,
        "removed_items": m.structured.get("removed") if isinstance(m.structured.get("removed"), list) else None,
        "clear_allergy": m.structured.get("clear_allergy") is True,
    } for m in store.state().memories.values() if user.role == "parent" and _visible(user, m)
        and m.kind == "care_note" and m.confirm_status == "pending" and _current(m)
        and m.structured.get("request_id") == str(request_id)]


def allergy_check_for_request(user, request_id):
    if user.role != "parent":
        return None
    with store._lock:
        req = store.state().requests.get(request_id)
        if not req or req.org_id != user.org_id or req.requester_id != user.id:
            return None
        matches = [ev for ev in store.state().events if ev.org_id == user.org_id and ev.request_id == request_id
                   and ev.agent_name == "memory" and ev.action == "checked"
                   and ev.detail.get("kind") == "allergy_check"]
        if not matches:
            return None
        ev = matches[-1]
        if any(m.org_id == user.org_id and m.child_id == req.child_id and m.kind == "care_note" and (
            (m.structured.get("category") == "알레르기" and m.confirmed_at and m.confirmed_at > ev.created_at)
            or (m.deleted_at and m.deleted_at > ev.created_at)
        ) for m in store.state().memories.values()):
            return None
        child = store.state().children.get(req.child_id)
        active = [m for m in _active_child_allergies(user.org_id, req.child_id) if m.confirm_status == "confirmed"]
        cur_items, _, _ = existing_allergy_snapshot(
            [dict(id=m.id, kind="care_note", content=m.content, structured=m.structured) for m in active])
        detail = ev.detail
        return {
            "child_id": req.child_id,
            "child_name": child.display_name if child else "아이",
            "reason": detail.get("reason", "silent_drop"),
            "message": detail.get("message") or allergy_check_message(
                detail.get("reason", "silent_drop"), detail.get("dropped_items") or [], detail.get("ambiguous_items") or []),
            "existing_items": cur_items or list(detail.get("existing_items") or []),
            "dropped_items": list(detail.get("dropped_items") or []),
            "ambiguous_items": list(detail.get("ambiguous_items") or []),
        }
