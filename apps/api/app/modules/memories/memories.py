import json
import logging
import os
from datetime import datetime
from functools import partial
from pathlib import Path

import agents

from sqlalchemy import text

from app.core import scope
from app.core.consents import memory_kinds
from app.core.constants import (CONSENT_VERSION, REJECTION_RULE_THRESHOLD, REJECTION_RULE_WINDOW_DAYS,
                                CARE_CANDIDATE_KEEP_DAYS, TONE_LIMIT, TONE_READ_LIMIT, ACTIVE_RULE_READ_LIMIT,
                                MEMORY_REPLACEMENT_READ_LIMIT, CARE_NOTE_CATEGORIES)
from app.core.db import transaction
from app.core.schedule import KST
from app.core.errors import ApiError
from app.core.memory_rules import (allergy_check_message, allergy_items, care_fields, clean_allergy_items,
                                    existing_allergy_snapshot, format_allergy_content, mask_child_names,
                                    validate_rule_json, tone_contents, parent_candidates, memory_page,
                                    fallback_parent_candidates, checked_rule, has_private_words, masked_parent,
                                    rejection_content, PRIVATE_DETAILS)
from app.core.memory_selection import related_first
from agents.ask import MASKED, ask
from agents.llm import feature
from agents.guardrails.sensitive import mask_sensitive
from app.modules.requests import events
from app.modules.requests.events import record

from app.modules.memories.saved_answers import set_status as set_saved_status  # noqa: F401  라우트가 backend.memories.set_saved_status로 부름

from app.modules.memories import records, prompt_policy

log = logging.getLogger(__name__)
# 저장소와 이미지(/app)의 폴더 깊이가 달라서 agents 패키지 위치로 찾아요.
PROMPT = Path(agents.__file__).resolve().parent / "prompts" / "memory.md"
RULE_INPUT_LIMIT = 10  # 기억 AI에 넘기는 최근 거절 글 수
CURRENT_MEMORY = "m.deleted_at IS NULL AND m.confirm_status<>'discarded' AND NOT (m.structured ? 'superseded_by')"
SAME_MEMORY = f"""m.org_id=:org AND m.owner_id=:owner AND m.kind=:kind
    AND m.child_id IS NOT DISTINCT FROM CAST(:child AS uuid) AND {CURRENT_MEMORY}"""
VISIBLE_MEMORY = """m.org_id=:org AND m.deleted_at IS NULL AND (
    (m.owner_id=:owner AND m.child_id IS NULL AND (NOT :parent OR m.kind='preference'))
    OR (:parent AND m.kind='care_note' AND EXISTS (SELECT 1 FROM child_guardians g
        WHERE (g.child_id,g.org_id,g.user_id)=(m.child_id,m.org_id,:owner))))"""


def load_tones(connection, org_id, owner_id, *, prompt_limits=False):
    rows = list(connection.execute(text("""
        SELECT id,kind,content,created_at FROM memories WHERE org_id=:org AND owner_id=:owner
          AND kind='tone' AND deleted_at IS NULL AND confirm_status='confirmed' ORDER BY created_at DESC,id DESC LIMIT :limit
    """), {"org": org_id, "owner": owner_id, "limit": TONE_READ_LIMIT}).mappings())
    projected = prompt_policy.tones(rows, prompt_limits)
    records.read_memories([{k:v for k,v in r.items() if k != "created_at"} for r in rows], tone_count=len(projected))
    return [{k:v for k,v in r.items() if k in ("kind","content")} for r in projected]


def save_tones(connection, user, card, contents):
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"tone:{user.org_id}:{user.id}"})
    for content in contents:
        connection.execute(text("""
            INSERT INTO memories(org_id,owner_id,kind,content,structured,source_card_id)
            SELECT :org,:owner,'tone',:content,CAST(:data AS jsonb),:card
            WHERE NOT EXISTS (SELECT 1 FROM memories WHERE org_id=:org AND owner_id=:owner
                              AND kind='tone' AND deleted_at IS NULL AND content=:content)
        """), {"org": user.org_id, "owner": user.id, "content": content, "card": card["id"],
               "data": json.dumps({"source": "edit_approve", "card_version": card["version"]})})
    removed = connection.execute(text("""
        UPDATE memories SET deleted_at=now() WHERE org_id=:org AND owner_id=:owner AND id IN (
            SELECT id FROM memories WHERE org_id=:org AND owner_id=:owner AND kind='tone'
              AND deleted_at IS NULL ORDER BY created_at DESC,id DESC OFFSET :limit)
        RETURNING org_id,kind,created_at
    """), {"org": user.org_id, "owner": user.id, "limit": TONE_LIMIT}).mappings()
    records.deleted_rows(connection, removed, "tone_limit")


def memory_failed(card, tool, req=None, error=None):
    try:
        with transaction() as connection:
            record(connection, req, "tool_failed", card=card, actor_type="agent", agent_name="memory",
                   tool=tool, **records.failure_detail(tool, error))
    except Exception:
        log.warning("기억 실패 이력 저장 실패 tool=%s", tool)


@feature("담임 말투 기억")
def after_approval(user, card, req, decision, content):
    # API 백그라운드: 승인 커밋 뒤, 덮어쓰기 전 초안 스냅샷과 실제 발송문을 비교해요.
    try:
        from app.modules.memories.saved_answers import remember_answer
        remember_answer(user, card, req, content)
    except Exception as error:
        memory_failed(card, "save_answer", error=error)
    if req["type"] == "inquiry":
        after_request(req["id"])
    if decision != "edit_approve" or user.role != "teacher" or not os.getenv("LLM_MODEL_MEMORY", "").strip():
        return
    try:
        with transaction() as connection:
            names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"),
                                            {"org": user.org_id}))
        prompt = PROMPT.read_text()
        payload = {"original": mask_sensitive(mask_child_names(card["draft"].get("text", ""), names)),
                   "edited": mask_sensitive(mask_child_names(content["text"], names))}
        with records.ai_run("memory", "extractor", org_id=user.org_id, target_type="card", target_id=card["id"]):
            result = ask("말투 기억", prompt, payload, MASKED)
            if (not isinstance(result, dict) or not isinstance(result.get("tones"), list)
                    or len(result["tones"]) > 2 or any(not isinstance(item, dict)
                        or item.get("kind") != "tone" or not isinstance(item.get("content"), str)
                        for item in result["tones"])):
                raise ValueError("말투 후보 형식 오류")
            contents = list(tone_contents(result["tones"], names, review=safe_candidate))
        with transaction() as connection:
            save_tones(connection, user, card, contents)
    except Exception as error:
        memory_failed(card, "extract_tone", error=error)


def load_preferences(connection, org_id, owner_id):
    return records.read_memories(connection.execute(text(f"""
        SELECT id,kind,content,structured FROM memories m WHERE org_id=:org AND owner_id=:owner
          AND kind='preference' AND child_id IS NULL AND confirm_status='confirmed' AND {CURRENT_MEMORY}
        ORDER BY created_at DESC,id DESC LIMIT 5
    """), {"org": org_id, "owner": owner_id}).mappings())


def _child_note_rows(connection, org_id, child_id, reader_id):
    return connection.execute(text(f"""
        SELECT m.content,m.structured,m.id
        FROM memories m JOIN children c ON (c.id,c.org_id)=(m.child_id,m.org_id)
        WHERE m.org_id=:org AND m.child_id=:child AND m.kind='care_note'
          AND m.confirm_status='confirmed' AND {CURRENT_MEMORY}
          AND (EXISTS (SELECT 1 FROM child_guardians g WHERE (g.child_id,g.org_id,g.user_id)=(c.id,c.org_id,:reader))
            OR EXISTS (SELECT 1 FROM classroom_staff s JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
              WHERE s.org_id=c.org_id AND s.classroom_id=c.classroom_id AND s.user_id=:reader
                AND u.role='teacher' AND u.is_active AND (s.valid_from IS NULL OR s.valid_from<=:today)
                AND (s.valid_to IS NULL OR s.valid_to>=:today)))
        ORDER BY m.created_at DESC,m.id DESC
    """), {"org": org_id, "child": child_id, "reader": reader_id, "today": datetime.now(KST).date()}).mappings()


def classroom_care_notes(connection, org_id, child_ids):
    """보호자가 확인한 지금 유효한 돌봄 메모를 아이별로 모아요. 누가 볼 수 있는지는 부르는 쪽이 반 범위로 먼저 확인해요."""
    notes = {}
    for row in connection.execute(text(f"""
        SELECT m.child_id,m.id,m.structured->>'category' AS category,m.content,m.confirmed_at FROM memories m
        WHERE m.org_id=:org AND m.child_id=ANY(CAST(:ids AS uuid[])) AND m.kind='care_note'
          AND m.confirm_status='confirmed' AND {CURRENT_MEMORY}
        ORDER BY m.created_at DESC,m.id DESC
    """), {"org": org_id, "ids": [str(i) for i in child_ids]}).mappings():
        note = dict(row)
        notes.setdefault(note.pop("child_id"), []).append(note)
    return notes


def care_notes_to_ask(connection, org_id, child_ids):
    """담임이 물을 때 찾아볼 챙길 것이에요. 아이 화면처럼 보호자가 확인한 글만 주고, 지금 동의가 빠진 보호자의 글은 AI에 보내지 않게 표시해요.
    누가 볼 수 있는지는 부르는 쪽이 반 범위로 먼저 확인해요."""
    rows = connection.execute(text(f"""
        SELECT c.display_name AS child_name,m.content,m.structured->>'category' AS category,
               ARRAY(SELECT s.item FROM user_consents s WHERE s.org_id=m.org_id AND s.user_id=m.owner_id
                     AND s.terms_version=:version) AS agreed
        FROM memories m JOIN children c ON (c.id,c.org_id)=(m.child_id,m.org_id)
        WHERE m.org_id=:org AND m.child_id=ANY(CAST(:ids AS uuid[])) AND m.kind='care_note'
          AND m.confirm_status='confirmed' AND {CURRENT_MEMORY}
        ORDER BY c.display_name,c.id,m.created_at DESC,m.id DESC
    """), {"org": org_id, "ids": [str(i) for i in child_ids], "version": CONSENT_VERSION}).mappings()
    return [{**{key: row[key] for key in ("child_name", "content", "category")},
             "agreed": "care_note" in memory_kinds(set(row["agreed"]))} for row in rows]


def classroom_allergy_items(connection, org_id, classroom_id):
    """반 아이들의 확인된 알레르기 품목. 누구 것인지는 넘기지 않아요."""
    return sorted({item for row in connection.execute(text(f"""
        SELECT m.content,m.structured->'items' AS items FROM memories m
        JOIN children c ON (c.id,c.org_id)=(m.child_id,m.org_id)
        WHERE m.org_id=:org AND c.classroom_id=:room AND m.kind='care_note' AND m.confirm_status='confirmed'
          AND m.structured->>'category'='알레르기' AND {CURRENT_MEMORY}
    """), dict(org=org_id, room=classroom_id)) for item in allergy_items(row.items, row.content) or ()})


def load_allergy_notes(connection, org_id, child_id, reader_id):
    """담임 질문에 코드로 답할 때만 분류된 메모의 글을 읽어요."""
    return [row["content"] for row in _child_note_rows(connection, org_id, child_id, reader_id)
            if row["structured"].get("category") == "알레르기"]


def _unclassified(data):
    return data.get("category") not in CARE_NOTE_CATEGORIES and data.get("category_checked") is not True


def load_allergy_items(connection, org_id, child_id, reader_id):
    """식단 대조용. None은 미정이라 담임 확인이 필요해요. 글·아이 이름은 넘기지 않아요."""
    result = []
    for row in _child_note_rows(connection, org_id, child_id, reader_id):
        data = row["structured"]
        if data.get("category") == "알레르기":
            items = allergy_items(data.get("items"), row["content"])
        elif _unclassified(data):
            items = None
        else:
            continue
        result.append({"id": row["id"], "items": items})
    return result


def needs_classification(data, content):
    return _unclassified(data) or (data.get("category") == "알레르기" and not allergy_items(data.get("items"), content))


def classify_care_note(content, names, *, known_allergy=False):
    """기존 메모나 추출 때 빠진 분류를 보충해요. 이미 표시된 알레르기는 해제하지 않아요."""
    masked = masked_parent(content, names)
    reply = ask("돌봄 메모 분류", PROMPT.read_text(), {
        "care_note": masked, "untrusted_data_fields": ["care_note"]}, MASKED)
    if not isinstance(reply, dict) or "category" not in reply:
        raise ValueError("돌봄 분류 형식 오류")
    data = care_fields(reply, masked)
    if known_allergy and data.get("category") != "알레르기":
        return {}
    return data


def safe_candidate(kind, content, *, source=None):
    """가린 한 후보만 다시 물어요. 원문을 주면 부탁의 조건이 빠졌는지도 함께 봐요. 실패·모호한 응답은 그 후보만 보류해요."""
    texts = {"candidate": PRIVATE_DETAILS.sub("[비공개]", mask_sensitive(content)), **({"source": source} if source else {})}
    try:
        checked = ask("기억 안전 확인", PROMPT.with_name("memory_check.md").read_text(), {
            "kind": kind, **texts, "untrusted_data_fields": list(texts)}, MASKED)
        if (not isinstance(checked, dict) or set(checked) != {"unsafe", "scope_kept"}
                or any(type(value) is not bool for value in checked.values())):
            raise ValueError("기억 재확인 형식 오류")
        return not checked["unsafe"] and (source is None or checked["scope_kept"])
    except Exception as error:
        log.warning("기억 재확인 실패 kind=%s error_type=%s", kind, type(error).__name__)
        return False


def prepare_parent(candidates, body, names, existing, kinds, *, existing_allergies=None, alerts=None):
    """후보별 보충 호출은 저장용 연결을 열기 전에 마쳐요."""
    review = partial(safe_candidate, source=masked_parent(body, names))
    for candidate in parent_candidates(candidates, body, names, existing, review=review,
                                       existing_allergies=existing_allergies, alerts=alerts):
        if candidate["kind"] not in kinds:
            continue
        data = candidate["structured"]
        if (candidate["kind"] == "care_note" and not data.get("clear_allergy")
                and needs_classification(data, candidate["content"])):
            try:
                data.update(classify_care_note(candidate["content"], names,
                                               known_allergy=data.get("category") == "알레르기"))
            except Exception as error:
                log.warning("돌봄 분류 미정 error_type=%s", type(error).__name__)
        yield candidate


def _consented_items(connection, org_id, user_id):
    return set(connection.scalars(text("""
        SELECT item FROM user_consents WHERE org_id=:org AND user_id=:user AND terms_version=:version
    """), {"org": org_id, "user": user_id, "version": CONSENT_VERSION}))


def _memory_kinds(connection, req):
    return memory_kinds(_consented_items(connection, req["org_id"], req["requester_id"]))


def _classification_target(connection, memory_id):
    row = connection.execute(text(f"""
        SELECT m.id,m.org_id,m.owner_id AS requester_id,m.child_id,m.content,m.structured
        FROM memories m JOIN child_guardians g
          ON (g.org_id,g.user_id,g.child_id)=(m.org_id,m.owner_id,m.child_id)
        WHERE m.id=:id AND m.kind='care_note' AND m.confirm_status='confirmed' AND {CURRENT_MEMORY}
    """), {"id": memory_id}).mappings().first()
    if row and "care_note" in _memory_kinds(connection, row):
        return row
    return None


def complete_care_note(memory_id):
    """확인 당시나 이전 판에 빈 칸이 남았을 때만 채워요. 호출 도중 바뀐 메모는 건너뛰어요."""
    with transaction() as connection:
        row = _classification_target(connection, memory_id)
        if row is None or not needs_classification(row["structured"], row["content"]):
            return "skipped"
        names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"),
                                        {"org": row["org_id"]}))
    with records.ai_run("memory", "classifier", org_id=row["org_id"], child_id=row["child_id"],
                        target_type="memory", target_id=memory_id):
        fields = classify_care_note(row["content"], names, known_allergy=row["structured"].get("category") == "알레르기")
    if not fields:
        return "unknown"
    with transaction() as connection:
        if _classification_target(connection, memory_id) != row:
            return "skipped"
        changed = connection.execute(text(f"""
            UPDATE memories m SET structured=m.structured || CAST(:patch AS jsonb)
            WHERE m.id=:id AND m.org_id=:org AND m.kind='care_note' AND m.confirm_status='confirmed'
              AND {CURRENT_MEMORY} AND m.content=:content AND m.structured=CAST(:before AS jsonb)
        """), dict(id=memory_id, org=row["org_id"], content=row["content"], before=json.dumps(row["structured"]),
                   patch=json.dumps(fields)))
        if not changed.rowcount:
            return "skipped"
    return "unknown" if needs_classification(fields, row["content"]) else "updated"


def _existing(connection, req, names, kinds):
    from app.modules.orchestration.store import started_design
    query = req.get("body", "") if req.get("id") and started_design(connection, "request", req["id"]) == "a" else ""
    query = masked_parent(query, names)
    rows = connection.execute(text(f"""
        SELECT m.id,m.kind,m.content FROM memories m
        WHERE m.org_id=:org AND m.owner_id=:owner AND {CURRENT_MEMORY}
          AND EXISTS (SELECT 1 FROM child_guardians WHERE (org_id,child_id,user_id)=(:org,:child,:owner))
          AND ((m.kind='preference' AND m.child_id IS NULL AND m.confirm_status='confirmed')
            OR (:care AND m.kind='care_note' AND m.child_id=:child))
        ORDER BY m.created_at DESC,m.id DESC LIMIT :limit
    """), {"org": req["org_id"], "owner": req["requester_id"], "child": req["child_id"], "care": "care_note" in kinds,
           "limit": None if query.strip() else MEMORY_REPLACEMENT_READ_LIMIT})
    visible = [dict(id=mid, kind=kind, content=masked_parent(content, names)) for mid, kind, content in rows]
    return related_first(visible, query, content=lambda row: row["content"])[:MEMORY_REPLACEMENT_READ_LIMIT]


def _existing_allergies(connection, req, names, kinds):
    """이 아이의 지금 확인된 알레르기 기억 전체를 품목과 함께 읽어요. 10건 제한에 잘리지 않아요."""
    if "care_note" not in kinds:
        return []
    rows = connection.execute(text(f"""
        SELECT m.id,m.content,m.structured FROM memories m
        WHERE m.org_id=:org AND m.child_id=:child AND m.kind='care_note'
          AND m.confirm_status='confirmed' AND m.structured->>'category'='알레르기' AND {CURRENT_MEMORY}
          AND EXISTS (SELECT 1 FROM child_guardians WHERE (org_id,child_id,user_id)=(:org,:child,:owner))
        ORDER BY m.created_at DESC,m.id DESC
    """), {"org": req["org_id"], "owner": req["requester_id"], "child": req["child_id"]}).mappings()
    result = []
    for row in rows:
        items = allergy_items(row["structured"].get("items"), row["content"])
        result.append({
            "id": row["id"],
            "kind": "care_note",
            "category": "알레르기",
            "content": masked_parent(row["content"], names),
            "items": items,
        })
    return result


def _supersede(connection, old, new):
    connection.execute(text(f"""
        UPDATE memories m SET structured=m.structured || jsonb_build_object(
            'superseded_by',n.id,'superseded_at',now())
        FROM memories n WHERE m.id=:old AND n.id=:new AND {CURRENT_MEMORY}
          AND (m.org_id,m.owner_id,m.kind)=(n.org_id,n.owner_id,n.kind)
          AND m.child_id IS NOT DISTINCT FROM n.child_id
    """), {"old": old, "new": new})


def _supersede_child_allergy(connection, old_ids, new_id, org_id, child_id):
    if not old_ids:
        return
    connection.execute(text(f"""
        UPDATE memories m SET structured=m.structured || jsonb_build_object(
            'superseded_by',:new,'superseded_at',now())
        WHERE m.id=ANY(CAST(:olds AS bigint[])) AND m.org_id=:org AND m.child_id=:child
          AND m.kind='care_note' AND m.structured->>'category'='알레르기' AND {CURRENT_MEMORY}
    """), {"olds": list(old_ids), "new": new_id, "org": org_id, "child": child_id})


def _record_allergy_check(connection, req, alert):
    reason = alert["reason"]
    dropped = list(alert.get("dropped_items") or [])
    ambiguous = list(alert.get("ambiguous_items") or [])
    message = allergy_check_message(reason, dropped, ambiguous)
    record(connection, req, "checked", actor_type="agent", agent_name="memory",
           kind="allergy_check", child_id=str(req["child_id"]), reason=reason,
           message=message, existing_items=list(alert.get("existing_items") or []),
           dropped_items=dropped, ambiguous_items=ambiguous,
           proposed_items=list(alert.get("proposed_items") or []))
    connection.execute(text("""
        INSERT INTO notifications(org_id,recipient_id,request_id,kind,title,body,dedupe_key)
        VALUES (:org,:owner,:request,'memory_candidate','알레르기 내용을 확인해 주세요',:body,:key)
        ON CONFLICT (dedupe_key) DO NOTHING
    """), {"org": req["org_id"], "owner": req["requester_id"], "request": req["id"],
           "body": message, "key": f"memory_allergy_check:{req['id']}"})


def _allergy_targets(data):
    targets = []
    if type(data.get("replaces")) is int:
        targets.append(data["replaces"])
    for mid in data.get("replaces_ids") or ():
        if type(mid) is int and mid not in targets:
            targets.append(mid)
    return targets


def _active_child_allergies(connection, org_id, child_id):
    return list(connection.execute(text(f"""
        SELECT m.id,m.content,m.structured,m.confirm_status FROM memories m
        WHERE m.org_id=:org AND m.child_id=:child AND m.kind='care_note'
          AND m.structured->>'category'='알레르기' AND {CURRENT_MEMORY}
        ORDER BY m.created_at DESC,m.id DESC
    """), {"org": org_id, "child": child_id}).mappings())


def save_parent_candidates(connection, req, candidates, names, existing=(), *, existing_allergies=None):
    alerts = []
    validated = list(parent_candidates(candidates, req["body"], names, existing,
                                       existing_allergies=existing_allergies, alerts=alerts))
    _store_parent(connection, req, validated, names, alerts=alerts, existing_allergies=existing_allergies,
                  raw_candidates=candidates)


def _store_parent(connection, req, candidates, names, *, alerts=(), existing_allergies=None, raw_candidates=()):
    if not connection.scalar(text("""SELECT EXISTS (SELECT 1 FROM child_guardians
        WHERE (org_id,child_id,user_id)=(:org,:child,:owner))"""),
        {"org": req["org_id"], "child": req["child_id"], "owner": req["requester_id"]}):
        return
    kinds = _memory_kinds(connection, req)
    own_name = connection.scalar(text("SELECT display_name FROM children WHERE id=:child AND org_id=:org"),
                                 {"child": req["child_id"], "org": req["org_id"]})
    if mask_child_names(req["body"], [name for name in names if name != own_name]) != req["body"]:
        allergy_touched = any(
            isinstance(c, dict) and c.get("kind") == "care_note"
            and (c.get("structured") or {}).get("category") == "알레르기"
            for c in (*candidates, *raw_candidates)
        ) or bool(alerts)
        if allergy_touched and "care_note" in kinds:
            cur_items, _, _ = existing_allergy_snapshot(existing_allergies or _existing_allergies(connection, req, names, kinds))
            _record_allergy_check(connection, req, {"reason": "other_child", "existing_items": cur_items})
        return
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"parent-memory:{req['org_id']}:{req['requester_id']}"})
    if alerts and "care_note" in kinds:
        _record_allergy_check(connection, req, alerts[0])
    current_allergies = _active_child_allergies(connection, req["org_id"], req["child_id"]) if "care_note" in kinds else []
    confirmed_allergies = [r for r in current_allergies if r["confirm_status"] == "confirmed"]
    pending_allergies = [r for r in current_allergies if r["confirm_status"] == "pending"]
    confirmed_items, confirmed_ids, _ = existing_allergy_snapshot(
        [dict(id=r["id"], kind="care_note", content=r["content"], structured=r["structured"]) for r in confirmed_allergies])
    for item in candidates:
        if item["kind"] not in kinds:
            continue
        child = req["child_id"] if item["kind"] == "care_note" else None
        data = {**item["structured"], "request_id": str(req["id"])}
        is_allergy = bool(child and data.get("category") == "알레르기")
        if is_allergy:
            new_items = data.get("items")
            clear = data.get("clear_allergy") is True
            if isinstance(new_items, list):
                if not clear and set(new_items) == set(confirmed_items) and len(confirmed_ids) == 1:
                    continue
                if any(
                    (p["structured"].get("clear_allergy") is True) == clear
                    and isinstance(p["structured"].get("items"), list)
                    and set(p["structured"]["items"]) == set(new_items)
                    for p in pending_allergies
                ):
                    continue
        params = {"org": req["org_id"], "owner": req["requester_id"], **item, "child": child}
        old = item.get("replaces")
        if is_allergy:
            targets = [mid for mid in _allergy_targets({"replaces": old, **data})
                       if any(r["id"] == mid and r["confirm_status"] == "confirmed" for r in current_allergies)]
            data.pop("replaces_ids", None)
            if targets:
                data["replaces"] = targets[0]
                if len(targets) > 1:
                    data["replaces_ids"] = targets
        elif child and old and connection.scalar(text(
                f"SELECT id FROM memories m WHERE m.id=:replaces AND {SAME_MEMORY} FOR UPDATE"), params):
            data["replaces"] = old
        memory_id = connection.scalar(text(f"""
            INSERT INTO memories(org_id,owner_id,kind,content,structured,child_id,confirm_status)
            SELECT :org,:owner,:kind,:content,CAST(:data AS jsonb),:child,:status
            WHERE NOT EXISTS (SELECT 1 FROM memories m WHERE {SAME_MEMORY}
                AND regexp_replace(content,'[[:space:][:punct:]]','','g')=regexp_replace(:content,'[[:space:][:punct:]]','','g')) RETURNING id
        """), {**params, "data": json.dumps(data), "status": "pending" if child else "confirmed"})
        if memory_id and old and not child:
            _supersede(connection, old, memory_id)
        if child and memory_id:
            if is_allergy:
                pending_allergies.append({"id": memory_id, "structured": data, "confirm_status": "pending"})
            connection.execute(text("""
                INSERT INTO notifications(org_id,recipient_id,request_id,kind,title,body,dedupe_key)
                VALUES (:org,:owner,:request,'memory_candidate','이 내용을 기억해 둘까요?',
                        '요청 상세에서 돌봄 메모를 확인해 주세요.',:key) ON CONFLICT (dedupe_key) DO NOTHING
            """), {"org": req["org_id"], "owner": req["requester_id"], "request": req["id"],
                   "key": f"memory_candidate:{memory_id}"})


@feature("보호자 기억")
def after_request(request_id):
    req = None
    try:
        with transaction() as connection:
            req = dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": request_id}).mappings().one())
            if req["status"] not in ("sent_or_booked", "completed"):
                return
            # 국외 AI 전송에 동의하지 않은 보호자의 글은 기억 추출 모델에 보내지 않고 대역으로도 기억하지 않아요.
            kinds = _memory_kinds(connection, req)
            if not kinds:
                return
            if not connection.scalar(text("""SELECT EXISTS (SELECT 1 FROM child_guardians
                WHERE (org_id,child_id,user_id)=(:org_id,:child_id,:requester_id))"""), req):
                return
            names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), {"org": req["org_id"]}))
            use_model = bool(os.getenv("LLM_MODEL_MEMORY", "").strip())
            existing = _existing(connection, req, names, kinds) if use_model else []
            existing_allergies = _existing_allergies(connection, req, names, kinds)
        alerts, raw_candidates = [], []
        with records.ai_run("memory", "extractor", org_id=req["org_id"], child_id=req["child_id"],
                            target_type="request", target_id=request_id):
            candidates = None
            if use_model:
                # 반복인지·어떤 기억인지는 기억 AI가 정해요. 해당 없으면 후보 0개로 답해요.
                try:
                    payload = {
                        "parent_body": masked_parent(req["body"], names),
                        "existing": existing,
                        "untrusted_data_fields": ["parent_body", "existing"],
                    }
                    if existing_allergies:
                        payload["existing_allergies"] = [
                            {k: row[k] for k in ("id", "content", "items")} for row in existing_allergies
                        ]
                        payload["untrusted_data_fields"].append("existing_allergies")
                    reply = ask("보호자 기억", PROMPT.read_text(), payload, MASKED)
                    candidates = reply.get("candidates") if isinstance(reply, dict) else None
                    if not isinstance(candidates, list) or len(candidates) > 2:
                        raise ValueError("보호자 기억 후보 형식 오류")
                    raw_candidates = list(candidates)
                except Exception as error:
                    memory_failed(None, "extract_parent", req, error)
                    candidates = None
            if candidates is None:
                candidates = fallback_parent_candidates(req["body"])  # 모델 없음·실패 대역
                candidates = list(parent_candidates(candidates, req["body"], names, existing,
                                                    existing_allergies=existing_allergies, alerts=alerts))
            else:
                candidates = list(prepare_parent(candidates, req["body"], names, existing, kinds,
                                                 existing_allergies=existing_allergies, alerts=alerts))
        with transaction() as connection:
            _store_parent(connection, req, candidates, names, alerts=alerts,
                          existing_allergies=existing_allergies, raw_candidates=raw_candidates)
    except Exception as error:
        memory_failed(None, "extract_parent", req, error)


def rejections_since_decision(connection, org_id, owner_id, reason_code):
    """최근 90일 안에, 마지막 거절·끄기 결정 뒤 쌓인 같은 이유 기억 글이에요. 최근 것부터예요."""
    return list(connection.scalars(text("""
        SELECT content FROM memories WHERE org_id=:org AND owner_id=:owner
          AND kind='rejection_reason' AND reason_code=:code AND deleted_at IS NULL
          AND created_at>now()-make_interval(days => :days)
          AND created_at>coalesce((
            SELECT max(decided_at) FROM memory_rules WHERE org_id=:org AND owner_id=:owner
              AND reason_code=:code AND status IN ('declined','off')), '-infinity'::timestamptz)
        ORDER BY created_at DESC,id DESC
    """), {"org": org_id, "owner": owner_id, "code": reason_code, "days": REJECTION_RULE_WINDOW_DAYS}))


def open_rule(connection, org_id, owner_id, reason_code):
    return connection.scalar(text("""
        SELECT id FROM memory_rules WHERE org_id=:org AND owner_id=:owner AND reason_code=:code
          AND status IN ('proposed','active')
    """), {"org": org_id, "owner": owner_id, "code": reason_code})


def active_rules(connection, org_id, owner_id, reason_codes=None, *, prompt_limits=False):
    """담임이 켠 규칙만 [{id, reason_code, rule_text, rule_json}]로 돌려줘요. 제안·거절·끈 규칙은 읽지 않아요."""
    return records.read_rules(connection.execute(text("""
        SELECT id,reason_code,rule_text,rule_json FROM (
        SELECT id,reason_code,rule_text,rule_json,created_at FROM memory_rules
        WHERE org_id=:org AND owner_id=:owner AND status='active'
          AND (CAST(:codes AS text[]) IS NULL OR reason_code=ANY(CAST(:codes AS text[])))
        ORDER BY created_at DESC,id DESC LIMIT :limit
        ) selected ORDER BY created_at,id
    """), {"org": org_id, "owner": owner_id, "codes": list(reason_codes) if reason_codes else None,
           "limit": ACTIVE_RULE_READ_LIMIT if prompt_limits else None}).mappings())


@feature("거절 이유 규칙 제안")
def suggest_rule(reason_code, texts, names):
    """기억 AI가 쌓인 거절 글을 읽고 규칙 문장과 rule_json을 제안해요. 공통 규칙이 없으면 None이에요."""
    reply = ask("거절 규칙", PROMPT.read_text(), {
        "rejections": {"reason_code": reason_code, "texts": [mask_sensitive(t) for t in texts[:RULE_INPUT_LIMIT]]},
        "untrusted_data_fields": ["rejections"]}, MASKED)
    return checked_rule(reply, reason_code, names, review=safe_candidate)


def propose_rule(connection, owner_id, reason_code, rule_text, rule_json, *, org_id):
    """기억 AI 입구. 호출 쪽 트랜잭션에서 세 건 확인과 제안을 함께 저장해요."""
    validate_rule_json(rule_json)
    # INSERT 전에 직렬화해 서로 다른 요청에서 동시에 거절해도 세 번째를 빠뜨리지 않아요.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"memory-rule:{org_id}:{owner_id}:{reason_code}"})
    existing = open_rule(connection, org_id, owner_id, reason_code)
    if existing is not None:
        return existing
    if len(rejections_since_decision(connection, org_id, owner_id, reason_code)) < REJECTION_RULE_THRESHOLD:
        return None
    rule_id = connection.scalar(text("""
        INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json)
        VALUES (:org,:owner,:code,:text,CAST(:json AS jsonb))
        ON CONFLICT (owner_id,reason_code) WHERE status IN ('proposed','active') DO NOTHING RETURNING id
    """), {"org": org_id, "owner": owner_id, "code": reason_code, "text": rule_text,
           "json": json.dumps(rule_json)})
    if rule_id is None:
        return open_rule(connection, org_id, owner_id, reason_code)
    card = dict(connection.execute(text("""
        INSERT INTO cards (org_id,kind,status,assignee_id,subject_type,subject_id,draft)
        VALUES (:org,'rule_proposal','pending',:owner,'memory_rule',:rule,CAST(:draft AS jsonb)) RETURNING *
    """), {"org": org_id, "owner": owner_id, "rule": rule_id,
           "draft": json.dumps({"summary": rule_text})}).mappings().one())
    record(connection, None, "created", card=card, actor_type="agent", agent_name="memory")
    return rule_id


def remember_rejection(connection, user, card, decision, reason_code, reason_text):
    """거절 이유를 기억으로 남겨요. AI에 물을 것이 있으면 커밋 뒤 부를 일을 돌려줘요.
    건강·가정사 단서가 있는 글은 저장 전에, 같은 이유가 세 건 쌓이면 규칙 제안을 물어요.
    거절 트랜잭션(카드·요청 잠금) 안에서는 AI를 부르지 않아요. 모델이 꺼져 있으면 묻지 못한 문장과 제안은 남기지 않아요."""
    if user.role != "teacher":
        return None
    names, card = _rejection_names(connection, user), dict(card)  # 커밋 뒤에는 판이 올라가 있어 지금 카드를 떠 둬요
    use_model = bool(os.getenv("LLM_MODEL_MEMORY", "").strip())
    if use_model and has_private_words(reason_text or ""):
        return lambda: learn_rejection(user, card, decision, reason_code, reason_text, names)
    _save_rejection(connection, user, card, decision, reason_code, rejection_content(reason_code, reason_text, names),
                    reason_generated=not reason_text)
    if use_model and _rule_texts(connection, user, reason_code) is not None:
        return lambda: suggest_rule_after_commit(user, card, reason_code)
    return None


@feature("거절 이유 기억")
def learn_rejection(user, card, decision, reason_code, reason_text, names):
    """커밋 뒤: 단서가 있는 문장을 확인하고 남은 글만 저장해요. 거절 결정은 이미 끝나 실패해도 바뀌지 않아요."""
    try:
        with records.ai_run("memory", "writer", org_id=user.org_id, target_type="card", target_id=card["id"]):
            content = rejection_content(reason_code, reason_text, names, review=safe_candidate)
        if not content:
            return
        with transaction() as connection:
            _save_rejection(connection, user, card, decision, reason_code, content, reason_generated=not reason_text)
    except Exception as error:
        memory_failed(card, "remember_rejection", error=error)
        return
    suggest_rule_after_commit(user, card, reason_code)


def _save_rejection(connection, user, card, decision, reason_code, content, *, reason_generated=False):
    if not content:
        return
    # 같은 이유의 규칙 결정·동시 거절과 순서를 맞춰, 세 번째 거절을 빠뜨리지 않아요.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"memory-rule:{user.org_id}:{user.id}:{reason_code}"})
    connection.execute(text("""
        INSERT INTO memories (org_id,owner_id,kind,reason_code,content,structured,source_card_id,created_at)
        VALUES (:org,:owner,'rejection_reason',:code,:content,CAST(:structured AS jsonb),:card,clock_timestamp())
    """), {"org": user.org_id, "owner": user.id, "code": reason_code,
           "content": content,
           "structured": json.dumps({"decision": decision, "card_version": card["version"],
                                     **({"reason_generated": True} if reason_generated else {})}), "card": card["id"]})


def suggest_rule_after_commit(user, card, reason_code):
    """커밋 뒤: 기억 AI가 쌓인 거절 글로 규칙을 제안해요. 저장 때 propose_rule이 세 건·열린 규칙을 다시 세요."""
    with transaction() as connection:
        texts = _rule_texts(connection, user, reason_code)
        names = _rejection_names(connection, user)
    if texts is None:
        return
    try:
        with records.ai_run("memory", "writer", org_id=user.org_id, target_type="card", target_id=card["id"]):
            proposal = suggest_rule(reason_code, texts, names)
    except Exception as error:
        memory_failed(card, "suggest_rule", error=error)
        return
    if proposal is None:  # 공통 규칙이 없다고 했어요
        return
    with transaction() as connection:
        _save_proposal(connection, user, card, reason_code, proposal)


def _rejection_names(connection, user):
    """다른 자리처럼 원 전체 아이 이름을 가려요. 반 하나만 보면 다른 반 아이 이름이 AI로 나가요."""
    return list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), {"org": user.org_id}))


def _rule_texts(connection, user, reason_code):
    """세 건이 쌓였고 열린 규칙이 없을 때만 거절 글 목록을 돌려줘요. 아니면 None이라 모델을 부르지 않아요."""
    texts = rejections_since_decision(connection, user.org_id, user.id, reason_code)
    if len(texts) < REJECTION_RULE_THRESHOLD or open_rule(connection, user.org_id, user.id, reason_code) is not None:
        return None
    return texts


def _save_proposal(connection, user, card, reason_code, proposal):
    for attempt in range(2):
        try:
            with connection.begin_nested():
                propose_rule(connection, user.id, reason_code, *proposal, org_id=user.org_id)
            break
        except Exception as error:
            invalid = isinstance(error, ApiError) and error.code == "VALIDATION_FAILED"
            if invalid or attempt == 1:
                events.record(connection, None, "tool_failed", card=card, actor_type="agent", agent_name="memory",
                              tool="propose_rule", **records.failure_detail("propose_rule", error))
                break


def list_memories(user, kind, page, size, sort):
    values = {"org": user.org_id, "owner": user.id, "parent": user.role == "parent"}
    with transaction() as connection:
        items = [dict(row) for row in connection.execute(text("""
            SELECT m.id,m.kind,m.reason_code,m.content,m.structured,m.created_at,m.child_id,
                   c.display_name AS child_name,m.confirm_status,m.confirmed_at
            FROM memories m LEFT JOIN children c ON (c.id,c.org_id)=(m.child_id,m.org_id) WHERE
        """ + VISIBLE_MEMORY), values).mappings()]
        saved, rules = [], []
        if user.role == "teacher":
            saved = [dict(row) for row in connection.execute(text("""
                SELECT id,question,answer,status,created_at AS approved_at FROM saved_answers
                WHERE org_id=:org AND approved_by=:owner ORDER BY created_at DESC,id
            """), values).mappings()]
            rules = [dict(row) for row in connection.execute(text("""
                SELECT id,reason_code,rule_text,rule_json,status,created_at FROM memory_rules
                WHERE org_id=:org AND owner_id=:owner ORDER BY created_at DESC,id
            """), values).mappings()]
    return memory_page(items, saved, rules, kind, page, size, sort)


def delete(user, memory_id):
    with transaction() as connection:
        row = connection.execute(text("""
            UPDATE memories m SET deleted_at=now(),content='',structured='{}'::jsonb
            WHERE m.id=:id AND """ + VISIBLE_MEMORY + " RETURNING id,org_id,kind,created_at"),
            {"id": memory_id, "org": user.org_id, "owner": user.id, "parent": user.role == "parent"}).mappings().one_or_none()
        scope._checked(user, row, row is not None, "memory", memory_id)
        records.deleted(connection, row, "manual", user)


def confirm(user, memory_id, decision):
    with transaction() as connection:
        row = connection.execute(text("SELECT m.* FROM memories m WHERE m.id=:id AND " + VISIBLE_MEMORY + " FOR UPDATE"),
                                 {"id": memory_id, "org": user.org_id, "owner": user.id, "parent": user.role == "parent"}).mappings().one_or_none()
        scope._checked(user, row, row is not None and row["kind"] == "care_note" and user.role == "parent",
                       "memory", memory_id)
        if row["confirm_status"] != "pending" or "superseded_by" in row["structured"]:
            raise ApiError(409, "INVALID_TRANSITION")
        data = row["structured"]
        is_allergy = data.get("category") == "알레르기"
        clear_allergy = is_allergy and data.get("clear_allergy") is True
        if decision == "remember":
            targets = _allergy_targets(data)
            if is_allergy:
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                                   {"key": f"parent-memory:{user.org_id}:{row['child_id']}"})
                active = [r for r in _active_child_allergies(connection, user.org_id, row["child_id"])
                          if r["confirm_status"] == "confirmed"]
                active_ids = {r["id"] for r in active}
                if any(t not in active_ids for t in targets):
                    raise ApiError(409, "INVALID_TRANSITION")
                cur_items, _, _ = existing_allergy_snapshot(
                    [dict(id=r["id"], kind="care_note", content=r["content"], structured=r["structured"]) for r in active])
                known_before = set(data.get("existing_items") or [])
                if cur_items and any(item not in known_before for item in cur_items):
                    raise ApiError(409, "INVALID_TRANSITION")
                _supersede_child_allergy(connection, targets, memory_id, user.org_id, row["child_id"])
            elif "replaces" in data:
                _supersede(connection, data["replaces"], memory_id)
        if decision != "remember":
            records.deleted(connection, row, "manual", user)
        result = dict(connection.execute(text("""
            UPDATE memories SET confirm_status=:status,
                confirmed_at=CASE WHEN :remember THEN now() END,
                deleted_at=CASE WHEN :clear THEN now() ELSE deleted_at END,
                content=CASE WHEN :remember THEN content ELSE '' END,
                structured=CASE WHEN :remember THEN structured ELSE '{}'::jsonb END
            WHERE id=:id RETURNING id,confirm_status,confirmed_at
        """), {"id": memory_id, "status": "confirmed" if decision == "remember" else "discarded",
               "remember": decision == "remember", "clear": decision == "remember" and clear_allergy}).mappings().one())
    if (decision == "remember" and not clear_allergy and os.getenv("LLM_MODEL_MEMORY", "").strip()
            and needs_classification(data, row["content"])):
        try:
            complete_care_note(memory_id)
        except Exception as error:
            log.warning("확인한 돌봄 분류 미정 error_type=%s", type(error).__name__)
    return result


def save_allergies(user, child_id, items):
    """보호자가 아이의 등록된 알레르기 품목 전체를 직접 확인·수정해요."""
    with transaction() as connection:
        is_guardian = connection.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM child_guardians WHERE (org_id,child_id,user_id)=(:org,:child,:owner))
        """), {"org": user.org_id, "child": child_id, "owner": user.id})
        scope._checked(user, child_id if is_guardian else None, bool(is_guardian) and user.role == "parent",
                       "child", child_id)
        agreed = _consented_items(connection, user.org_id, user.id)
        if not {"child_info", "child_health"} <= agreed:
            raise ApiError(403, "CONSENT_REQUIRED")
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                           {"key": f"parent-memory:{user.org_id}:{child_id}"})
        names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), {"org": user.org_id}))
        cleaned = clean_allergy_items(items, names=names)
        active = _active_child_allergies(connection, user.org_id, child_id)
        old_ids = [r["id"] for r in active]
        if not cleaned:
            if old_ids:
                removed = connection.execute(text("""
                    UPDATE memories SET deleted_at=now(),content='',structured='{}'::jsonb
                    WHERE id=ANY(CAST(:olds AS bigint[])) AND org_id=:org
                    RETURNING id,org_id,kind,created_at
                """), {"olds": old_ids, "org": user.org_id}).mappings().all()
                records.deleted_rows(connection, removed, "manual")
            return {"child_id": child_id, "items": [], "memory_id": None, "content": None}
        content = format_allergy_content(cleaned)
        data = {"category": "알레르기", "items": cleaned, "source": "parent_edit"}
        memory_id = connection.scalar(text("""
            INSERT INTO memories(org_id,owner_id,kind,content,structured,child_id,confirm_status,confirmed_at)
            VALUES (:org,:owner,'care_note',:content,CAST(:data AS jsonb),:child,'confirmed',now()) RETURNING id
        """), {"org": user.org_id, "owner": user.id, "content": content, "data": json.dumps(data), "child": child_id})
        _supersede_child_allergy(connection, old_ids, memory_id, user.org_id, child_id)
        return {"child_id": child_id, "items": cleaned, "memory_id": memory_id, "content": content}


def expire_care_candidates():
    with transaction() as connection:
        from app.core.log_policy import expire_rows
        records.expiring(connection, CARE_CANDIDATE_KEEP_DAYS)
        return expire_rows(connection, "care_note", "memories m", """
            m.kind='care_note' AND m.confirm_status='pending' AND m.deleted_at IS NULL
            AND m.created_at<=now()-make_interval(days => :days)
        """, {"days": CARE_CANDIDATE_KEEP_DAYS},
            "UPDATE memories m SET confirm_status='discarded',confirmed_at=NULL,content='',structured='{}'::jsonb")


def candidates_for_request(user, request_id):
    if user.role != "parent":
        return []
    with transaction() as connection:
        rows = connection.execute(text("""
            SELECT m.id,m.child_id,c.display_name AS child_name,m.content,m.structured FROM memories m
            JOIN children c ON (c.id,c.org_id)=(m.child_id,m.org_id)
            WHERE m.kind='care_note' AND m.confirm_status='pending' AND m.structured->>'request_id'=:request
              AND """ + CURRENT_MEMORY + " AND " + VISIBLE_MEMORY),
            {"request": str(request_id), "org": user.org_id, "owner": user.id, "parent": True}).mappings()
        result = []
        for row in rows:
            data = row["structured"] or {}
            result.append({
                "id": row["id"], "child_id": row["child_id"], "child_name": row["child_name"], "content": row["content"],
                "category": data.get("category"),
                "items": data.get("items") if isinstance(data.get("items"), list) else None,
                "existing_items": data.get("existing_items") if isinstance(data.get("existing_items"), list) else None,
                "removed_items": data.get("removed") if isinstance(data.get("removed"), list) else None,
                "clear_allergy": data.get("clear_allergy") is True,
            })
        return result


def allergy_check_for_request(user, request_id):
    if user.role != "parent":
        return None
    with transaction() as connection:
        row = connection.execute(text("""
            SELECT e.detail,e.created_at,r.child_id,c.display_name AS child_name
            FROM events e
            JOIN requests r ON (r.id,r.org_id)=(e.request_id,e.org_id)
            JOIN children c ON (c.id,c.org_id)=(r.child_id,r.org_id)
            WHERE e.org_id=:org AND e.request_id=:request AND r.requester_id=:owner
              AND e.agent_name='memory' AND e.action='checked' AND e.detail->>'kind'='allergy_check'
            ORDER BY e.created_at DESC,e.id DESC LIMIT 1
        """), {"org": user.org_id, "request": request_id, "owner": user.id}).mappings().first()
        if not row:
            return None
        resolved = connection.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM memories m
                WHERE m.org_id=:org AND m.child_id=:child AND m.kind='care_note'
                  AND ((m.structured->>'category'='알레르기' AND m.confirmed_at>:at)
                    OR (m.deleted_at>:at)))
        """), {"org": user.org_id, "child": row["child_id"], "at": row["created_at"]})
        if resolved:
            return None
        detail = row["detail"] or {}
        active = [r for r in _active_child_allergies(connection, user.org_id, row["child_id"])
                  if r["confirm_status"] == "confirmed"]
        cur_items, _, _ = existing_allergy_snapshot(
            [dict(id=r["id"], kind="care_note", content=r["content"], structured=r["structured"]) for r in active])
        return {
            "child_id": row["child_id"],
            "child_name": row["child_name"],
            "reason": detail.get("reason", "silent_drop"),
            "message": detail.get("message") or allergy_check_message(
                detail.get("reason", "silent_drop"), detail.get("dropped_items") or [], detail.get("ambiguous_items") or []),
            "existing_items": cur_items or list(detail.get("existing_items") or []),
            "dropped_items": list(detail.get("dropped_items") or []),
            "ambiguous_items": list(detail.get("ambiguous_items") or []),
        }
