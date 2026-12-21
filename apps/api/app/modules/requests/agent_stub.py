"""legacy 접수 전용. A 배정이 있으면 실행하지 않는다."""

import json
from datetime import datetime

from app.core.pii_fields import pii_json, pii_text
from sqlalchemy import text

from agents.graphs.answer import WRITE_FAILED, card_text
from app.modules.orchestration import flow_audit
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.core.request_id import active_trace_id
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft
from app.modules.requests import audit, commands
from app.modules.requests.commands import homeroom_teacher as homeroom_teacher
from app.core.db import transaction
from app.core.request_rules import direct_notice_kind
from app.modules.requests.supervisor import classify_request, validate_proposal
from app.core.schedule import KST, due_at
from app.modules.requests.complaints import REPEAT_REPORT_AT, repeat_count
from app.modules.requests.events import record, set_status
from app.modules.consultations.slots import propose_slots
from app.modules.documents.answer import asked_on, graph_enabled
from app.modules.documents.public_sources import attach_law_evidence, forecast_evidence, prefetch_public


def save_fields(connection, req, fields, teacher):
    commands.save_fields(connection, req["org_id"], req["id"], fields)
    commands.assign(connection, req["org_id"], req["id"], teacher)
    req.update(fields, assignee_id=teacher)


def new_card(connection, req, kind, assignee, draft=None, *, check=None, evidence=None):
    prior = None
    thread = req.get("graph_thread_id") if kind != "director_report" else None
    if kind != "director_report" and not thread:
        # 거절한 카드와 같은 트랜잭션에서 만든 후속 카드만 해당 thread를 이어받는다.
        prior = connection.execute(text("""
            SELECT c.id,c.graph_thread_id FROM events e JOIN cards c ON c.id=e.card_id
            WHERE e.request_id=:id AND e.action='rejected' AND c.kind=:kind
              AND c.graph_thread_id IS NOT NULL AND e.xmin=pg_current_xact_id()::xid
        """), dict(id=req["id"], kind=kind)).one_or_none()
        if prior:
            thread = prior.graph_thread_id
        else:
            return cards._create(connection, req["org_id"], dict(work_type=req["type"], trace_id=active_trace_id.get()),
                                 req, dict(assignee_id=assignee, status="pending" if assignee else "unassigned"),
                                 CardDraft(kind, "legacy", dict(draft or {}, check_result=check, evidence=evidence or [])))
    # shortcut: 09가 thread 연결과 알림 없는 원장 카드 생성을 지원하면 이 legacy INSERT도 이관한다.
    content, chunks = cards._split(draft or {}, evidence or [])
    card = dict(connection.execute(pii_json("""
        INSERT INTO cards (org_id,request_id,kind,status,assignee_id,due_at,draft,check_result,graph_thread_id)
        VALUES (:org,:request,:kind,:status,:assignee,:due,CAST(:draft AS jsonb),CAST(:check AS jsonb),:thread) RETURNING *
    """, reads=('cards.check_result', 'cards.draft'), writes={"draft": 'cards.draft', "check": 'cards.check_result'}), {"org": req["org_id"], "request": req["id"], "kind": kind,
           "status": "pending" if assignee else "unassigned", "assignee": assignee,
           "due": due_at(req["created_at"], req["type"], req["risk_level"], kind),
           "draft": json.dumps(content), "check": json.dumps(check) if check else None, "thread": thread}).mappings().one())
    if chunks:
        cards._evidence(connection, req["org_id"], card["id"], chunks)
    record(connection, req, "created", card=card, actor_type="agent", agent_name="supervisor",
           **({"replaces": str(prior.id)} if prior else {}))
    return card


def open_director_report(connection, req):
    return connection.execute(pii_json("""
        SELECT * FROM cards WHERE request_id=:id AND kind='director_report' AND status NOT IN ('done','rejected')
        ORDER BY created_at,id LIMIT 1
    """, reads=('cards.check_result', 'cards.draft')), {"id": req["id"]}).mappings().one_or_none()


def escalate_request(connection, req, director, *, reason="risk", draft=None):
    """요청 행을 잠근 호출자가 처음 접수·새 글의 원장 보고와 알림을 한 번만 만든다."""
    report = open_director_report(connection, req)
    if report is None:
        report = new_card(connection, req, "director_report", director, {"summary": req["body"][:60], **(draft or {})})
    set_status(connection, req, "escalated", action="escalated", card=report,
               actor_type="agent", agent_name="supervisor", reason=reason, **flow_audit.legacy(True))


def draft_outside_lock(initial, first, prefetched):
    """자료·검사 AI(최악 수십 분)를 요청 행 잠금 밖에서 부른다. 저장은 run_request의 짧은 잠금 트랜잭션에서만 한다.

    긴급만 초안을 건너뛴다. 판단 필요는 초안을 미리 써 두고, 재분류 전까지는 승인을 막는다(cards.py).
    """
    from app.modules.memories.records import dialogue_read
    dialogue_read(initial, (initial,), initial["body"], len(initial["body"]), "legacy")
    if initial["type"] != "inquiry" or not graph_enabled() or first.get("risk_level") == "urgent":
        return None
    forecast = None
    day, fetched = prefetched.get("forecast", (None, None))
    if fetched:  # 못 가져온 예보는 여기서 다시 부르지 않는다
        try:
            with transaction() as connection:  # 공공 자료는 같은 내용이면 같은 조각이라, 초안을 버려도 남아서 문제없다
                forecast = forecast_evidence(connection, initial["org_id"], day, forecast=fetched)
        except Exception:
            forecast = None
    from app.modules.documents.reply_service import legacy_answer
    return legacy_answer(initial, forecast=forecast)


def _answer_fields(answer):
    return {**{key: answer[key] for key in ("no_evidence", "conflict")},
            **({"teacher_note": answer["teacher_note"]} if answer.get("teacher_note") else {})}


def fill_late_draft(connection, req, answer, prefetched):
    """3분을 넘겨 실행기가 빈 카드로 넘긴 뒤에 도착한 초안이에요. 아직 아무도 손대지 않은 빈 카드일 때만 채워요.
    담임이 열어 둔 화면에는 '새 AI 초안이 도착했어요'로 보여요(쓰던 글을 덮지 않아요)."""
    late = card_text(answer) if answer else ""
    if not late or req["risk_level"] == "urgent":
        return
    if not connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM events WHERE request_id=:id AND detail->>'handoff_reason'='ai_timeout')
    """), {"id": req["id"]}):
        return
    rows = connection.execute(pii_json("SELECT * FROM cards WHERE request_id=:id FOR UPDATE", reads=('cards.check_result', 'cards.draft')),
                               {"id": req["id"]}).mappings().all()
    if len(rows) != 1:
        return
    card = rows[0]
    if (card["kind"] != "reply_draft" or card["status"] not in ("pending", "unassigned") or card["version"] != 1
            or card["draft"].get("text")):
        return
    draft = {**card["draft"], "summary": req["body"][:60], "text": late, **_answer_fields(answer)}
    cards.update_card(connection, req["org_id"], card["id"], card["version"],
                      dict(draft=draft, check_result=answer.get("check_result"), evidence=answer["evidence"]))
    saved = cards.get_card(connection, req["org_id"], card["id"])
    if req["type"] == "complaint":
        attach_law_evidence(connection, saved, req, prefetched, answer)
    record(connection, req, "drafted", card=saved, actor_type="agent", agent_name="document", late=True)


def run_request(request_id, prepared_answer=None, prepared_fields=None):
    # LLM 호출은 요청 행 잠금 밖에서 한다. 요청 본문·유형은 접수 후 고정이다.
    with transaction() as connection:
        if store.started_design(connection, "request", request_id) == "a":
            return
        initial = connection.execute(pii_text("""
            SELECT id,type,body,status,org_id,classroom_id,requester_id,child_id,created_at FROM requests WHERE id=:id
        """, reads=('requests.body',)), {"id": request_id}).mappings().one_or_none()
        if initial is None or initial["status"] not in ("received", "classified", "assigned", "needs_info"):
            return
        has_card = connection.scalar(text("SELECT EXISTS (SELECT 1 FROM cards WHERE request_id=:id)"),
                                     {"id": request_id})
        # 기존 규칙대로 needs_info 문의·민원만 카드가 있어도 다시 처리한다.
        if has_card and (initial["status"] != "needs_info" or initial["type"] == "consultation"):
            return
    if initial["type"] not in ("inquiry", "consultation", "complaint"):
        return
    first = prepared_fields if prepared_fields is not None else audit.classify(initial, initial["body"], propose=classify_request)
    # 법령·예보 공공 API(법령은 최악 약 20초)는 DB 연결을 잡기 전에 가져와 둔다(T52). 저장만 아래 트랜잭션에서 한다.
    notice = direct_notice_kind(initial["type"], initial["body"], first)
    prefetched = {} if notice else prefetch_public(initial["type"], initial["body"], first["topic_key"],
                                 asked_on(initial) or datetime.now(KST).date(),
                                 with_forecast=graph_enabled() and prepared_answer is None and prepared_fields is None,
                                 risk_category=first.get("risk_category"))
    drafted = None if notice else (prepared_answer if prepared_answer is not None
                                  else draft_outside_lock(initial, first, prefetched))
    with transaction() as connection:
        row = connection.execute(pii_json("SELECT * FROM requests WHERE id=:id FOR UPDATE", reads=('requests.title', 'requests.body', 'requests.care_detail')),
                                 {"id": request_id}).mappings().one_or_none()
        if (row is not None and row["status"] == "awaiting_review" and row["body"] == initial["body"]
                and row["type"] in ("inquiry", "complaint")):
            return fill_late_draft(connection, dict(row), drafted, prefetched)
        if row is None or row["status"] not in ("received", "classified", "assigned", "needs_info"):
            return
        req = dict(row)
        if req["type"] not in ("inquiry", "consultation", "complaint"):
            return
        # 중복 실행은 요청 행 잠금으로 직렬화하고 카드를 늘리지 않아요.
        has_card = connection.scalar(text("SELECT EXISTS (SELECT 1 FROM cards WHERE request_id=:id)"), {"id": request_id})
        if has_card and (req["status"] != "needs_info" or req["type"] == "consultation"):
            return
        fields = (first if req["type"] == initial["type"] and req["body"] == initial["body"]
                  else validate_proposal(req["type"], req["body"], {}))
        if req["type"] == "complaint" and fields["topic_key"] != "other":
            # 서로 다른 요청의 동시 분류도 앞선 커밋을 포함해 세 번째를 셀 수 있어야 해요.
            # FK가 잡는 반 행 잠금과 충돌하지 않도록 묶음별 트랜잭션 자문 잠금을 써요.
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {
                "key": f"complaint:{req['org_id']}:{req['classroom_id']}:{fields['topic_key']}"})
        teacher = homeroom_teacher(connection, req)
        save_fields(connection, req, fields, teacher)
        notice = direct_notice_kind(req["type"], req["body"], fields)
        set_status(connection, req, "classified", action="classified", actor_type="agent", agent_name="supervisor",
                   **audit.classification(fields), **flow_audit.classification(fields, {"risk_level": fields.get("proposed_risk_level")}))
        set_status(connection, req, "assigned", action="assigned", actor_type="agent", agent_name="supervisor",
                   notice_kind=notice, handed_off=bool(notice and req["type"] == "consultation" and teacher))
        if notice:
            connection.execute(pii_text("""
                INSERT INTO request_messages (org_id,request_id,sender_type,body)
                VALUES (:org,:request,'agent',:body)
            """, writes={"body": 'request_messages.body'}), {"org": req["org_id"], "request": request_id, "body": OUT_OF_SCOPE_MESSAGES[notice]})
            if req["type"] == "inquiry":
                set_status(connection, req, "sent_or_booked", action="out_of_scope_answered", kind=notice, **flow_audit.legacy(False),
                           actor_type="agent", agent_name="supervisor")
                return
        high_risk = req["risk_level"] in ("urgent", "uncertain")
        # 판단 필요 이유(감독 AI 한 줄)는 마이그레이션 없이 카드 초안에 남겨 화면이 보여 준다.
        reason = {"risk_reason": fields["risk_reason"]} if fields.get("risk_reason") else {}
        director = connection.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
        """), {"org": req["org_id"]})
        if req["type"] == "consultation":
            card = new_card(connection, req, "consult_slots", teacher, reason)
            propose_slots(connection, req, card, teacher)
            set_status(connection, req, "needs_info", action="info_requested", card=card, **flow_audit.legacy(high_risk or bool(notice and teacher)),
                       actor_type="agent", agent_name="code")
            if high_risk and director:
                # 상담 시간 고르기·확정은 담임 흐름 그대로 두고, 원장에게 보고 카드와 알림만 더해요.
                report = new_card(connection, req, "director_report", director, {"summary": req["body"][:60], **reason})
                record(connection, req, "escalated", card=report, actor_type="agent", agent_name="supervisor", reason="risk")
            return card["id"]
        draft = {"summary": req["body"][:60], "no_evidence": True, **reason}
        answer, check = None, None
        if req["risk_level"] != "urgent":  # 판단 필요도 초안을 쓴다. 긴급만 사람이 직접 쓴다
            if prepared_answer and prepared_answer.get("handoff"):
                answer = drafted if drafted and req["body"] == initial["body"] else None
                if answer:
                    draft.update(_answer_fields(answer))
                # 인계 카드의 글은 협업 그래프가 이미 정했어요(검사만 못 넘은 초안·검사를 거친 솔직한 답은 남고, 충돌은 비어요).
                draft["text"] = answer.get("text", "") if answer else ""
                check = answer.get("check_result") if answer else None
            elif (req["type"] == "inquiry" and graph_enabled()) or (
                    req["type"] == "complaint" and prepared_answer is not None):
                # 잠금 밖에서 만든 초안은 같은 본문일 때만 쓴다. 없으면 모델을 잠금 안에서 다시 부르지 않고 초안 없는 카드로 둔다.
                answer = drafted if drafted and req["body"] == initial["body"] else None
                # 카드에 실을 글은 공통 규칙(card_text)이 정해요. 충돌은 비고, 근거 없음은 검사를 거친 솔직한 답만 실려요.
                draft["text"] = card_text(answer) if answer else ""
                if answer:
                    draft.update(_answer_fields(answer))
                    check = answer.get("check_result")
            else:
                draft["text"] = "(모의 초안) 말씀해 주셔서 감사합니다. 확인해서 다시 안내드릴게요."
                check = {"passed": True, "issues": [], "attempt": 1}
        if req["risk_level"] != "urgent" and check is None and not draft.get("text"):
            # 초안도 검사 결과도 없이 넘어가는 카드예요. 빈 칸만 가지 않게 코드가 아는 사실을 적어요(긴급은 화면이 위험 종류를 보여 줘요).
            check = {"passed": False, "issues": [{"field": "출처", "problem": WRITE_FAILED}], "attempt": 0}
        card = new_card(connection, req, "reply_draft", teacher, draft, check=check,
                        evidence=answer["evidence"] if answer else None)
        if req["type"] == "complaint":
            # AI 초안이면 AI가 인용한 조문만 근거로 두고 아동 안전 선만 지켜요. 모델 없음·실패 때는 낱말 조건 대역(T52)
            attach_law_evidence(connection, card, req, prefetched, answer)
        record(connection, req, "drafted", card=card, actor_type="agent", agent_name="document")
        repeated = (repeat_count(connection, req) or 0) >= REPEAT_REPORT_AT
        if (high_risk or repeated) and director:
            escalate_request(connection, req, director, reason="risk" if high_risk else "repeat", draft=reason)
        else:
            set_status(connection, req, "awaiting_review", action="checked", card=card,
                       actor_type="agent", agent_name="checker", **flow_audit.legacy(high_risk))
        return card["id"]
