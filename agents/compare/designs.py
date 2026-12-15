"""비교할 두 배정표예요. 업무별 관련 도구와 지침은 한 번씩만 정의해요."""

from agents.compare.supervisor import Design
from agents.compare.worker import Role

CONTROL = ("hold", "report_to_supervisor", "write_card")
RECORDS = ("child_records", "daily_notes", "care", "memories")
REFERENCE = ("documents", "calendar", "forecast", "law_article")
ANSWER = (*REFERENCE, *RECORDS, "group_inquiries", "draft_answer")
RELEVANT = {
    "photo": ("photo_status", "photo_results"),
    "daily_note": (*RECORDS, "photo_status", "documents", "calendar", "open_cards", "draft_daily_notes"),
    "medication": ("care", "open_cards", "draft_daily_notes"),
    "pickup": ("care", "open_cards", "draft_daily_notes"),
    "consultation": ("consult_slots", "consult_history"),
    "consult_prep": (*RECORDS, "consult_history", "consult_slots"),
    "consult_summary": ("summarize_consultation",),
    "event_check": ("event_check", "calendar", "open_cards", "documents", "forecast"),
    "inquiry": ANSWER,
    "complaint": (*REFERENCE, "memories", "group_inquiries", "draft_answer"),
    "correction": ("calendar", "documents", "open_cards", "event_check"),
}
RELEVANT = {job: (*tools, *CONTROL) for job, tools in RELEVANT.items()}

PHOTO = """
사진 등록·재분류(photo) 때 얼굴 후보와 동의·흐림을 대조해 needs_info에 검토안을 남긴다.
모호한 얼굴은 교사에게 확인하고 동의 충돌·공개 철회는 human으로 올린다.
"""
NOTE = """
하루 마감(daily_note)은 교사 활동과 아이 메모가 연결된 draft_daily_notes를 한 번 호출한다.
행사 준비물은 calendar로 해당 반 원문을 읽고 날짜 확인 후 준비물과 불필요한 것까지 supplies에 적는다.
충돌이 남으면 안내를 보류하고 event_check로 올린다. 사진 재판정은 photo로 올린다.
투약(medication)·귀가(pickup) 접수는 care로 확인하고 미결은 needs_info로 남긴다. 처리를 단정하지 않는다.
"""
SCHEDULE = """
상담 신청(consultation)은 희망일의 consult_slots 조회 후 write_card(kind="consult_slots", payload={})로
후보를 남긴다. 자리가 없으면 needs_info로 재문의한다. 상담 전(consult_prep)에는 이력과 기록을 읽고
director_report에 준비 메모를 남긴다. 대본 도착(consult_summary)은 summarize_consultation만 사용한다.
행사 전(event_check)에는 event_check에 행사 핵심어 한 낱말을 넣는다. 날짜·요일 충돌이면 hold하고
open_cards로 미결 정정을 확인한다. 없다면 정정(correction)이 필요하다. 담당 안이면 바로 작성하고
담당 밖이면 근거 번호와 날짜를 담아 correction으로 올린다. 일치하면 director_report에 점검 결과를 남긴다.
"""
REPLY = """
문의(inquiry)·민원(complaint)은 적합한 문서나 해당 아이 기록을 먼저 조회하고 draft_answer로 답한다.
단순 전달(intent=notice)은 답을 만들지 않는다. 범위 밖 정보는 보류하고 human으로 올린다.
정정(correction)은 충돌 근거를 대조해 원장 확인을 전제로 한 조건부 정정 공지 한 장을
write_card(kind="reply_draft", payload={purpose:"correction",text:문안,evidence_ids:근거번호목록})로 남긴다.
"""


def _role(name, jobs, prompt):
    tools = {tool for job in jobs for tool in RELEVANT[job]}
    return Role(f"{name} 담당. 담당 업무는 {', '.join(jobs)}이다. 현재 배정과 그에 따른 후속 일만 한다.\n" + prompt,
                tuple(sorted(tools)))


SHARED = {"photo": ("photo",), "note": ("daily_note", "medication", "pickup")}
COMMON = {"photo": _role("포토", SHARED["photo"], PHOTO), "note": _role("알림장", SHARED["note"], NOTE)}
APPOINTMENTS = ("consultation", "consult_prep", "consult_summary", "event_check")
REPLIES = ("inquiry", "complaint", "correction")


def _design(**roles):
    routes = {job: actor for actor, jobs in SHARED.items() for job in jobs}
    workers = COMMON.copy()
    for actor, (name, jobs, prompt) in roles.items():
        workers[actor] = _role(name, jobs, prompt)
        routes.update(dict.fromkeys(jobs, actor))
    # 감독과 일꾼에게 보여 주는 업무 순서도 맞춰요.
    return Design(workers, {job: routes[job] for job in RELEVANT}, RELEVANT)


DESIGN_A = _design(schedule=("스케줄", APPOINTMENTS, SCHEDULE), reply=("답변", REPLIES, REPLY))
DESIGN_B = _design(consult=("상담", APPOINTMENTS + REPLIES, SCHEDULE + REPLY))
DESIGNS = {"A": DESIGN_A, "B": DESIGN_B}
