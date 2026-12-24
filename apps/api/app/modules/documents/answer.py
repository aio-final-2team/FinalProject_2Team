"""학부모 문의의 자료 범위를 묶고 근거를 카드에 저장한다."""

from app.modules.memories.records import draft_run, observed_model
import os
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import text
from app.core.db import transaction
from app.core import config, users
from app.core.constants import REJECTION_REASON_LABELS
from app.core.errors import ApiError
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Scope
from app.core.schedule import KST

from agents.ask import Door
from agents.graphs import answer as writing
from app.modules.requests import audit
from app.modules.documents.search import search_documents


def asked_on(req):
    """질문을 받은 날(한국 시각). 답변 AI는 이 날을 기준으로 오늘·내일을 읽는다."""
    created = req.get("created_at")
    return created.astimezone(KST).date() if isinstance(created, datetime) else None


def daily_note_chunks(req):
    """고정 검색 경로: 아이 하루를 묻는 문의면 최근 3일(오늘 포함) 보낸 알림장을 근거 후보로 더해요."""
    if req["type"] != "inquiry" or not req.get("child_id") or not writing.child_day_question(req["body"]):
        return []
    today = datetime.now(KST).date()
    return sent_note_chunks(req, today-timedelta(days=2), today)


def sent_note_chunks(req, since, until):
    """요청한 보호자가 그 아이 보호자일 때 since~until에 보낸(sent) 알림장이에요. 최근 3개까지예요."""
    from app.modules.daily_notes.ports import daily_notes, legacy_notes

    days = [until - timedelta(days=i) for i in range((until - since).days + 1)]
    return _personal(req, daily_notes, days, legacy=legacy_notes, until=min(until, datetime.now(KST).date()))[:3]


def _personal(req, read, days, *, legacy, until=None):
    """옛 요청 도구도 알림장 창구에서 보호자와 아이를 다시 확인한다."""
    if req["type"] != "inquiry" or not req.get("child_id"):
        return []
    try:
        with transaction() as conn:
            design = store.started_design(conn, "request", req["id"]) if req.get("id") else config.settings.agent_design
            if design == "legacy":
                return legacy(conn, req, days)
            parent, child = req["requester_id"], req["child_id"]
            room = req.get("classroom_id") or next(
                (c.classroom_id for c in users.children_of(parent, conn) if c.id == child), None)
            if not room:
                return []
            scope = Scope(req["org_id"], room, parent, until or asked_on(req) or datetime.now(KST).date(),
                          child_id=child, guardian_id=parent)
            return [chunk for day in days for chunk in read(conn, scope.org_id, scope, day)]
    except (ApiError, PermissionError):
        return []


RELATIVE_DAYS = (("그저께", 2), ("그제", 2), ("어저께", 1), ("어제", 1), ("오늘", 0))


def asked_days(body, today):
    """질문에 나온 오늘·어제·그제를 날짜로 바꿔요. 날짜 말이 없으면 질문 받은 날 하나예요."""
    return sorted({today - timedelta(days=n) for word, n in RELATIVE_DAYS if word in body} or {today})


def daily_record_chunks(req):
    """고정 검색 경로: 아이에 관한 문의면 질문이 가리키는 날(오늘·어제·그제, 없으면 질문 받은 날)의 담임 관찰 기록을 근거 후보로 더해요."""
    if req["type"] != "inquiry" or not req.get("child_id") or not writing.child_about_question(req["body"]):
        return []
    today = asked_on(req) or datetime.now(KST).date()
    return record_chunks(req, asked_days(req["body"], today))


def record_chunks(req, days):
    """요청한 보호자가 그 아이 보호자일 때 고른 날들의 담임 관찰 기록이에요. 날마다 최근 3개까지예요.
    관찰 기록은 보호자에게 바로 안 보이는 메모라, 담임이 검토하고 보내는 초안에만 쓰여요."""
    from app.modules.daily_notes.ports import child_records, legacy_records

    return _personal(req, child_records, sorted(set(days), reverse=True), legacy=legacy_records)


def other_child_names(connection, req):
    """기록·요청에 함께 적힌 다른 아이 이름은 이 학부모 초안·외부 모델로 넘기지 않아요(기억 저장과 같은 가림)."""
    roster = connection.execute(text("SELECT display_name,id=:child AS own FROM children WHERE org_id=:org"),
                                {"org": req["org_id"], "child": req["child_id"]}).all()
    own = {name for name, is_own in roster if is_own}
    return [name for name, is_own in roster if not is_own and name not in own]


CARE_TITLES = {"medication": "투약 요청", "pickup": "귀가 요청"}


def care_request_chunks(req, day):
    """요청한 보호자가 그 아이 보호자일 때 그날(한국 날짜로 접수한 날) 낸 투약·귀가 요청과 처리 상태예요. 최근 5개까지예요."""
    from app.modules.daily_notes.ports import care, legacy_care

    return _personal(req, care, [day], legacy=legacy_care)


def request_who(req):
    """답변 AI들에게 보낼 질문자·요청 당시 아이 반·나이와 오늘이에요."""
    name = req.get("child_name")
    classroom = age_group = None
    child_id = req.get("child_id")
    if child_id and req.get("org_id"):
        with transaction() as connection:
            if name is None:
                name = connection.scalar(text("SELECT display_name FROM children WHERE org_id=:org AND id=:child"),
                                         {"org": req["org_id"], "child": req["child_id"]})
            if req.get("classroom_id"):
                room = connection.execute(text("""
                    SELECT name,age_group FROM classrooms WHERE org_id=:org AND id=:classroom
                """), {"org": req["org_id"], "classroom": req["classroom_id"]}).mappings().one_or_none()
                if room:
                    classroom, age_group = room["name"], room["age_group"]
    result = {"role": "학부모(이 요청을 낸 보호자)", "today": datetime.now(KST).date()}
    result["child"] = name
    if child_id:
        result.update(classroom=classroom, age_group=age_group)
    return result


def protected_names(who):
    """모델에 그대로 보낼 대상 이름과 반 이름이다."""
    return tuple(dict.fromkeys(name for name in (who.get("child"), who.get("classroom")) if name))


def references(req, *, prompt_limits=False):
    """기억·승인 답은 작성 참고로만 넘기고 인용 후보와 분리한다."""
    from app.modules.memories import memories, saved_answers
    from app.modules.requests.commands import homeroom_teacher

    org, parent = req["org_id"], req["requester_id"]
    try:
        with transaction() as conn:
            teacher = req["teacher_id"] if "teacher_id" in req else homeroom_teacher(conn, req)
            codes = REJECTION_REASON_LABELS.keys() - {"slot_unavailable", "room_unavailable"}
            tones = memories.load_tones(conn, org, teacher, prompt_limits=prompt_limits) if teacher else []
            rules = memories.active_rules(conn, org, teacher, codes, prompt_limits=prompt_limits) if teacher else []
            tones.extend({"kind": "rule", "content": rule["rule_text"]} for rule in rules)
    except Exception:
        tones = []
    try:
        with transaction() as conn:
            preferences = memories.load_preferences(conn, org, parent)
    except Exception:
        preferences = []
    return dict(memories=tones, preferences=preferences,
                prior_answer=saved_answers.find_saved_answer(req))


@draft_run("reply", "request")
def answer_for_request(req, writer=None, checker=None, forecast=None, gather_model=None):
    """forecast는 고정 검색 경로(ANSWER_GATHER=fixed)에서 run_request가 트랜잭션 밖에서 가져와 저장해 둔 예보 근거(없으면 None).
    ANSWER_GATHER=agent면 자료 찾는 AI가 RequestToolbox로 근거를 모으고(예보도 AI가 forecast 도구로 불러요), 못 모으면
    아래 search로 고정 검색해요. 그때만 질문 낱말(event_day)로 예보를 대역으로 가져와요."""
    from app.modules.documents.public_sources import question_forecast
    from app.modules.documents.tools import RequestToolbox
    from app.modules.requests import supervisor
    who = request_who(req)
    about = supervisor.about(req, who)
    user = SimpleNamespace(id=req["requester_id"], org_id=req["org_id"], role="parent")
    late = {"forecast": forecast, "tried": forecast is not None or not writing.gather_on() or req["type"] != "inquiry"}

    def search(doc_type, query):
        if req["type"] == "complaint" and doc_type not in ("notice", "policy"):
            return []  # 민원 고정 검색은 협업 그래프처럼 가정통신문·운영 규정만
        chunks = search_documents(user, str(req["org_id"]), doc_type, query,
                                  classroom_id=req["classroom_id"], top_k=8)["chunks"]
        if doc_type == "schedule" and not late["tried"]:
            late["tried"] = True  # 자료 찾는 AI가 못 모아 고정 검색으로 왔어요. 외부 API는 트랜잭션 밖에서 한 번만
            late["forecast"] = question_forecast(req["org_id"], req["body"], asked_on(req) or datetime.now(KST).date())
        if late["forecast"] and doc_type == "schedule":
            chunks = [{k: v for k, v in late["forecast"].items() if k != "quote"}, *chunks]
        if doc_type == "notice":
            chunks = [*daily_note_chunks(req), *daily_record_chunks(req), *chunks]
        return chunks

    try:
        with audit.request_run(req, "gather"):
            return writing.draft_answer(req["body"], search, writer=observed_model(writer or Door("답 쓰기", about), role="writer"),
                                        checker=observed_model(checker or Door("답 검사", about), role="checker"), **references(req),
                                        today=asked_on(req), gather_tools=RequestToolbox(req), who=who,
                                        gather_model=gather_model or Door("자료 찾기", about),
                                        reply_card=True)
    except Exception:  # 모델·자료 오류가 카드 생성을 막지 않도록 한다
        return writing.fallback(["search", "write"])


def save_evidence(connection, card, answer):
    """legacy 최초 생성은 편집판이 오르지 않도록 카드 주인의 분리·저장 함수를 쓴다."""
    draft, chunks = cards._split(card["draft"], answer["evidence"])
    if draft != card["draft"]:
        card["draft"] = draft
        save_legacy_metadata(connection, card)
    if chunks:
        cards._evidence(connection, card["org_id"], card["id"], chunks)


def save_legacy_metadata(connection, card):
    # shortcut: 09에 편집판을 유지하는 명령이 생기면 최초 개인 근거·빈 회신 사유의 저장을 옮긴다.
    connection.execute(text("""
        UPDATE cards SET draft=CAST(:draft AS jsonb),check_result=CAST(:check AS jsonb)
        WHERE org_id=:org AND id=:id
    """), dict(org=card["org_id"], id=card["id"], draft=json.dumps(card["draft"]),
               check=json.dumps(card["check_result"]) if card.get("check_result") is not None else None))


def graph_enabled():
    return os.getenv("ANSWER_WRITER", "stub") == "graph"
