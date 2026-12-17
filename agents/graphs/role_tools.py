"""한 항목에 고정된 대상, 조회 근거와 검토 결과."""
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from agents.compare import holds
from agents.graphs.role_policy import check_tool
from agents.graphs.work_types import ROUTES
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.core.constants import MEDICATION_FIELDS
from app.modules.documents.tools import CHILD_TOOLS, DAYS_BEFORE, DOC_TYPES, MAX_QUERY, _doc_args
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Report, RoleResult


@dataclass(frozen=True, kw_only=True)
class CareReview(RoleResult):
    # 양식 수정은 메시지 ID가 바뀌지 않는다. 저장 직전 접수 잠금 안에서 다시 대조한다.
    updated_at: datetime


class CareClassifier:
    """기존 분류 한 번에서 돌봄 관련 원문 위치와 필요한 조회를 제안받는다."""

    def __init__(self, model, kind, today):
        self.model, self.kind, self.today = model, kind, today
        self.gaps, self.sources = {}, []

    def json(self, system, user):
        if self.kind == "medication":
            instruction = f"""
마지막 보호자 글에서 보호자가 명시적으로 빠졌다고 밝힌 투약 칸만 care_gaps 객체에 넣는다.
키는 {', '.join(MEDICATION_FIELDS)}, 값은 누락을 밝힌 구절 그대로다. 단순히 언급이 없으면 넣지 않는다."""
        else:
            instruction = f"""
오늘은 {self.today}이다. 이 보호자가 자기 아이의 기존 투약·귀가 신청 내용이나 처리 상태를
묻는 문의에만 최상위 care_sources 배열에 필요한 조회를 넣는다. 다른 가정이나 일반 규정 문의는 빈 배열이다.
각 조회는 {{"tool":"care","quote":"날짜를 포함한 해당 질문의 원문 구절","args":{{"date":"YYYY-MM-DD"}}}}다.
접수일을 말하지 않으면 오늘이다. 날짜별 도구는 {CHILD_TOOLS}이다. 같은 질문에서 기록이나 문서도
묻는다면 해당 구절과 함께 추가한다. documents 인자는 doc_type({', '.join(DOC_TYPES)})과 query다."""
        proposal = self.model.json(system + instruction, user)
        if isinstance(proposal, dict) and isinstance(proposal.get("care_gaps"), dict):
            self.gaps = proposal["care_gaps"]
        if self.kind == "inquiry" and isinstance(proposal, dict) and isinstance(proposal.get("care_sources"), list):
            self.sources = proposal["care_sources"]
        return proposal


def _care_review(ports, conn, event, item, gaps):
    result = ports.notes.review_care(conn, event.org_id, event, item)
    if not result.needs_info or result.item != item:
        return result  # 취소·교체·만료로 폐기한 판도 그대로 돌려준다.
    req = ports.requests.get_request(conn, event.org_id, event.source_id)
    ref = str(req["id"])
    message, holds = result.needs_info[0], result.holds
    if item.work_type == "pickup":
        message = "돌봄 화면에서 귀가 시각과 인계자 관계를 확인해 주세요."
    elif missing := req["missing_fields"]:
        labels = dict(zip(MEDICATION_FIELDS, ("약 이름", "투약 용량", "투약 시간"), strict=True))
        fields = "·".join(labels[key] for key in missing)
        message = f"투약 요청에서 {fields} 칸이 비어 있어요. 돌봄 화면에서 확인해 주세요."
        if gaps and req["status"] == "received":
            latest = ports.requests.messages(conn, event.org_id, event.source_id)[-1]
            if latest["id"] == event.input_version and any(
                isinstance(quote := gaps.get(key), str) and quote.strip() and quote in latest["body"]
                for key in missing
            ):
                holds += (Hold(HoldCode.HUMAN_ONLY, message, (ref,)),)
    draft = CardDraft("needs_info", item.work_type, dict(text=message, evidence_ids=[ref]), event.scope.child_id)
    return CareReview(item, cards=(draft,), holds=holds, reports=result.reports,
                      needs_info=(message,), updated_at=req["updated_at"])


def stopped(result, stop):
    if not stop:
        return result
    hold = Hold(HoldCode(stop.code), stop.reason, stop.evidence)
    return replace(result, holds=result.holds + ((hold,) if stop.hold and hold not in result.holds else ()),
                   reports=result.reports + ((Report(stop.reason),) if stop.escalate and
                                              not any(r.needed == "human" for r in result.reports) else ()),
                   needs_info=result.needs_info + ((stop.needs_info,) if stop.needs_info else ()))


def _asked_date(quote, day, today, received):
    from app.modules.documents.answer import asked_days
    from app.modules.documents.conflicts import _first_date

    since = today - timedelta(days=DAYS_BEFORE)
    explicit = _first_date(quote, since, None)
    if explicit:
        return day if day == explicit and since <= day <= received else None
    # 분류 시각에 환산한 상대 날짜를 실제 질문을 받은 한국 날짜로 되돌린다.
    if day in asked_days(quote, today):
        target = received + (day - today)
        if since <= target <= today:
            return target


def _care_refs(ports, conn, event, day):
    """회신 작성기는 참조로 다시 조회해 보호자 관계, 취소 여부와 화면 상태를 확인한다."""
    org, s = event.org_id, event.scope
    if (event.source_kind != "request" or event.request_type not in ("inquiry", "consultation")
            or event.incident_id != event.source_id or not s.guardian_id or s.guardian_id != s.actor_id
            or ports.store.started_design(conn, "request", event.source_id) != "a"):
        raise PermissionError("보호자 문의만 돌봄 접수를 조회할 수 있어요")
    req = ports.requests.get_request(conn, org, event.source_id)
    if (req["type"], req["requester_id"], req["child_id"], req["classroom_id"]) != (
            event.request_type, s.guardian_id, s.child_id, s.classroom_id):
        raise PermissionError("문의와 돌봄 조회 대상이 달라요")
    messages = ports.requests.messages(conn, org, event.source_id)
    if not messages or messages[-1]["id"] != event.input_version or messages[-1]["sender_role"] != "parent":
        return []
    return [dict(source="care_request", request_id=r["request_id"], request_date=str(day))
            for r in ports.requests.care(conn, org, s, day)
            if r.get("source") == "care_request" and r.get("request_date") == str(day) and not suspicious_chunk(str(r))]


class Toolbox:
    def __init__(self, ports, incident, item, inputs):
        self.ports, self.incident, self.item, self.inputs = ports, incident, item, inputs
        self.sources, self.candidates, self.seen = [], [], set()
        self.result = RoleResult(item)

    def care_reads(self, body):
        """이 항목의 구절에 연결된 읽기만 허용한다. 제출과 보호자 범위는 서버가 고정한다."""
        from agents.graphs.gather import MAX_CALLS

        s = self.incident.scope
        calls = []
        if not s.guardian_id or not s.child_id or s.actor_id != s.guardian_id:
            return calls
        received = self.inputs.get("asked_on") or s.today
        for call in self.inputs.get("care_sources", ())[:MAX_CALLS]:
            if not isinstance(call, dict) or call.keys() != {"tool", "args", "quote"}:
                continue
            name, args, quote = call["tool"], call["args"], call["quote"]
            if not isinstance(quote, str) or not quote.strip() or quote not in body or not isinstance(name, str):
                continue
            try:
                check_tool("reply", "inquiry", name, args)
                if name == "documents":
                    _doc_args(args, DOC_TYPES)
                elif name in CHILD_TOOLS and args.get("date"):
                    day = _asked_date(quote, date.fromisoformat(args["date"]), s.today, received)
                    if not day:
                        continue
                    args = {"date": str(day)}
                else:
                    continue
            except (ValueError, PermissionError):
                continue
            if (name, args) not in calls:
                calls.append((name, args))
        return calls if any(name == "care" for name, _ in calls) else []

    def call(self, name, args):
        job = self.item.work_type
        check_tool(ROUTES[job], job, name, args, has_candidates=bool(self.candidates))
        key = name, json.dumps(args, sort_keys=True)
        if key in self.seen:
            raise ValueError("이미 호출한 도구")
        self.seen.add(key)
        try:
            value = self._invoke(name, args)
        except (TimeoutError, ConnectionError):
            value = self._invoke(name, args)
        if isinstance(value, RoleResult):
            if value.item != self.item:
                raise PermissionError("다른 배정의 결과")
            self.result = value
            for card in value.cards:
                if card.kind == "reply_draft":
                    self.result = stopped(self.result, holds.answer_gap(card.payload))
            return self.result
        if isinstance(value, list):
            value = [row for row in value if not suspicious_chunk(str(row))]
        value = None if suspicious_chunk(str(value)) else mask_nested(value)
        if name not in ("memories", "open_cards") and value:
            self.sources.extend(value if isinstance(value, list) else [value])
        return value

    def _invoke(self, name, args):
        p, event, item, data = self.ports, self.incident, self.item, self.inputs
        s, org, job = event.scope, event.org_id, item.work_type
        if name in ("report_to_supervisor", "hold"):
            reason = mask_sensitive(args.get("reason", "").strip())
            if not reason:
                raise ValueError("사유 필요")
            if name == "hold":
                return RoleResult(item, holds=(Hold(HoldCode.HUMAN_ONLY, reason),))
            return RoleResult(item, reports=(Report(reason, args.get("needed", "human")),))
        if name == "write_card":
            kind, payload = args["kind"], args["payload"]
            if job in ("inquiry", "complaint") and kind == "reply_draft":
                raise PermissionError("회신 초안은 draft_answer 도구로")
            if job not in ("consultation", "inquiry", "complaint"):
                raise PermissionError("전용 검토 도구가 필요한 업무")
            if kind == "consult_slots":
                payload = {"slots": self.candidates}
            ids = {r.get("chunk_id", r.get("id")) for r in self.sources}
            if not ids.issuperset(payload.get("evidence_ids", [])):
                raise ValueError("조회하지 않은 근거")
            draft = CardDraft(kind, job, payload, s.child_id)
            return RoleResult(item, cards=(draft,))
        if name == "draft_answer":
            return p.reply.draft_answer(event, item, self.sources)
        if name == "draft_daily_notes":
            if s.guardian_id:
                raise PermissionError("교직원 전용")
            if "close_inputs" in data and (stop := holds.empty_close(*data["close_inputs"])):
                return stopped(self.result, stop)
            return p.notes.draft_daily_notes(event, item, args.get("supplies", ""))
        if name == "summarize_consultation":
            return p.schedule.summarize_consultation(event, item)
        if name == "consult_history" and job == "consult_prep":
            return p.schedule.consult_prep(event, item)
        if name == "event_check":
            if not data.get("event_key") or not all(k in data for k in ("facts", "conflicts")):
                raise ValueError("행사 점검 자료 필요")
            stop = holds.date_conflict(data)
            result = stopped(self.result, stop)
            if stop and not data.get("correction_pending"):
                return replace(result, reports=(Report(stop.reason, "correction"),))
            return result if stop else RoleResult(item, cards=(CardDraft("director_report", job, {
                "event_key": data["event_key"], "evidence_ids": [f["id"] for f in data["facts"]]}),))
        day = date.fromisoformat(args["date"]) if args.get("date") else s.today
        offset = (day - s.today).days
        if name == "forecast":
            from app.modules.documents.public_sources import FORECAST_DAYS
            if not 0 <= offset <= FORECAST_DAYS:
                raise ValueError("예보 범위 밖")
            return p.reply.forecast(s, day)
        if name == "law_article":
            from app.modules.documents.public_sources import law_topics
            if args.get("key") not in law_topics():
                raise ValueError("법령 키 확인 필요")
            return p.reply.law_article(s, args["key"])
        with p.transaction() as conn:
            scope = conn, org, s
            if name == "photo_results":
                rows = p.photos.photo_results(*scope, data.get("photo_ids", (event.source_id,)))
                return stopped(p.photos.review_photos(conn, org, event, item), holds.photo_consent(rows))
            if name == "care" and job in ("medication", "pickup"):
                return _care_review(p, conn, event, item, data.get("care_gaps"))
            if name == "consult_slots":
                if not 0 <= offset <= 14:
                    raise ValueError("상담 범위 밖")
                self.candidates = p.schedule.consult_slots(*scope, day, event.source_id)[:3]
                if question := slot_question(self.candidates):
                    return RoleResult(item, needs_info=(question,))
                return self.candidates
            if name == "documents":
                return p.reply.documents(*scope, job, *_doc_args(args, DOC_TYPES))
            if name == "calendar":
                query = args.get("query", "").strip()
                if not 0 < len(query) <= MAX_QUERY:
                    raise ValueError("검색어 범위 밖")
                return p.reply.calendar(*scope, job, query)
            if name == "memories":
                return dict(tones=p.load_tones(conn, org, s.teacher_id) if s.teacher_id else [],
                            preferences=p.load_preferences(conn, org, s.guardian_id) if s.guardian_id else [])
            if name == "open_cards":
                return p.cards.open_cards(*scope, job)
            if name == "schedule_read":
                if job == "correction" and data.get("conflicts"):
                    return {k: data[k] for k in ("facts", "conflicts")}
                return p.schedule.schedule_read(conn, org, event, data["event_key"])
            if name in ("child_records", "daily_notes", "care"):
                if not s.child_id or not -DAYS_BEFORE <= offset <= 0:
                    raise ValueError("아이 또는 날짜 범위 밖")
                if name == "care" and job == "inquiry":
                    return _care_refs(p, conn, event, day)
                owner = p.requests if name == "care" else p.notes
                return getattr(owner, name)(*scope, day)
            if name == "photo_status":
                return p.photos.photo_status(*scope, s.today)
            if name == "group_inquiries":
                return p.requests.group_inquiries(*scope)
            if name == "consult_history":
                return p.schedule.consult_history(*scope)
            raise PermissionError("지원하지 않는 도구")


def slot_question(candidates):
    return "다른 가능한 날짜를 알려 주세요." if holds.slots_empty(candidates) else None
