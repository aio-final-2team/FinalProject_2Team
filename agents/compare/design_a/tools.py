"""담당별로 허용된 도구의 스키마와 실행을 한 곳에서 연결해요."""

from copy import deepcopy
from inspect import Parameter, signature
from types import FunctionType, SimpleNamespace

from pydantic import ConfigDict, Field, create_model

from agents import consultations
from agents.compare import holds
from agents.graphs import answer, daily_note, gather
from agents.llm import ModelError
from app.api.schemas.actions import CardKind

from . import DESIGN
from .ports import NotePhotos, Ports
from .services import photo, reply, schedule
from .store import Dispatch


def _bind(func, **dependencies):
    """주입 인자가 없는 기존 함수만 전용 네임스페이스에서 호출해요. 병렬 실행 중에도 모듈 전역 변수는 바뀌지 않아요."""
    local = FunctionType(func.__code__, func.__globals__ | dependencies, func.__name__,
                         func.__defaults__, func.__closure__)
    local.__kwdefaults__ = func.__kwdefaults__
    return local


def _protect_target(data):
    if isinstance(data, list):
        for value in data:
            _protect_target(value)
    if isinstance(data, dict):
        if data.keys() & {"org_id", "classroom_id", "child_id", "guardian_id", "requester_id", "teacher_id",
                          "event_id", "version", "request_id", "assignee_id", "subject_id", "target", "status", "note_date", "today"}:
            raise ValueError("대상과 상태는 실행기가 지정해요")
        for value in data.values():
            _protect_target(value)


class Toolbox(Ports):
    def __init__(self, scope, engine, event, trace, job, fail_tool=None):
        if DESIGN.routes[job] != trace.actor:
            raise PermissionError("업무 담당이 달라요")
        super().__init__(scope, engine, event, job)
        self.trace, self.fail_tool = trace, fail_tool
        self.names = tuple(sorted(DESIGN.roles[trace.actor].tools))
        self.dispatch = Dispatch(engine, event)
        self.calendar_checked = False
        self.classification = {}
        self.correction_check = None

    def specs(self):
        return [self._write_card_spec() if name == "write_card" else TOOLS[name][0] for name in self.names]

    def call(self, name, args):
        if name not in self.names:
            raise PermissionError("이 담당에게 허용되지 않은 도구예요")
        values = TOOLS[name][1].model_validate(args).model_dump()
        if name == self.fail_tool or (name, self.fail_tool) in {("event_check", "calendar"), ("photo_status", "photo_results")}:
            raise RuntimeError("도구 장애 주입")
        result = getattr(self, name)(**values)
        if name == "calendar":
            self.calendar_checked = True
            reply.collect_calendar(self, result)
        return result

    def photo_results(self):
        """얼굴 인식 결과·공개 동의·흐림·게시 상태를 점검하고 사진별 needs_info 문구를 검토안 한 장으로 자동 저장해요. 추가 카드 없이 마쳐요."""
        return photo.review(self, super().photo_results(), photo_consent=holds.photo_consent)

    def event_check(self, query: str):
        """행사 이름의 핵심어 한 낱말로 날짜와 요일을 점검해요. 일치하면 보고서를 남겨요. 충돌이 있으면 자동으로 보류하고, 정정이 필요하면 감독에게 보고해요."""
        return schedule.event_check(self, super().event_check(query), query=query, holds=holds)

    def consult_slots(self, date: str):
        """오늘부터 14일 이내 하루(YYYY-MM-DD)의 상담 가능 시간을 찾아요. 상담 신청은 후보 카드 한 장만 쓰세요. 만석이면 다른 날을 묻는 카드가 자동으로 남아요."""
        return schedule.consult_slots(self, super().consult_slots(date), holds=holds)

    def _card(self, kind, draft, child=None):
        return self.dispatch.card(self.job, self.trace, self.s, kind, draft, child)

    def skip_notice(self):
        if reply.is_notice(self):
            return reply.skip_notice(self)

    def draft_answer(self):
        """질문별로 문서나 기록을 조회한 뒤 한 번 호출해요. 근거가 없거나 충돌하면 카드와 보류를 함께 남겨요. 정정은 schedule_read와 대기 중인 카드 확인 후 조건부 카드를 남겨요."""
        if self.job == "correction":
            check, self.correction_check = self.correction_check, None
            return reply.correction(self, check)
        if skipped := self.skip_notice():
            return skipped
        picked = gather._pick([*self.found, *getattr(self, "calendar_sources", ())])
        # 자료를 고르는 일은 바깥 루프가 맡아요. 기존 그래프의 인용 검증·검사·재작성은 유지해요.
        writer = self.trace.model("DOCUMENT")
        attempts = []

        def write(system, user):
            try:
                proposal = writer.json(system, user)
            except ModelError as exc:
                attempts.append("invalid_json" if exc.format else "model_error")
                raise
            # 원문·인용은 버리고 작성 규격에서 확인하는 필드 구조만 남겨요.
            attempts.append({key: type(proposal[key]).__name__ for key in
                             ("text", "evidence", "no_evidence", "conflict", "partial") if key in proposal})
            return proposal

        result = answer.draft_answer(self.event.body, lambda kind, _: picked if kind == "notice" else [],
                                     SimpleNamespace(json=write), self.trace.model("CHECKER"),
                                     today=self.s.today, who=reply.answer_context(self, picked),
                                     reply_card=bool(self.event.request_types),
                                     explain_conflict=not self.event.request_types,
                                     **{k: v for k, v in self.memory.items() if k != "child_notes"})
        check = result["check_result"]
        if check["attempt"] == 0:
            self.trace.fallbacks.append({"kind": "draft_answer", "reason": check["issues"][0]["problem"],
                                         "candidates": len(picked), "attempts": attempts})
        return reply.save_answer(self, result)

    def draft_daily_notes(self, supplies: str = ""):
        """교직원 알림장 마감 전용이에요. 오늘 활동·관찰·돌봄을 직접 읽고 아이별 검토 카드를 저장해요.
        supplies에는 calendar로 날짜와 원문을 확인한 준비물 안내만 넣어요. 없으면 생략해요.
        입력이 비면 자동 보류하고 needs_info를 남겨요. 따로 write_card를 호출하지 마세요."""
        from .services.note import start_close

        if self.job != "daily_note" or self.s.guardian_id:
            raise PermissionError("알림장 마감은 교직원 전용이에요")
        payload = self.note_payload(supplies)
        stopped = start_close(self, payload)
        if stopped:
            return stopped

        def toolbox_for(child):
            return NotePhotos(self, child)

        drafts = daily_note.draft_daily_notes(payload, self.trace.model("DOCUMENT"), self.trace.model("CHECKER"),
                                              workers=1, toolbox_for=toolbox_for, gather_model=self.trace.model("GATHER"))
        saved, duplicates = [], 0
        for draft in drafts:
            if draft.get("handoff_reason"):
                self.trace.fallbacks.append(draft["handoff_reason"])
            if self._card("daily_note", draft, draft["child_id"]).get("already_exists"):
                duplicates += 1
            else:
                saved.append(draft)
        result = {"count": len(saved), "needs_check": sum(bool(d["open_checks"]) for d in saved)}
        if duplicates:
            result.update(already_exists=True, message="이미 있음", duplicate_count=duplicates)
        return result

    def summarize_consultation(self):
        """실행기가 준 상담 녹취록을 요약하고 건강 등 주의할 발언을 표시한 비공개 상담 기록 초안을 남겨요."""
        if not self.s.transcript or not self.s.child_id or self.s.guardian_id:
            raise PermissionError("담임 교사의 상담 녹취록이 필요해요")
        summarize = _bind(consultations.summarize, OpenAIModel=self.trace.model)
        summary = summarize(self.s.transcript, stub=False, day=self.s.today)
        return self._card("consult_summary", summary)

    def _write_card_spec(self):
        # 병렬로 실행되는 다른 담당의 선택지에 이번 업무의 조회 결과가 섞이지 않게 해요.
        spec = deepcopy(TOOLS["write_card"][0])
        kinds = spec["args"]["properties"]["kind"]["enum"]
        kinds.remove("daily_note")
        if "consult_slots" not in self.names or not self.candidates:
            kinds.remove("consult_slots")
        else:
            spec["description"] += " consult_slots는 payload에 빈 객체({})를 넘기면 마지막으로 조회한 상담 후보가 담겨요."
        return spec

    def write_card(self, kind: CardKind, payload: dict):
        """검토 카드의 payload에 text·evidence_ids·purpose를 적어요. 알림장은 알림장 담당의 draft_daily_notes가 저장해요.
        상담 가능 시간은 일정 담당이 조회한 뒤 저장해요. 다른 담당이 상담을 요청할 때는 report_to_supervisor에 needed=consultation을 적어요."""
        _protect_target(payload)
        if kind == "daily_note":
            if self.s.guardian_id:
                return {"saved": False, "message": "알림장 마감은 교직원 전용 업무예요."}
            if self.job != "daily_note":
                return {"saved": False, "message": "알림장 담당의 daily_note 업무에서만 마감할 수 있어요."}
            if any(c["kind"] == kind for c in self.trace.cards):
                return {"already_exists": True, "message": "알림장이 이미 저장됐어요."}
            return {"saved": False, "message": "draft_daily_notes를 한 번 호출하면 검토 카드까지 저장돼요."}
        if kind == "consult_slots":
            if "consult_slots" not in self.names:
                return {"saved": False, "message": "report_to_supervisor로 needed=consultation을 요청하세요."}
            if not self.candidates or payload:
                raise ValueError("조회한 후보만 사용해요")
            payload = {"slots": self.candidates[:3]}
        elif not payload:
            raise ValueError("초안 내용이 필요해요")
        return self._card(kind, payload)

    def hold(self, reason: str):
        """안내를 보류하고 이유를 기록해요."""
        return self.dispatch.hold(self.job, self.trace, reason)

    def report_to_supervisor(self, reason: str, needed: str):
        """담당 밖의 일과 근거를 감독에게 올려요. needed는 남은 업무 이름 또는 human이에요."""
        return self.dispatch.report(self.job, self.trace, reason, needed)


def _spec(func):
    """실행 함수의 인자와 모델에 보여 주는 JSON 스키마를 한 곳에서 정해요."""
    fields = {}
    for key, p in signature(func).parameters.items():
        if key == "self":
            continue
        default = ... if p.default is Parameter.empty else p.default
        # 선택 인자의 빈 문자열 기본값은 생략해도 그대로 보내도 같아야 해요.
        if p.annotation is str and default == "":
            default = Field(default="", min_length=0)
        fields[key] = (p.annotation, default)
    schema = create_model(func.__name__, __config__=ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True,
                                                              str_min_length=1), **fields)
    spec = {"name": func.__name__, "description": func.__doc__, "args": schema.model_json_schema()}
    return spec, schema


TOOLS = {name: _spec(getattr(Toolbox, name)) for name in {n for role in DESIGN.roles.values() for n in role.tools}}
