"""한 항목에 고정된 대상, 조회 근거와 검토 결과."""
import json
from dataclasses import replace
from datetime import date

from agents.compare import holds
from agents.graphs.role_policy import check_tool
from agents.graphs.work_types import ROUTES
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.modules.orchestration import flow_audit
from app.modules.documents.tools import DAYS_BEFORE, DOC_TYPES, MAX_QUERY, _doc_args
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Report, RoleResult


def stopped(result, stop):
    if not stop:
        return result
    hold = Hold(HoldCode(stop.code), stop.reason, stop.evidence)
    return replace(result, audit=flow_audit.stopped(result, stop),
                   holds=result.holds + ((hold,) if stop.hold and hold not in result.holds else ()),
                   reports=result.reports + ((Report(stop.reason),) if stop.escalate and
                                              not any(r.needed == "human" for r in result.reports) else ()),
                   needs_info=result.needs_info + ((stop.needs_info,) if stop.needs_info else ()))


class Toolbox:
    def __init__(self, ports, incident, item, inputs):
        self.ports, self.incident, self.item, self.inputs = ports, incident, item, inputs
        self.sources, self.candidates, self.seen = [], [], set()
        self.result = RoleResult(item)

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
                return p.notes.review_care(conn, org, event, item)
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
