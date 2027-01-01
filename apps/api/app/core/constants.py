"""모의·DB 백엔드가 함께 쓰는 알림 문구와 요청 유형이에요."""

from app.core.schedule import KST
from datetime import datetime

CONSULTATION_WINDOW_DAYS = 14  # 오늘부터 상담을 잡을 수 있는 마지막 날까지예요.

CONSENT_VERSION = "2026-12-12"
# 만 14세 미만 아이의 보호자 동의는 확인까지 해야 해서, 동의 표시를 확인했다고 문자로 알려요(시행령 제17조의2①1호).
CONSENT_CONFIRM_MESSAGE = "[유치온] 자녀 개인정보 처리에 동의하신 것을 확인했어요. 동의 내용은 앱의 동의 화면에서 볼 수 있어요."
SIGNUP_PHONE_WINDOW_SECONDS = 3600
SIGNUP_PHONE_MAX_ATTEMPTS = 5
SIGNUP_PHONE_MESSAGE = "유치온 인증번호는 {code}예요. 5분 안에 입력해 주세요."
SIGNUP_INVITE_MESSAGE = "유치온 초대 코드는 {code}예요. 7일 안에 가입해 주세요."
SIGNUP_JOIN_MAX_FAILURES = 10
SIGNUP_JOIN_WINDOW_SECONDS = 3600

NOTIFICATION_TITLES = {
    "class_photo_failed": "사진을 다시 올려 주세요",
    "join_requested": "보호자 연결 요청이 왔어요",
    "bus_arriving": "우리 정류장에 버스가 5분 안에 도착해요",
    "class_meetup_fixed": "반 모임이 확정됐어요", "class_meetup_cancelled": "반 모임이 취소됐어요",
    "photo_face_candidate": "혹시 우리 아이인가요?",
    "needs_info": "정보가 더 필요해요", "new_card": "새 요청이 왔어요",
    "urgent_complaint": "긴급 민원", "uncertain_complaint": "분류 확인이 필요한 민원",
    "director_report": "원장 보고 카드", "on_hold": "확인이 늦어지고 있어요",
    "sent_or_booked": "답변 도착", "parent_confirmed": "학부모가 확인했어요 · 처리 완료를 눌러 주세요",
    "completed": "처리 완료", "rejected": "처리할 수 없는 요청이에요", "note_sent": "오늘 알림장",
    "note_corrected": "알림장이 고쳐졌어요",
    "org_post": "원 소식이 올라왔어요",
    "feed_comment": "새 댓글이 달렸어요",
    "slot_hold_expired": "잡아 둔 시간이 풀렸어요", "hold_resumed": "보류 카드가 재개됐어요",
    "care_requested": "투약·귀가 요청이 왔어요", "care_confirmed": "선생님이 요청을 확인했어요",
    "parent_message": "학부모가 글을 더 남겼어요",
    "care_rejected": "투약·귀가 요청이 거절됐어요", "cancelled": "학부모가 요청을 취소했어요",
    "consultation_booked": "상담 예약 확정", "reassigned": "요청이 배정됐어요",
    "consultation_ending": "상담 종료가 가까워요", "consultation_delayed": "상담 대체 시간을 확인해 주세요",
    "consultation_cancelled": "상담이 취소됐어요",
    "consultation_starting": "곧 상담이 시작돼요", "class_photo_published": "우리 아이 사진이 왔어요",
    "join_approved": "아이와 연결됐어요", "care_handled": "원장님이 요청을 처리했어요",
    "care_undone": "선생님이 완료를 되돌렸어요",
}
# 위험 알림 kind는 계약이라 이름에 complaint가 남아 있어요. 사람이 보는 제목만 요청 유형에 맞춰요.
RISK_NOTICE_TYPE_NAMES = {"inquiry": "문의", "consultation": "상담", "complaint": "민원"}
CLASS_HANDOVER_REASON = "반 담당 선생님이 바뀌었어요"
REASSIGN_AFTER_INSTRUCTION = "지시를 남겼어요. 회신 카드를 담당 선생님에게 재배정해 주세요."
DIRECTOR_NOTE_NOTICE = "원장님이 이 글에 말을 남겼어요. 열어서 읽어 주세요."
DIRECTOR_NOTE_FIRST = "원장님이 이 글에 말을 남겼어요. 읽어 보고 다시 눌러 주세요."
NOTE_ON_CLOSED = "이미 끝난 글이라 말을 남길 수 없어요."
NOTE_ON_UNCERTAIN = "급한 글인지 먼저 정해 주세요. 일반으로 정하면 담임이 답을 쓸 수 있어요."
NOTE_ON_REPORT = "담임이 원장님 답을 기다리고 있어요. 원장 보고에서 지시를 남겨 주세요."


def notification_title(kind, request_type=None, *, rescheduled=False):
    if kind == "consultation_cancelled" and rescheduled:
        return "상담 시간을 다시 정해요"
    title = NOTIFICATION_TITLES[kind]
    if kind in ("urgent_complaint", "uncertain_complaint") and request_type in RISK_NOTICE_TYPE_NAMES:
        return title.replace("민원", RISK_NOTICE_TYPE_NAMES[request_type])
    return title


def care_report_body(request_type, urgent):
    name = "투약" if request_type == "medication" else "귀가"
    return f"{name} 요청에 {'긴급한' if urgent else '원장님이 볼'} 내용이 있어요. {'먼저 ' if urgent else ''}확인해 주세요."


def care_done_body(label, day, at, *, actual_time=None, actual_at=None):
    """확인·완료 알림의 글이에요. 할 날이 누른 날과 다르면 그 날짜를 앞에 적어, 지난 일을 오늘 한 것으로 읽지 않게 해요."""
    if actual_at and actual_time:
        dose_day = datetime.fromisoformat(actual_at).astimezone(KST).date()
        prefix = f"{dose_day.month}월 {dose_day.day}일 " if dose_day != at.astimezone(KST).date() else ""
        return f"{prefix}{actual_time} {label}"
    head = f"{actual_time} {label}" if actual_time else label
    return head if day == at.astimezone(KST).date() else f"{day.month}월 {day.day}일 요청 · {head}"


def care_undone_body(request_type, reason_text, *, actual_time=None, actual_at=None, at=None):
    """선생님이 잘못 누른 완료를 되돌렸을 때 요청한 보호자에게 가는 글이에요. 아직 끝나지 않았다는 것을 먼저 적어요."""
    name, before = ("투약", "투약 전") if request_type == "medication" else ("하원", "하원 전")
    date = datetime.fromisoformat(actual_at).astimezone(KST).date() if actual_at else None
    prefix = f"{date.month}월 {date.day}일 " if date and at and date != at.astimezone(KST).date() else ""
    what = f"{prefix}{actual_time} {name}" if actual_time and request_type == "medication" else name
    return f"선생님이 {what} 완료를 되돌렸어요. 아직 {before}이에요. 이유: {reason_text}"


def korean_when(at):
    """상담 시각을 화면과 같은 꼴로 써요: '12월 29일 (화) 16:00'(한국 시각)."""
    at = at.astimezone(KST)
    return f"{at.month}월 {at.day}일 ({'월화수목금토일'[at.weekday()]}) {at:%H:%M}"


def consultation_booking_body(start, end, mode):
    label = "화상" if mode == "video" else "대면"
    return f"{korean_when(start)}~{end.astimezone(KST):%H:%M} · {label} 상담"


def consultation_cancel_body(start, end, mode, reason, rescheduled, to_parent):
    again = "같은 대화에서 시간을 다시 골라 주세요. " if to_parent else "보호자가 시간을 다시 고르는 중이에요. "
    change = " 예약을 다시 잡기로 했어요." if rescheduled else "이 취소됐어요."
    return f"{consultation_booking_body(start, end, mode)}{change} {again if rescheduled else ''}이유: {reason}"


REJECTION_REASON_LABELS = {
    "wrong_fact": "사실이 틀림", "tone": "말투", "missing_info": "근거·정보 부족",
    "privacy": "개인정보", "policy": "원 방침과 다름", "slot_unavailable": "상담 시간 안 됨",
    "room_unavailable": "상담실 없음", "other": "기타",
}


def rejection_body(reason_code, reason_text):
    label = REJECTION_REASON_LABELS.get(reason_code, "기타")
    return f"{label} · {reason_text}" if reason_text else label


# 선: 권한 밖 고정 안내. 권한 밖인지·어떤 종류인지는 감독 AI가 정하고, 문장은 승인 없이 나가는 예외라 고정해 둬요.
OUT_OF_SCOPE_MESSAGES = {
    "payment": "유치온에서는 원비 결제를 하지 않아요. 원비는 원에서 안내한 기존 방법으로 문의해 주세요.",
    "others_privacy": "다른 가정의 연락처 같은 개인정보는 알려 드릴 수 없어요.",
    "other_family": "다른 가정의 요청이나 내용은 볼 수 없어요. 우리 아이 일이라면 다시 적어 주세요.",
    "other_teacher": "상담은 담임 선생님과 잡을 수 있어요.",
    "harmful_request": "아이 돌봄과 관계없는 위험하거나 해로운 요청은 도와드릴 수 없어요.",
}


CARE_REQUEST_TYPES = ("medication", "pickup")
CARE_CANDIDATE_KEEP_DAYS = 14  # 보호자가 확인하지 않은 돌봄 후보만 이 기간 뒤에 버려요.
CARE_NOTE_CATEGORIES = ("투약", "알레르기", "귀가", "건강")
# 알림장 초안 재료는 투약·귀가만이에요. 문의·상담·민원은 답이 있어야 끝나서 받은함에서만 다뤄요.
NOTE_REQUEST_TYPES = CARE_REQUEST_TYPES
LATE_NOTE_REQUEST_NOTICE = "초안 뒤에 보호자 요청이 왔어요. 아이 알림장을 확인해 주세요."
MEDICATION_FIELDS = ("medication_name", "medication_dose", "medication_time")
UNREGISTERED_PICKUP_CHECK = "미등록 인계자 확인"
PICKUP_CHECK_LABELS = {
    "guardian_call": "보호자 전화 확인",
    "guardian_direct": "보호자 직접 확인",
    "id_checked": "오신 분 신분 확인",
    "both": "보호자·신분 모두 확인",
}


def unregistered_pickup_notice_body(method=None):
    """미등록 인계자 원장 알림 본문. 확인 방법이 있으면 고정 문구 뒤에 짧게 붙여요."""
    label = PICKUP_CHECK_LABELS.get(method)
    return f"{UNREGISTERED_PICKUP_CHECK} · {label}" if label else UNREGISTERED_PICKUP_CHECK
CARE_MESSAGE_NOTICE = "보호자가 내용을 추가했어요. 다시 확인해 주세요."
CARE_UPDATED_NOTICE = "보호자가 입력을 수정했어요. 다시 확인해 주세요."
REJECTION_RULE_THRESHOLD = 3
REJECTION_RULE_WINDOW_DAYS = 90  # 최근 90일 안의 같은 이유 거절만 규칙 제안 셈에 넣어요(오래된 거절은 흐려짐)
TONE_LIMIT = 12
TONE_READ_LIMIT = 8
MEMORY_DIALOGUE_MAX_CHARS = 4000  # API의 글 한 건 2,000자: 최신 약 두 건을 모델에 전달해요.
ACTIVE_RULE_READ_LIMIT = len(REJECTION_REASON_LABELS)
MEMORY_REPLACEMENT_READ_LIMIT = 10
TONE_MAX_LENGTH = 80
SAVED_ANSWER_MIN_SIMILARITY = 0.80
SAVED_ANSWER_MIN_FIT = 0.4

RULE_TEXT_MAX_LENGTH = 80

# [제안] T54 사진 업로드 제한이에요.
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_AUDIO_BYTES = 25 * 1024 * 1024
CHILD_RECORD_KEEP_DAYS = 365  # 퇴소한 아이의 원 기록은 퇴소 1년 뒤 지워요
CONSULTATION_DRAFT_KEEP_DAYS = 7  # 확정하지 않은 상담 음성·받아쓴 글·초안은 올린 지 7일 뒤 지워요
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_DOCUMENT_IMAGE_PAGES = 12
MAX_DISPLAY_TITLE = 60  # 자료 공통 제목(documents.display_title)
DOCUMENT_SIZE_MESSAGE = "자료 파일은 2MiB 이하여야 해요."
MAX_PHOTOS = 10
MAX_CLASS_PHOTOS = 20
MAX_POST_BYTES = MAX_PHOTOS * MAX_PHOTO_BYTES + 1024 * 1024
