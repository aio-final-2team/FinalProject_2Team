"""설계 A의 담당별 업무와 접근 가능한 도구예요."""

from typing import NamedTuple


class Role(NamedTuple):
    prompt: str
    tools: tuple[str, ...]


_CONTROL = ("write_card", "hold", "report_to_supervisor")
_READ = ("documents", "calendar", "child_records", "daily_notes", "care", "memories", "open_cards")


class Design:
    routes = {
        "photo": "photo", "daily_note": "note", "medication": "note", "pickup": "note",
        "consultation": "schedule", "consult_prep": "schedule", "consult_summary": "schedule",
        "event_check": "schedule", "menu_read": "schedule", "doc_compare": "schedule",
        "inquiry": "reply", "complaint": "reply", "correction": "reply",
    }
    roles = {
        "photo": Role("photo_results를 한 번 호출한다. 사진별 공개 동의·품질 점검 결과와 불확실한 얼굴의 교사 확인 요청은 "
                      "needs_info 한 장에 자동으로 저장된다. 공개 동의가 없으면 자동으로 보류하고 사람에게 보고한다. "
                      "같은 일로 write_card·hold·report_to_supervisor를 다시 부르지 말고 done으로 마친다.",
                      (*_CONTROL, "photo_results", "photo_status")),
        "note": Role("돌봄 요청과 알림장 마감을 맡는다. daily_note는 실행기가 정한 오늘 날짜로 마감한다. "
                     "행사 준비물이 있으면 calendar에서 행사 이름 핵심어 한 낱말로 날짜와 원문을 확인하고 "
                     "가정에서 챙길 것과 보내지 않아도 되는 것을 supplies에 담는다. "
                     "개인 기록을 따로 조회하지 않아도 draft_daily_notes가 반 전체 또는 지정한 아이의 자료를 읽는다. "
                     "마감마다 이 도구를 한 번 호출한다. 검토 카드까지 저장되므로 write_card 없이 done으로 마친다.",
                     (*_CONTROL, *_READ, "photo_status", "draft_daily_notes")),
        "schedule": Role("행사 점검은 event_check에 행사 핵심어 한 낱말을 넣는다. calendar도 반 이름을 빼고 한 낱말로 찾는다. "
                         "한 행사에 일정이 여럿이면 calendar 원문에서 해당 일정을 구별하는 핵심어를 고른다. "
                         "예보가 필요하면 calendar로 날짜를 찾고 forecast를 조회한 뒤 event_check로 점검한다. "
                         "날짜 근거가 없으면 다른 핵심어로 다시 찾고, 그래도 없으면 카드를 만들지 않고 hold한다. "
                         "충돌 시 보류와 필요한 정정 보고는 자동이다. "
                         "상담 신청은 consult_slots 조회 후 후보가 있으면 write_card(kind=\"consult_slots\", payload={})로 "
                         "한 장만 남기고 done으로 끝낸다. 별도 답변 초안은 쓰지 않는다.",
                         (*_CONTROL, *_READ, "forecast", "event_check", "consult_slots", "consult_history",
                          "summarize_consultation")),
        "reply": Role("문의·민원은 질문 항목마다 이번 업무에서 근거를 조회한 뒤 draft_answer로 답한다. "
                      "문서는 documents에 대상 이름의 핵심어 한 낱말을 넣고, 못 찾으면 검색어나 문서 종류를 바꾼다. "
                      "자료가 부족해도 draft_answer가 초안과 필요한 보류를 남긴다. "
                      "상담 신청은 직접 카드를 쓰지 말고 report_to_supervisor로 consultation에 넘긴다. "
                      "정정할 때 schedule_read로 점검 근거를 확인한다.",
                      (*_CONTROL, *_READ, "forecast", "law_article", "draft_answer", "group_inquiries", "schedule_read")),
    }

    def run_case(self, case, *, fixtures, model_factory):
        from .runner import run_case

        return run_case(case, fixtures=fixtures, model_factory=model_factory)


DESIGN = Design()
