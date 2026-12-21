"""설계 B 배정표와 사건별 실행기."""

from dataclasses import dataclass
from datetime import datetime
from time import perf_counter

from app.mock import seed

from . import storage
from .supervisor import supervise
from .tools import ROLE_TOOLS, Event, Scope


@dataclass(frozen=True)
class Role:
    prompt: str
    tools: tuple[str, ...]


class Backend:
    routes = {"photo": "photo", "daily_note": "note", "medication": "note", "pickup": "note",
              **dict.fromkeys(("consultation", "consult_prep", "consult_summary", "event_check",
                               "inquiry", "complaint", "correction"), "consult")}
    roles = {
        "photo": Role("사진 검토는 photo_results로 얼굴·공개 동의·흐림을 확인하고 needs_info 검토안을 남긴다.",
                      ROLE_TOOLS["photo"]),
        "note": Role("""마감은 note_dossier로 한 번 조회하고 준비물을 확인해 draft_daily_notes로 작성한다.
event_check·calendar엔 행사 이름 핵심어 한 낱말을 넣는다. 직접 조회는 calendar로 한다.
날짜 충돌은 event_check, 사진 재검토는 photo로 보고한다. 투약·귀가는 care로 확인해 아직 처리되지 않은 건은 needs_info로 남긴다.
care가 저장한 카드는 다시 쓰지 않는다. missing_fields가 있으면 확인 전까지 안내를 보류할지 판단한다.""",
                     ROLE_TOOLS["note"]),
        "consult": Role("""상담 건 안에서 업무별로 처리한다. 남은 항목과 근거는 case_status로 확인한다(job은 현재 jobs 중 하나, args={}).
감독이 이미 범위 밖으로 분류한 부탁은 다시 보고하지 않는다. 남은 부탁은 각각의 근거로 처리한다.
문의·민원은 문서나 기록 조회 후 draft_answer로 답한다. 민원에서는 개인 기록과 식단·일정 문서를 조회하지 않는다.
event_check도 알림장을 읽으므로 민원에서는 쓰지 않는다.
예약은 consult_slots 조회 후 후보가 있으면 write_card(kind="consult_slots",payload={})로 남긴다.
상담 준비는 이력과 기록으로 director_report를 작성하고 상담 녹취록은 summarize_consultation으로 요약한다.
event_check·calendar엔 행사 이름 핵심어 한 낱말을 넣는다. 행사 점검은 event_check로 한다.
reply_draft는 문의·민원·정정에만 쓴다. correction 항목은 감독을 거치지 않고 근거 번호와 날짜를 넣어
원장 확인을 전제로 한 reply_draft(payload에 purpose="correction", text, evidence_ids)를 쓴다.""", ROLE_TOOLS["consult"]),
    }

    def run_case(self, case, *, fixtures, model_factory):
        steps, seconds = [], None
        try:
            with fixtures.restore() as engine:
                storage.install(engine)
                start = perf_counter()
                for item in case["event"]:
                    try:
                        step = self._step(engine, fixtures, item, steps, model_factory, case.get("fail_tool"))
                    except Exception as exc:
                        step = {"event_id": item["id"], "failures": [type(exc).__name__], "error": "event"}
                    steps.append(step)
                seconds = round(perf_counter() - start, 6)
        except Exception as exc:
            steps.append({"error": "case", "failures": [type(exc).__name__]})
        return {"case_id": case["id"], "steps": steps, "seconds": seconds, "totals": _totals(steps)}

    def _step(self, engine, fixtures, item, history, factory, fail_tool):
        at = datetime.fromisoformat(item["at"]) if "at" in item else fixtures.START
        args = dict(org_id=str(seed.ORG), classroom_id=str(seed.CLASS_STAR), teacher_id=str(seed.TEACHER))
        args.update(item.get("scope", {}))
        if item.get("request_types") and not (args.get("child_id") and args.get("guardian_id")):
            raise ValueError("보호자와 아이 정보가 필요해요")
        if item.get("transcript"):
            if args.get("guardian_id") or not args.get("child_id"):
                raise ValueError("상담 녹취록은 담임 교사 전용이에요")
            args["transcript"] = fixtures.transcripts()[item["transcript"]]
        scope = Scope(now=fixtures.clock(at).now(fixtures.KST), fixtures=fixtures, **args)
        event = Event(item["id"], item["body"], tuple(item.get("request_types", ())),
                      tuple(item.get("triggers", ())), item.get("version", 1))
        info = dict(event_id=event.id, at=scope.now.isoformat(), body=event.body)
        info.update(storage.apply_action(engine, item.get("action"), scope, history))
        if "human" in info:
            return info
        return info | supervise(self, event, scope, engine, factory, fail_tool)


def _totals(steps):
    totals = {name: sum(len(step.get(name, ())) for step in steps)
              for name in ("cards", "holds", "reports", "handoffs", "escalations", "calls", "tools", "failures", "fallbacks")}
    usages = [c["usage"] for s in steps for c in s.get("calls", []) if c["usage"]]
    totals["missing_usage"] = totals["calls"] - len(usages)
    totals["max_prompt_tokens"] = max((u["prompt_tokens"] for u in usages), default=None)
    for key in ("prompt_tokens", "completion_tokens", "cached_tokens", "total_tokens"):
        totals[key] = sum(u[key] for u in usages) if usages else None
    return totals


DESIGN = Backend()
