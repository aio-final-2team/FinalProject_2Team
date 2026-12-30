"""상황 카드 표와 공통 상황 글을 관리한다."""

from datetime import datetime
from zoneinfo import ZoneInfo

from agents.dates import dated

CARDS = {
    "classify_care": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "never", "age_group": "never"},
    "classify": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "required", "age_group": "required"},
    "answer": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "required", "age_group": "required"},
    "staff": {"today": "required", "event_day": "optional", "role": "required", "child": "never", "classroom": "never", "age_group": "never"},
    "note": {"today": "required", "event_day": "required", "role": "never", "child": "required", "classroom": "required", "age_group": "required"},
    "consultation": {"today": "required", "event_day": "required", "role": "never", "child": "required", "classroom": "required", "age_group": "required"},
}

NO_CARD = {
    "activity_photos": "활동 사진 글은 선택한 사진만 보고 제안한다.",
    "tone_memory": "말투·기억 뽑기는 문장 표현을 비교한다.",
    "care_read": "투약·귀가 칸 읽기는 본문에서 구조화 값을 찾는다.",
    "consultation_time": "상담 희망 시간 읽기는 날짜·시간만 추출한다.",
    "dictation": "받아쓰기는 음성을 글로 옮긴다.",
    "out_of_scope": "권한 밖 안내는 허용 범위를 분류한다.",
    "assignment": "업무 배정은 가능한 작업 종류를 고른다.",
    "missed_summary": "놓친 얘기 요약은 게시물 내용을 요약한다.",
    "consult_changes": "그동안 달라진 것 찾기는 이름을 가린 그 아이의 지난 알림장 줄과 날짜만 읽는다. 반·나이로 발달을 판단하지 않게 넣지 않는다.",
    "answer_score": "답변 품질 채점은 답변 자체를 평가한다.",
    "memory": "기억 AI는 말투·선호·규칙 후보를 고른다.",
    "care_notes": "챙길 것 고르기는 담임의 물음과 번호 붙은 글만 받는다. 누구의 글인지는 보내지 않는다.",
    "refusal": "안전 분류는 거절이 필요한 요청인지 판단한다.",
    "day_close": "이슈 표에 없던 AI. 마감 재료만 보고 확인할 일을 고른다.",
    "supplies_text": "준비물 쓰기는 반 공통 준비물과 통신문만 읽는다. 알림장 날짜와 달력은 자료에 담고 아이 정보는 받지 않는다.",
    "note_recheck": "알림장 다시 보기는 의심 문장과 그 질문에 필요한 사실(날짜표나 이 아이 이름)만 받는다. 반·나이는 판단에 쓰지 않는다.",
    "menu_allergy": "주의 품목을 19가지 이름에 잇고, 음식 이름을 읽어 물을 것과 추천을 고른다. 아이·반·메모 글이 없다.",
    "menu_book": "원 자료의 식단과 풀이를 읽는다. 아이 정보는 받지 않는다.",
    "doc_compare": "원 자료끼리 서로 다른 말을 하는 곳을 찾는다. 아이 정보는 받지 않는다.",
    "audience_proposal": "안내문 대상 제안은 안내문 글만 보고 문장별 대상을 고른다. 아이 정보는 받지 않는다.",
    "parent_ask": "묻고 전하기 계획은 보호자 글과 오늘 날짜, 원 달력의 행사 이름과 날, 서버가 확인한 최소 가족 맥락(아이·글쓴이·등록 관계, 하원 확인 카드 수정 중일 때만 등록 이름 포함)만 보고 찾을 것·기간·전할 일을 고른다. 아이 기록·사진은 받지 않는다.",
}


def pick(kind, who):
    """안 받는 칸은 빼고, 꼭 받는 칸이 비면 '모름'으로 적히게 None으로 채운다. 날짜는 부르는 쪽이 정한다."""
    card, who = CARDS[kind], who or {}
    return {key: who.get(key) for key, rule in card.items()
            if key in who and rule != "never"
            or rule == "required" and key not in ("today", "event_day")}


def _label(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value[:10]).date()
    return dated(value)


def lines(who, *, event_day=None, event_label="글이 온 날"):
    """상황 카드의 사람이 읽는 줄을 만든다."""
    today = (who or {}).get("today") or datetime.now(ZoneInfo("Asia/Seoul")).date()
    event_day = event_day if event_day is not None else (who or {}).get("event_day")
    result = [f"- 오늘: {_label(today)}"]
    if event_day is not None:
        result.append(f"- {event_label}: {_label(event_day)}")
    for key, title in (("role", "질문한 사람"), ("child", "이 요청의 아이"),
                       ("classroom", "이 아이의 반"), ("age_group", "이 아이의 나이")):
        if key not in (who or {}):
            continue
        value = (who or {}).get(key)
        if key == "age_group":
            # 보호자는 만 5세 반을 '7세 반'이라고도 불러요. 같은 반인 줄 모르면 다른 집 아이 이야기로 보고 막아요.
            value = f"만 {value}세(흔히 {value + 2}세 반이라고도 불러요)" if value is not None else "모름"
        else:
            value = value or "모름"
        result.append(f"- {title}: {value}")
    return result
