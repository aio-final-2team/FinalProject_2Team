"""모의 API의 데모 데이터(계약표 부록 A, API 설계 문서 부록 A).

출처 PR #262 roster_c4.json(가상): 별빛반 18명의 이름과 순서를 옮겼다.
출처 PR #269 guardian_requests.json(가상): 요청 20개와 해당 아이의 보호자를 옮겼다.

고정 UUID 규칙: 00000000-0000-4000-8000-0000000XXXXX
  0001 기관 · 01xx 반 · 02xx 교사 · 03xx 원장 · 04xx 학부모 · 05xx 아이 · 06xx 상담실
  07xx 요청 · 08xx 카드 · 09xx 상담 예약 · 0axx 알림장 입력 · 0bxx 문서 · 0cxx 알림장 · 0dxx 개인 규칙
로그인 비밀번호는 모의 API 전용 값이다. 실제 계정·원아 정보는 넣지 않는다.
"""

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from uuid import UUID


def demo_id(suffix: str) -> UUID:
    return UUID("00000000-0000-4000-8000-" + suffix.rjust(12, "0"))


DEMO_PASSWORD = "demo1234"
DISMISSAL_TIMES = (time(14), time(18), time(19))  # PL-HOURS: 교육과정·방과후·저녁 돌봄

ORG = demo_id("1")                       # KG-DEMO-01 가상 햇살유치원
CLASS_STAR = demo_id("101")              # CL-DEMO-01 만 4세 별빛반
CLASS_SUN = demo_id("102")               # CL-DEMO-02 만 5세 햇님반
TEACHER = demo_id("201")                 # T-DEMO-01 우리 반 담임
TEACHER_OTHER = demo_id("202")           # T-DEMO-02 다른 반 교사
TEACHER_AIDE = demo_id("203")            # 맡은 반이 없는 보조 교사(재배정 시험용)
DIRECTOR = demo_id("301")                # D-DEMO-01 원장
PARENT = demo_id("401")                  # P-DEMO-01 우리 아이 학부모
PARENT_OTHER = demo_id("402")            # P-DEMO-02 다른 아이 학부모
CHILD = demo_id("501")                   # C-DEMO-01 우리 아이
CHILD_OTHER = demo_id("502")             # C-DEMO-02 다른 아이
ROOM = demo_id("601")                    # RM-DEMO-01 상담실
NEIGHBORHOOD_ORG, NEIGHBORHOOD_CLASS, NEIGHBORHOOD_PARENT, NEIGHBORHOOD_CHILD = (
    demo_id(suffix) for suffix in ("2", "103", "403", "504"))
NEIGHBORHOOD_REGION = "가상동네"
NEIGHBORHOOD_NAME = "가상 새싹유치원"
NEIGHBORHOOD_USER = {"id": NEIGHBORHOOD_PARENT, "role": "parent", "login_id": "neighbor01",
                     "display_name": "새싹 보호자"}


# 선생님·원장이 확인한 원 일정 시드(별빛반 기준 2026-12~2027-02): (출처 자료 제목, 일정 이름, 시작, 끝, 원 쉬는 날)
DEMO_EVENTS = (
    ("12월 월간 일정", "소방 대피 훈련", date(2026, 12, 4), None, False),
    ("2027학년도 재원 신청·신입 입학 설명회 안내", "신입 입학 설명회", date(2026, 12, 5), None, False),
    ("2027학년도 재원 신청·신입 입학 설명회 안내", "재원 신청", date(2026, 12, 7), date(2026, 12, 11), False),
    ("12월 현장체험학습 안내 (만 4세반)", "별빛반 현장체험학습", date(2026, 12, 10), None, False),
    ("12월 월간 일정", "재롱잔치 총연습", date(2026, 12, 11), None, False),
    ("12월 재롱잔치 초대장", "재롱잔치", date(2026, 12, 18), None, False),
    ("크리스마스 행사 안내", "크리스마스 선물 제출 마감", date(2026, 12, 18), None, False),
    ("12월 가정통신문 — 행사 일정·휴원일·재원 신청", "12월 생일잔치", date(2026, 12, 22), None, False),
    ("크리스마스 행사 안내", "크리스마스 행사", date(2026, 12, 23), None, False),
    ("겨울방학 안내", "겨울방학", date(2026, 12, 24), date(2027, 1, 3), True),
    ("12월 가정통신문 — 행사 일정·휴원일·재원 신청", "성탄절 휴원", date(2026, 12, 25), None, True),
    ("1월 가정통신문 — 개학·행사·연말정산 서류", "신정 휴원", date(2027, 1, 1), None, True),
    ("겨울방학 안내", "개학", date(2027, 1, 4), None, False),
    ("2027년 1~2월 일정(예정)", "겨울 놀이 한마당", date(2027, 1, 15), None, False),
    ("1월 가정통신문 — 개학·행사·연말정산 서류", "교육비 납입증명서 신청 시작", date(2027, 1, 15), None, False),
    ("1월 가정통신문 — 개학·행사·연말정산 서류", "생일잔치", date(2027, 1, 29), None, False),
    ("1월 가정통신문 — 개학·행사·연말정산 서류", "반 편성 발표", date(2027, 2, 19), None, False),
    ("2학기 학사 일정표", "수료식·졸업식", date(2027, 2, 26), None, False),
)


def demo_busy_blocks(on=None):
    """고정 날짜 평가 시간표는 보존하고, 시드 기준일부터 14일의 수업·당번을 채워요."""
    from app.core.schedule import KST

    from app.core.schedule import school_day

    on = on or datetime.now(KST).date()
    closed = [(start, end) for *_, start, end, shut in DEMO_EVENTS if shut]
    for offset in range(14):
        day = on + timedelta(days=offset)
        if not school_day(day, closed):
            continue
        for teacher in (TEACHER, TEACHER_OTHER):
            for start, end, kind in ((time(9, 30), time(12), "class"), (time(13), time(14), "duty")):
                yield {"org_id": ORG, "user_id": teacher, "kind": kind,
                       "period": {"start": datetime.combine(day, start, KST), "end": datetime.combine(day, end, KST)}}

CLASSROOMS = [
    {"id": CLASS_STAR, "name": "만 4세 별빛반"},
    {"id": CLASS_SUN, "name": "만 5세 햇님반"},
]

USERS = [
    {"id": TEACHER, "role": "teacher", "login_id": "teacher01", "display_name": "별빛반 선생님"},
    {"id": TEACHER_OTHER, "role": "teacher", "login_id": "teacher02", "display_name": "햇님반 선생님"},
    {"id": TEACHER_AIDE, "role": "teacher", "login_id": "teacher03", "display_name": "보조 선생님"},
    {"id": DIRECTOR, "role": "director", "login_id": "director01", "display_name": "원장님"},
    {"id": PARENT, "role": "parent", "login_id": "parent01", "display_name": "하늘이 보호자"},
    {"id": PARENT_OTHER, "role": "parent", "login_id": "parent02", "display_name": "바다 보호자"},
]

# 담임 배정(classroom_staff). valid_from·valid_to가 비면 기간 제한 없음
CLASSROOM_STAFF = [
    {"classroom_id": CLASS_STAR, "user_id": TEACHER, "valid_from": None, "valid_to": None},
    {"classroom_id": CLASS_SUN, "user_id": TEACHER_OTHER, "valid_from": None, "valid_to": None},
]

CHILDREN = [
    {"id": CHILD, "classroom_id": CLASS_STAR, "display_name": "하늘", "guardian_ids": [PARENT]},
    {"id": CHILD_OTHER, "classroom_id": CLASS_SUN, "display_name": "바다", "guardian_ids": [PARENT_OTHER]},
]

ROOMS = [{"id": ROOM, "name": "상담실"}]

REQUEST_CONSULT = demo_id("701")
REQUEST_COMPLAINT = demo_id("702")
CARD_CONSULT = demo_id("801")
CARD_COMPLAINT = demo_id("802")
MENU = demo_id("b01")
NOTICE = demo_id("b02")
OLD_NOTICE = demo_id("b03")
RULE = demo_id("d01")
REQUEST_COUGH = demo_id("708")
REQUEST_PICKUP = demo_id("70a")

# 같은 반 두 아이의 일괄 발송과 학부모별 조회 범위를 함께 시연한다.
CHILDREN.append({"id": demo_id("503"), "classroom_id": CLASS_STAR, "display_name": "노을", "guardian_ids": [PARENT_OTHER]})

for number, name in enumerate(("가온", "나래", "다온", "라온", "마루", "별하", "새봄", "아라", "여름",
                               "윤슬", "이든", "지아", "지안", "채온", "하람", "한결", "해든", "로아"), start=1):
    CHILDREN.append({"id": demo_id(f"54{number:02d}"), "classroom_id": CLASS_STAR,
                     "display_name": name, "guardian_ids": []})

DEMO_REQUESTS = [
    ("701", "consultation", "아이 친구 관계 상담", "needs_info"),
    ("702", "complaint", "등원 버스가 늦었어요", "awaiting_review"),
    ("703", "complaint", "아이 안전을 확인해 주세요", "escalated"),
    ("704", "complaint", "급식 관련 판단 필요 민원", "escalated"),
    ("705", "complaint", "원비 설명을 부탁드려요", "on_hold"),
    ("706", "inquiry", "지난 행사 안내를 확인했어요", "completed"),
    ("707", "inquiry", "새 행사 일정이 궁금해요", "classified"),
]

# 알림장에 보호자 요청을 반영하거나 누락 확인을 띄우는 가상 사례 두 개예요.
DEMO_NOTE_REQUESTS = [
    {"id": REQUEST_COUGH, "child_id": CHILD, "requester_id": PARENT,
     "type": "inquiry", "body": "기침해요"},
    {"id": REQUEST_PICKUP, "child_id": demo_id("503"), "requester_id": PARENT_OTHER,
     "type": "pickup", "body": "오늘 할머니가 데리러 가요"},
]

# 출처 PR #269 guardian_requests.json(가상), develop 8d77964. 요청 원문·접수 시각을 유지해요.
GUARDIAN_REQUEST_DATA = [
    (1, 12, "mother", "medication",
     "점심 먹고 약 먹여 주세요. 투약의뢰서 가방에 넣었어요.", "2026-11-18T08:20:00+09:00"),
    (2, 12, "mother", "medication",
     "약은 오늘까지만 먹여 주세요. 감사합니다.", "2026-11-20T08:15:00+09:00"),
    (3, 6, "father", "medication",
     "어제 다친 무릎에 연고 한 번 발라 주세요. 가방 앞주머니에 있어요.", "2026-11-17T08:30:00+09:00"),
    (4, 15, "mother", "medication",
     "콧물약 점심 먹고 먹여 주세요.", "2026-11-18T08:40:00+09:00"),
    (5, 18, "father", "medication",
     "점심 먹고 시럽 2.5ml 먹여 주세요. 투약의뢰서 냈어요.", "2026-11-19T08:10:00+09:00"),
    (6, 1, "mother", "pickup",
     "오늘은 할머니가 4시에 데리러 가요.", "2026-11-16T08:25:00+09:00"),
    (7, 5, "mother", "pickup",
     "병원 예약이 있어서 2시에 일찍 데리러 갈게요.", "2026-11-17T08:05:00+09:00"),
    (8, 9, "father", "pickup",
     "오늘은 아빠 대신 이모가 데리러 가요. 이모 연락처는 앱에 적어 뒀어요.", "2026-11-18T08:35:00+09:00"),
    (9, 11, "mother", "pickup",
     "오늘은 차량 말고 엄마가 직접 데리러 가요.", "2026-11-19T08:20:00+09:00"),
    (10, 16, "mother", "pickup",
     "오늘 할머니가 5시에 데리러 가요.", "2026-11-20T08:30:00+09:00"),
    (11, 14, "mother", "pickup",
     "내일은 할머니가 데리러 가요.", "2026-11-19T08:10:00+09:00"),
    (12, 4, "father", "pickup",
     "오늘 3시에 일찍 데리러 가요.", "2026-11-18T08:15:00+09:00"),
    (13, 4, "father", "inquiry",
     "콧물이 조금 나요. 바깥놀이 때 잘 봐 주세요.", "2026-11-18T08:16:00+09:00"),
    (14, 7, "mother", "inquiry",
     "요즘 기침을 조금 해요. 낮잠 때 잘 봐 주세요.", "2026-11-16T08:40:00+09:00"),
    (15, 2, "mother", "inquiry",
     "어제 밥 잘 먹었나요?", "2026-11-17T08:30:00+09:00"),
    (16, 15, "father", "inquiry",
     "내일 준비물 있나요?", "2026-11-19T08:45:00+09:00"),
    (17, 11, "mother", "inquiry",
     "아침을 못 먹고 갔어요. 점심은 많이 먹었는지 알려 주세요.", "2026-11-18T08:05:00+09:00"),
    (18, 13, "mother", "inquiry",
     "지아랑 다퉜다고 들었는데 괜찮았나요?", "2026-11-17T08:50:00+09:00"),
    (19, 8, "mother", "inquiry",
     "이제 열은 안 나죠? 오늘 점심도 잘 먹었는지 궁금해요.", "2026-11-20T08:20:00+09:00"),
    (20, 10, "father", "inquiry",
     "요즘 친구랑 잘 지내나요?", "2026-11-19T08:35:00+09:00"),
]

# 한 아이당 44NN 계정 하나예요. C4-15는 GR-04(mother)·GR-16(father)가 달라
# 먼저 나온 mother를 유지해요. 두 요청의 본문·시각은 모두 그대로 보존해요.
GUARDIAN_RELATIONS = {}
for request_number, child_number, relation, request_type, body, created_at in GUARDIAN_REQUEST_DATA:
    child_id, guardian_id = demo_id(f"54{child_number:02d}"), demo_id(f"44{child_number:02d}")
    child = next(child for child in CHILDREN if child["id"] == child_id)
    if guardian_id not in child["guardian_ids"]:
        child["guardian_ids"].append(guardian_id)
        USERS.append({"id": guardian_id, "role": "parent", "login_id": f"parent-c4-{child_number:02d}",
                      "display_name": f"{child['display_name']} 보호자"})
        GUARDIAN_RELATIONS[(child_id, guardian_id)] = relation
    DEMO_NOTE_REQUESTS.append({
        "id": demo_id(f"72{request_number:02d}"), "child_id": child_id, "requester_id": guardian_id,
        "type": request_type, "body": body, "created_at": datetime.fromisoformat(created_at),
    })


# 가상 사진 sun/manifest.json의 H5-01~19 순서예요. 세 명은 보호자를 아직 연결하지 않았어요.
for number, name in enumerate(("도윤", "서아", "준호", "하린", "지훈", "유나", "시우", "리아", "건우", "예린",
                               "현우", "지유", "태오", "수아", "은호", "채원", "로운", "다인", "준서"), start=1):
    child_id, guardian_id = demo_id(f"55{number:02d}"), demo_id(f"45{number:02d}")
    guardians = [] if number in (7, 13, 18) else [guardian_id]
    CHILDREN.append({"id": child_id, "classroom_id": CLASS_SUN, "display_name": name, "guardian_ids": guardians})
    if guardians:
        USERS.append({"id": guardian_id, "role": "parent", "login_id": f"parent-c5-{number:02d}",
                      "display_name": f"{name} 보호자"})
        GUARDIAN_RELATIONS[(child_id, guardian_id)] = "father" if number % 3 == 0 else "mother"

# 가상 생년월일은 두 저장소와 QA 복제에서 같은 값을 써요.
for number, child in enumerate(CHILDREN):
    child["birth_date"] = date(2021 if child["classroom_id"] == CLASS_SUN else 2022, number % 12 + 1, number % 28 + 1)

DEMO_DOCUMENTS = [
    (MENU, "가상 식단표", "menu", "active", "점심: 카레라이스, 채소와 과일"),
    (NOTICE, "가상 행사 안내", "notice", "active", "행사는 별빛반과 햇님반이 함께 참여해요."),
    (OLD_NOTICE, "가상 행사 안내 옛 판", "notice", "superseded", "지난 행사 안내입니다."),
]

# [제안] T54 가상 사진. 반·원 글 두 개씩, 가상 아이 JPEG 다섯 장이에요.
FEED_POSTS = [
    {"id": demo_id("e01"), "lane": "class", "classroom_id": CLASS_STAR, "author_id": PARENT,
     "body": "함께 블록 놀이를 했어요."},
    {"id": demo_id("e02"), "lane": "class", "classroom_id": CLASS_STAR, "author_id": PARENT_OTHER,
     "body": "가상 소풍 사진을 나눠요."},
    {"id": demo_id("e03"), "lane": "org", "classroom_id": None, "author_id": TEACHER,
     "body": "우리 원 가상 행사예요."},
    {"id": demo_id("e04"), "lane": "org", "classroom_id": None, "author_id": PARENT_OTHER,
     "body": "가상 전시를 구경해요."},
    {"id": demo_id("e05"), "lane": "org", "classroom_id": None, "author_id": PARENT,
     "body": "가상동네 산책길을 나눠요.", "share_neighborhood": True},
]
NEIGHBORHOOD_POSTS = [
    {"id": demo_id(suffix), "lane": "org", "classroom_id": None, "author_id": NEIGHBORHOOD_PARENT,
     "body": body, "share_neighborhood": True}
    for suffix, body in (("e06", "가상동네 도서관에서 책을 읽어요."), ("e07", "가상동네 공원을 소개해요."))]
FEED_PHOTOS = [
    (demo_id("f01"), demo_id("e01"), [demo_id("503")]),
    (demo_id("f02"), demo_id("e02"), [CHILD]),
    (demo_id("f03"), demo_id("e03"), [demo_id("5401")]),
    (demo_id("f04"), demo_id("e03"), [CHILD, demo_id("503")]),
    (demo_id("f05"), demo_id("e04"), []),
]
FEED_CREATED_AT = datetime.fromisoformat("2026-11-21T09:00:00+09:00")


def fixtures_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        fixtures = parent / "data/fixtures/kg-demo-01"
        if fixtures.is_dir():
            return fixtures
    raise FileNotFoundError("data/fixtures/kg-demo-01")


def feed_photo(photo_id) -> bytes:
    return (fixtures_dir() / "feed_photos" / f"{str(photo_id)[-3:]}.jpg").read_bytes()


def profile_photo(child_id) -> Path | None:
    """가상 아이 프로필 사진(정면 얼굴, AI로 만든 가상 사진). 없는 아이는 None이에요."""
    path = fixtures_dir() / "profile_photos" / f"{child_id}.jpg"
    return path if path.is_file() else None


def meal_photos() -> list[dict]:
    """우리 원 식단표 점심으로 만든 급식 참고 사진 목록이에요(날짜·주메뉴·파일)."""
    folder = fixtures_dir() / "meal_photos"
    return [{**row, "path": folder / row["file"]} for row in json.loads((folder / "meal_photos.json").read_text())]


def feed_png():
    """실제 인물 대신 코드로 만든 2×2 단색 PNG예요."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x70\xb0\x90" * 2) * 2)) + chunk(b"IEND", b""))

# PL-BUS와 별개인 시연 전용 노선이에요. 실제 장소·좌표가 아니에요.
BUS_ROUTE = demo_id("e01")
BUS_STOPS = [{"id": demo_id(f"e1{i}"), "stop_order": i + 1, "name": name + "(가상)",
              "latitude": 37.5 + i * 0.004, "longitude": 127.0 + i * 0.002}
             for i, name in enumerate(("가상 정문", "가상 공원", "가상 회관", "가상 놀이터", "가상 광장", "가상 원"))]
BUS_ASSIGNMENTS = {(CHILD, direction): BUS_STOPS[3]["id"] for direction in ("inbound", "outbound")}
BUS_ASSIGNMENTS.update({(CHILD_OTHER, d): BUS_STOPS[4]["id"] for d in ("inbound", "outbound")})
# 바다와 같은 보호자의 다른 반 아이도 같은 원 버스를 타요(반이 달라도 원 버스 하나).
BUS_ASSIGNMENTS.update({(demo_id("503"), d): BUS_STOPS[2]["id"] for d in ("inbound", "outbound")})
# 평일 등원·하원 시간표예요. 시각은 같은 노선의 지난 운행 기록(db/seeds/history.py seed_bus의 08:20·16:50)을 따랐고,
# 함께 타는 선생님도 그 기록과 같은 보조 교사예요.
BUS_SCHEDULES = [{"id": demo_id(f"e2{i}"), "route_id": BUS_ROUTE, "direction": direction, "weekdays": [1, 2, 3, 4, 5],
                  "depart_at": clock, "teacher_id": TEACHER_AIDE}
                 for i, (direction, clock) in enumerate((("inbound", "08:20"), ("outbound", "16:50")))]
