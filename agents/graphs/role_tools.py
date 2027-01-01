"""한 항목에 고정된 대상, 조회 근거와 검토 결과."""
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from agents.compare import holds
from agents.graphs.missed_reads import FORECAST, LAW, MissedRead, missed, missed_reads
from agents.graphs.role_policy import check_tool
from agents.graphs.work_types import ROUTES
from agents.guardrails.injection import suspicious_value
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.modules.orchestration import flow_audit
from app.core.constants import CONSULTATION_WINDOW_DAYS, MEDICATION_FIELDS
from app.core.request_rules import RECLASSIFY_TYPES
from app.modules.documents.tools import (CHILD_TOOLS, INQUIRY_TOOLS, DOC_TYPES, MAX_DAYS, RECORD_DAYS, SPAN_TOOLS, _doc_args,
                                         open_days, spans)
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Report, RoleResult


@dataclass(frozen=True, kw_only=True)
class CareReview(RoleResult):
    # 양식 수정은 메시지 ID가 바뀌지 않는다. 저장 직전 접수 잠금 안에서 다시 대조한다.
    updated_at: datetime


# prompt: supervisor-items · version: v0.11 · 2026-12-29 · 글 목록별 상담을 잇고, 원 일정·식단은 기간으로 읽음
class SourceClassifier:
    """기존 분류 한 번에서 투약 누락 구절과 회신 항목별 근거 조회를 제안받는다."""

    def __init__(self, model, kind, today):
        self.model, self.kind, self.today = model, kind, today
        self.received = today
        self.gaps, self.sources = {}, []
        self.items = []
        self.handoff = None

    def json(self, system, user):
        if self.kind == "medication":
            instruction = f"""
보호자 글(open_text가 있으면 open_text)에서 보호자가 명시적으로 빠졌다고 밝힌 투약 칸만 care_gaps 객체에 넣는다.
키는 {', '.join(MEDICATION_FIELDS)}, 값은 누락을 밝힌 구절 그대로다. 단순히 언급이 없으면 넣지 않는다."""
        else:
            from agents.graphs.answer import day_label
            from app.modules.documents.public_sources import FORECAST_DAYS
            from app.modules.documents.tools import allowed_doc_types, documents_spec, law_spec, span_specs

            instruction = f"""
처리일은 {day_label(self.today)}, 글이 온 날은 {day_label(self.received)}이다. 상대 날짜는 글이 온 날 기준으로 읽는다. items의 문의·민원만 항목별로 필요한 조회를 최상위 care_sources 배열에 넣는다.
형식은 {{"tool":"도구 이름","quote":"현재 항목의 질문 구절 그대로","args":{{...}}}}다.
child_info가 null이 아닌 항목도 빠뜨리지 않는다. 서버는 어느 날의 기록을 물었는지 모르므로 도구와 날짜를 여기서 정해 준다.
원 자료와 법적 근거는 구별하고 둘 다 물으면 함께 찾는다. 문서 검색어는 앞 대화에서 이어진 대상과 해당 항목이 묻는 용건으로 만든다. 인사와 배경 설명은 제외한다. 허용 도구는 다음과 같다.
{documents_spec(allowed_doc_types(self.kind))}
{span_specs(self.received)}
{law_spec()}"""
            if self.kind != "complaint":
                instruction += f"""
보호자 글(open_text가 있으면 open_text)에 선택 유형과 다른 업무가 명시되면 최상위 handoff에
{{"needed":"consultation 또는 inquiry","quote":"그 업무를 요청한 항목 전체 원문"}}을 쓴다. 없으면 null이다.
consultation은 직접 만나거나 통화할 시간을 잡아 달라는 요청이다. 신청 방법 문의나 과거 상담 언급은 제외한다.
inquiry는 상담 주제나 가능 시각과 별개로 지금 답을 요구한 질문이다. 인계할 문의도 care_sources에 포함한다.
배경까지 한 업무뿐이면 그 글 전체를 인용한다. 독립된 질문은 items에서 나누고 인계 구절에 섞지 않는다.
한 글에 적힌 같은 상담의 신청·희망 시간·대체 시간 질문은 한 항목에 둔다. 독립 상담은 따로 둔다.
상담 항목에는 continues를 불리언으로 적는다. 앞 글에서 부탁한 같은 상담의 때를 더하거나 고치는 말·인사는 true, 다른 사람이나 일로 따로 부탁하면 false다.
open_asks의 부탁을 고쳐 새로 나누면 changed를 먼저 따르고 대체 항목은 continues=false다.
상담 항목의 slot_quote에는 인계할 때도 희망 날짜·시간과 안 된다는 날·때의 구절을 연도까지 원문 그대로 전부 넣는다(배경 이야기의 날짜·시각은 넣지 않는다).
날짜를 변경하면 새로 원하는 날짜만 인용한다.
귀가 시각 등 다른 업무의 시각은 제외하고, 상담 희망 시간 없이 배경만 있으면 null로 둔다.
문의에서 기상청 단기예보가 필요하면 forecast를 쓴다. args는 {{"date":"YYYY-MM-DD"}}로 오늘부터 {FORECAST_DAYS}일 뒤까지다.
자기 아이의 구체적인 경험을 물으면 자료 이름을 말하지 않아도 관찰·발송본 중 필요한 자료를 찾는다.
둘 다 가능하면 둘 다 조회한다. 다른 가정·보호자의 다른 자녀(동생·형제)나 일반 규정에는 개인 자료를 넣지 않는다.
아이의 하루나 놀이·활동이 궁금하면 사진이라는 말이 없어도 photo_activities를 함께 선택한다.
개별 상태나 식사·수면만 묻거나 일반적인 반 일정·규정을 묻는다면 반 활동으로 답하지 않는다.
날짜별 도구는 {INQUIRY_TOOLS}이다. args는 하루면 {{"date":"YYYY-MM-DD"}}, 이어진 여러 날이면 {{"date":"첫날","until":"끝날"}}이다. 글이 온 날까지 지난 {RECORD_DAYS}일을 열 수 있다.
앞 대화를 이어서 묻는다면 지금 글에 날짜 말이 없어도 앞에서 가리킨 날짜를 이어 쓴다. quote에는 현재 항목의 구절만 적는다.
기간을 물으면 첫날부터 끝날까지 모두 넣고, 제외하라는 날이 있으면 그날을 뺀 앞뒤를 따로 적는다. 날짜 단서가 전혀 없으면 글이 온 날로 한다.
기간을 묻는 말의 마지막 날을 하루짜리 질문으로 바꾸지 않는다.
행사 날짜를 알아야 찾는 예보는 그 행사의 일정을 찾는 calendar만 적는다. 날짜를 확인한 뒤 예보를 이어서 찾는다.
날짜를 모르면 짐작하지 않는다. 열 수 있는 기간 밖이어도 물은 날을 그대로 적고 다른 날로 바꾸지 않는다. care는 기존 신청의 접수일을 쓴다.
items의 각 객체와 최상위에 child_info를 적는다."""
        proposal = self.model.json(system + instruction, user)
        if isinstance(proposal, dict):
            self.handoff = proposal.get("handoff")
        if isinstance(proposal, dict) and isinstance(proposal.get("items"), list):
            self.items = proposal["items"]
        if isinstance(proposal, dict) and isinstance(proposal.get("care_gaps"), dict):
            self.gaps = proposal["care_gaps"]
        if self.kind != "medication" and isinstance(proposal, dict) and isinstance(proposal.get("care_sources"), list):
            self.sources = proposal["care_sources"]
        return proposal


def _care_review(ports, conn, event, item, gaps, prepared):
    result = ports.notes.review_care(conn, event.org_id, event, item, prepared)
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
    return replace(result, audit=flow_audit.stopped(result, stop),
                   holds=result.holds + ((hold,) if stop.hold and hold not in result.holds else ()),
                   reports=result.reports + ((Report(stop.reason),) if stop.escalate and
                                              not any(r.needed == "human" for r in result.reports) else ()),
                   needs_info=result.needs_info + ((stop.needs_info,) if stop.needs_info else ()))


def _window(name, today, received):
    """이 도구로 열 수 있는 첫날과 끝날."""
    from app.modules.documents.public_sources import FORECAST_DAYS

    if name == "forecast":
        return today, received + timedelta(days=FORECAST_DAYS)
    return today - timedelta(days=RECORD_DAYS), received


def _unread_days(days, today):
    first, last = (f"{f'{day.year}년 ' if day.year != today.year else ''}{day.month}월 {day.day}일" for day in (min(days), max(days)))
    return f"{first if first == last else f'{first}~{last}'} 아이 기록"


def _personal_refs(ports, conn, event, name, day):
    """회신 작성기는 날짜와 참조로 다시 조회해 현재 유효한 자료만 인용한다."""
    from agents.graphs.answer import PERSONAL
    from app.modules.requests.ports import latest_parent_version

    org, s = event.org_id, event.scope
    if (event.source_kind != "request" or event.request_type not in ("inquiry", "consultation")
            or event.incident_id != event.source_id or not s.guardian_id or s.guardian_id != s.actor_id
            or ports.store.started_design(conn, "request", event.source_id) != "a"):
        raise PermissionError("보호자 문의만 개인 근거를 조회할 수 있어요")
    req = ports.requests.get_request(conn, org, event.source_id)
    if (req["type"], req["requester_id"], req["child_id"], req["classroom_id"]) != (
            event.request_type, s.guardian_id, s.child_id, s.classroom_id):
        raise PermissionError("문의와 개인 근거 조회 대상이 달라요")
    messages = ports.requests.messages(conn, org, event.source_id)
    if latest_parent_version(messages) != event.input_version:
        return []
    owner = ports.requests if name == "care" else ports.notes
    source = {"care": "care_request", "daily_notes": "daily_note", "child_records": "daily_record"}[name]
    key, stamp = PERSONAL[source]
    return [{"source": source, key: row[key], stamp: str(day)}
            for row in getattr(owner, name)(conn, org, s, day)
            if row.get("source") == source and row.get(stamp) == str(day) and not suspicious_value(row)]


def _response(value, expected):
    if not isinstance(value, expected):
        raise RuntimeError("도구 응답 형식 오류")
    return value


class Toolbox:
    def __init__(self, ports, incident, item, inputs):
        self.ports, self.incident, self.item, self.inputs = ports, incident, item, inputs
        self.sources, self.candidates, self.seen = [], [], set()
        self.empty_reads, self.missed = [], []
        self.wish = None
        self.result = RoleResult(item)

    def reply_reads(self, body):
        """이 항목의 구절에 연결된 읽기만 허용한다. 제출과 보호자 범위는 서버가 고정한다.
        기간은 하루씩 편다. 비용 상한을 넘는 날은 최근 것부터 열고, 못 연 기간은 missed에 남겨 답과 담임이 알게 한다."""
        from agents.graphs.gather import MAX_CALLS
        from app.modules.documents.public_sources import law_topics

        s = self.incident.scope
        calls, unread = [], []
        if not s.guardian_id or not s.child_id or s.actor_id != s.guardian_id:
            return calls
        received = self.inputs.get("asked_on") or s.today
        if received > s.today:
            return calls
        for call in self.inputs.get("care_sources", ()):
            if not isinstance(call, dict) or call.keys() != {"tool", "args", "quote"}:
                continue
            name, args, quote = call["tool"], call["args"], call["quote"]
            if not isinstance(quote, str) or not quote.strip() or quote not in body or not isinstance(name, str):
                continue
            if isinstance(args, dict):  # 아이는 서버가 정한다. AI가 붙인 child_id는 맞든 틀리든 쓰지 않고 조회만 한다.
                args = {key: value for key, value in args.items() if key != "child_id"}
            dated = name in INQUIRY_TOOLS or name == "forecast"
            until = args.pop("until", None) if dated and isinstance(args, dict) else None
            reads = [args]
            try:
                check_tool("reply", self.item.work_type, name, args)
                if self.incident.request_type == "complaint":
                    check_tool("reply", "complaint", name, args)
                if name == "documents":
                    _doc_args(args, DOC_TYPES)
                elif name == "law_article":
                    if args.get("key") not in law_topics():
                        continue
                elif name in SPAN_TOOLS:
                    reads = [dict(date=str(first), until=str(last)) for first, last in spans(name, args, received)]
                elif dated and args.get("date"):
                    days, early = open_days(dict(args, until=until), *_window(name, s.today, received))
                    reads = [{"date": str(day)} for day in days]
                    unread += early if name in INQUIRY_TOOLS else ()
                else:
                    continue
            except (TypeError, ValueError, PermissionError):
                continue
            calls += [(name, read) for read in reads if (name, read) not in calls]
        over = [(name, {"date": day}) for name in INQUIRY_TOOLS
                for day in sorted(args["date"] for tool, args in calls if tool == name)[:-MAX_DAYS]]
        unread += [date.fromisoformat(args["date"]) for _, args in over]
        if unread:
            self.missed.append(_unread_days(unread, s.today))
        over += [call for call in calls if call[0] not in INQUIRY_TOOLS][MAX_CALLS:]
        return [call for call in calls if call not in over]

    def call(self, name, args):
        job = self.item.work_type
        check_tool(ROUTES[job], job, name, args, has_candidates=bool(self.candidates))
        key = name, json.dumps(args, sort_keys=True)
        if key in self.seen:
            raise ValueError("이미 호출한 도구")
        self.seen.add(key)
        # 답을 쓰는 업무는 바깥 자료 하나가 안 되어도 남은 자료로 계속한다. 원 자료와 기록을 읽는 DB 장애는 그대로 올린다.
        token = missed_reads.set(self.missed) if job in RECLASSIFY_TYPES and missed_reads.get() is None else None
        try:
            try:
                value = self._invoke(name, args)
            except (TimeoutError, ConnectionError):
                value = self._invoke(name, args)
        except Exception as exc:
            source = {"forecast": FORECAST, "law_article": LAW}.get(name)
            if not source or not holds.tool_failure(name, exc) or not missed(source):
                raise
            raise MissedRead(f"{source}: 지금 불러오지 못했어요") from exc
        finally:
            if token:
                missed_reads.reset(token)
        if isinstance(value, RoleResult):
            if value.item != self.item:
                raise PermissionError("다른 배정의 결과")
            self.result = value
            for card in value.cards:
                if card.kind == "reply_draft":
                    self.result = stopped(self.result, holds.answer_gap(card.payload))
            return self.result
        if job == "inquiry" and name in (*CHILD_TOOLS, "forecast") and (value == [] or value is None):
            # 성공한 날짜 조회만 요약한다. 도구 오류와 개인 원문은 보내지 않는다.
            self.empty_reads.append(dict(tool=name, date=args.get("date") or str(self.incident.scope.today)))
        if isinstance(value, list):
            value = [row for row in value if not suspicious_value(row)]
        value = None if suspicious_value(value) else mask_nested(value, phones=name in ("documents", *SPAN_TOOLS, "forecast", "law_article"))
        if name in CHILD_TOOLS and job == "inquiry" and value == []:
            # 조회를 마쳤으나 비어 있으면 기본 검색으로 오늘의 다른 기록을 끌어오지 않는다.
            self.sources.append(dict(tool=name, date=args.get("date"), count=0))
        elif name not in ("memories", "open_cards") and value:
            self.sources.extend(value if isinstance(value, list) else [value])
        return value

    def read_wish(self, fallback):
        """상담 희망은 AI가 한 번 읽는다. 읽지 못하면 확인 필요로 두고, fallback 인자는 기존 호출 계약만 보존한다."""
        if self.wish is None:
            event = self.incident
            # 접수 때 뽑은 희망 시간 구절이 있으면 상담 사연이 든 글 전체 대신 그 구절만 넘긴다.
            self.wish = self.ports.schedule.read_wish(event.org_id, event.scope, event.scope.today, event.source_id,
                                                      self.inputs.get("slot_wanted", {}).get(self.item), fallback)
        return self.wish

    def _mode(self, conn):
        return self.ports.requests.get_request(conn, self.incident.org_id, self.incident.source_id).get("consult_mode")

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
            from agents.graphs.answer import empty_reads

            token = empty_reads.set(tuple(self.empty_reads))
            try:
                return _response(p.reply.draft_answer(event, item, self.sources), RoleResult)
            finally:
                empty_reads.reset(token)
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
        day = date.fromisoformat(args["date"]) if args.get("date") else s.today
        offset = (day - s.today).days
        if name == "photo_activities":
            if (event.source_kind != "request" or event.request_type not in ("inquiry", "consultation")
                    or not s.child_id or not s.guardian_id or s.actor_id != s.guardian_id
                    or not args.get("date") or not -RECORD_DAYS <= offset <= 0):
                raise PermissionError("보호자 문의의 사진 활동 범위 밖")
            # 사진 원문·ID는 모델에 돌려주지 않고, 답을 쓸 때 요청 판과 보호자 관계를 다시 검증한다.
            return [dict(tool=name, date=str(day))]
        if name == "forecast":
            from app.modules.documents.public_sources import FORECAST_DAYS
            if job == "inquiry" and not args.get("date"):
                raise ValueError("예보 날짜 필요")
            if not 0 <= offset <= FORECAST_DAYS:
                raise ValueError("예보 범위 밖")
            return p.reply.forecast(s, day)
        if name == "law_article":
            from app.modules.documents.public_sources import law_topics
            if args.get("key") not in law_topics():
                raise ValueError("법령 키 확인 필요")
            return p.reply.law_article(s, args["key"])
        if name == "documents":
            from app.modules.documents import search

            doc_type, query = _doc_args(args, DOC_TYPES)
            with p.transaction() as conn:
                rows = p.reply.documents(conn, org, s, job, doc_type, query, limit=search.POOL)
            return search.reorder(org, query, rows, 8)
        # AI를 기다리는 동안 DB를 붙잡지 않게 먼저 읽고, 아래 트랜잭션에서는 그 사이 바뀐 것이 없는지 보고 쓴다.
        prepared = None
        claimed = replace(item, claim=data.get("claims", {}).get(item))
        if name == "care" and job in ("medication", "pickup"):
            prepared = p.notes.prepare_care(org, event, claimed)
        elif name == "consult_slots":
            if not in_slot_window(s.today, day):
                raise ValueError("상담 범위 밖")
        with p.transaction() as conn:
            scope = conn, org, s
            if name == "photo_results":
                rows = p.photos.photo_results(*scope, data.get("photo_ids", (event.source_id,)))
                return stopped(p.photos.review_photos(conn, org, event, item), holds.photo_consent(rows))
            if name == "care" and job in ("medication", "pickup"):
                return _care_review(p, conn, event, claimed, data.get("care_gaps"), prepared)
            if name == "consult_slots":
                outside = bool((self.wish or {}).get("outside_hours"))
                if outside and p.schedule.offered_outside(conn, org, event.source_id):
                    return RoleResult(item, (outside_reply(self.wish, self._mode(conn)),))
                rows = _response(p.schedule.consult_slots(*scope, day, event.source_id,
                                                          **({} if self.wish is None else {"wish": self.wish})), list)
                if args.get("date"):
                    from app.core.schedule import KST

                    rows[:] = [r for r in rows if "start" not in r or r["start"].astimezone(KST).date() == day]
                self.candidates = rows[:3]
                if outside and not self.candidates:
                    return RoleResult(item, (outside_reply(self.wish, self._mode(conn)),))
                if question := slot_question(self.candidates, beyond=beyond_window(self.wish, s.today), unclear=bool((self.wish or {}).get("invalid_date"))):
                    return RoleResult(item, needs_info=(question,))
                return self.candidates
            if name in SPAN_TOOLS:
                (first, last), *rest = spans(name, args, s.today)
                if rest:
                    raise ValueError("한 번에 읽을 기간을 넘어요")
                return getattr(p.reply, name)(*scope, job, first, last)
            if name == "memories":
                return dict(tones=p.load_tones(conn, org, s.teacher_id) if s.teacher_id else [],
                            preferences=p.load_preferences(conn, org, s.guardian_id) if s.guardian_id else [])
            if name == "open_cards":
                return p.cards.open_cards(*scope, job)
            if name in ("child_records", "daily_notes", "care"):
                if not s.child_id or not -RECORD_DAYS <= offset <= 0:
                    raise ValueError("아이 또는 날짜 범위 밖")
                if job == "inquiry" and event.source_kind == "request":
                    # 보호자 문의의 개인 근거만 접수 판과 대조한다. 교직원 문의는 담임 범위로 직접 조회한다.
                    return _personal_refs(p, conn, event, name, day)
                owner = p.requests if name == "care" else p.notes
                return getattr(owner, name)(*scope, day)
            if name == "photo_status":
                return p.photos.photo_status(*scope, s.today)
            if name == "group_inquiries":
                return p.requests.group_inquiries(*scope)
            if name == "consult_history":
                return p.schedule.consult_history(*scope)
            raise PermissionError("지원하지 않는 도구")


def in_slot_window(today, day):
    return 0 <= (day - today).days <= CONSULTATION_WINDOW_DAYS


def beyond_window(wish, today):
    """보호자가 바란 날이 모두 상담을 잡을 수 있는 두 주 뒤인가요."""
    first = (wish or {}).get("date_from")
    return bool(first) and (date.fromisoformat(first) - today).days > CONSULTATION_WINDOW_DAYS


def outside_reply(wish, mode):
    """상담 시간 밖의 때를 바란 보호자에게 담임이 직접 답할 빈 회신이다. 무엇을 바라는지와 앱이 못 하는 일을 먼저 알린다."""
    from app.core.config import settings
    from app.modules.consultations.slots import wish_label

    opens, closes = settings.work_hours
    wanted = " · ".join(filter(None, [wish_label(wish), {"video": "화상", "in_person": "대면"}.get(mode)]))
    lead = (f"보호자가 상담 시간(평일 {opens:%H:%M}~{closes:%H:%M}) 밖의 때를 바라세요." if (wish or {}).get("outside_hours")
            else "보호자가 맞는 시간이 없어 여쭤보셨어요.")
    problems = [f"{lead} 바란 때: {wanted}" if wanted else lead, "앱 예약과 화상 방은 원 상담 시간 안에서만 만들 수 있어요."]
    return CardDraft("needs_info", "manual", {"text": "", "outside_hours": True, "check_result": {
        "passed": False, "issues": [{"field": "상담 시간", "problem": problem} for problem in problems], "attempt": 0}})


def slot_question(candidates, *, beyond=False, unclear=False):
    if not holds.slots_empty(candidates):
        return None
    if unclear:
        return "날짜와 시간을 정확히 읽지 못했어요. 원하시는 날짜와 시간을 함께 알려 주세요."
    if beyond:
        return f"상담은 오늘부터 {CONSULTATION_WINDOW_DAYS}일 안의 날짜로 잡을 수 있어요. 그 안에서 가능한 날짜를 알려 주세요."
    return "맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요."
