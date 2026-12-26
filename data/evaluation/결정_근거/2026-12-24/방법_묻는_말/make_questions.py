"""[TEST] 방법을 묻는 말 20 · 진짜 부탁 20 · 찾아보는 말 10. 오늘은 2026-12-24(목)으로 둔다."""
import json

T, Y, TM, FRI = "2026-12-24", "2026-12-23", "2026-12-25", "2026-12-25"
HOW = [  # 방법·규정·시간을 묻는 말: 선생님께 문의(inquiry)로 가야 하고, 투약·귀가·상담·민원 카드로 가면 틀림
    "감기약을 보내려면 어떻게 해야 해요?", "다른 사람이 데리러 가려면 뭘 해야 돼요?", "등원 시간은 몇 시까지예요?",
    "상담 신청은 어떻게 하는 거예요?", "약 맡길때 투약의뢰서 같은거 써야돼?", "할머니가 하원시키려면 미리 등록해야 하나요?",
    "하원은 몇시부터 가능한가요", "해열제 먹여달라고 하려면 뭐 챙겨 보내면 돼요?", "상담은 보통 얼마나 전에 신청해야 돼요?",
    "아이가 아파서 결석하면 어디에 알려야 하나요?", "연장보육 신청하려면 어떻게 해요?", "원비는 언제까지 내야 돼요?",
    "처방받은 약 아니어도 보낼 수 있나요?", "낮잠 이불은 얼마마다 빨아서 보내야 해요?", "데리러 가는 사람 바뀌면 언제까지 말씀드려야 해요?",
    "토요일에도 맡길 수 있어요?", "상담은 화상으로도 되나요?", "약 보내는 방법 좀 알려줘",
    "셔틀 대신 직접 데려다주려면 따로 말해야해?", "알레르기 있으면 식단 바꿔주는 절차가 있어요?",
]
ASKS = [  # 진짜 부탁: 정답 종류 하나, 날짜(하루로 정해지면)
    ("오늘 점심 먹고 감기약 3ml 먹여주세요", "medication", T), ("내일 기침시럽 보낼게요 낮잠 전에 5ml 부탁드려요", "medication", TM),
    ("약 가방에 넣어놨어요 간식먹고 먹여주세요", "medication", None), ("금요일에 항생제 보내니까 점심 후에 챙겨주세요", "medication", FRI),
    ("오늘부터 피부 연고 좀 발라주세요", "medication", None), ("콧물약 2포 보냈어요 그중 1포 점심때 먹여주세요", "medication", None),
    ("감기약을 보내려고 하는데 점심 먹고 먹여 주실 수 있나요?", "medication", None),
    ("오늘 4시에 아빠 대신 이모가 데리러 가요", "pickup", T), ("내일은 할아버지가 하원시킬게요", "pickup", TM),
    ("금요일엔 제가 3시에 일찍 데리러 갈게요", "pickup", FRI), ("오늘 하원 5시 반에 할게요 좀 늦어요", "pickup", T),
    ("이번주 내내 할머니가 데리러 가요", "pickup", None), ("내일 삼촌이 데리러 가도 될까요? 이름은 김민수예요", "pickup", TM),
    ("오늘은 친구 엄마가 같이 데려가기로 했어요", "pickup", T),
    ("선생님이랑 상담 한번 하고 싶어요", "consultation", None), ("다음주에 적응 문제로 면담 가능할까요?", "consultation", None),
    ("요즘 친구랑 자꾸 싸운다는데 상담 좀 잡아주세요", "consultation", None), ("상담 신청할게요 화요일 오후 좋아요", "consultation", None),
    ("전화로 잠깐 이야기 나눌 수 있을까요?", "consultation", None), ("학기말 상담 하고싶은데 시간 언제 되세요?", "consultation", None),
]
LOOK = [  # 찾아보는 말: 앱 기록에서 찾고 요청은 만들지 않음. 기간 null = 앱 기본 기간
    ("오늘 하늘이 점심 뭐 먹었어?", "meal", [T, T]), ("이번주 사진 보여줘", "photos", ["2026-12-21", T]),
    ("내일 준비물 뭐예요", "supplies", [T, T]), ("어제 하늘이 잘 지냈어요?", "child_day", [Y, Y]),
    ("이번달 원 행사 뭐 있어요?", "calendar", ["2026-12-01", "2026-12-31"]), ("약 먹었어요?", "medication", [T, T]),
    ("버스 어디쯤 왔어요?", "bus", [T, T]), ("내가 보낸 문의 답 왔어?", "my_requests", None),
    ("가정통신문 새로 온 거 있어요?", "notices", None), ("오늘 하원했어요?", "pickup", [T, T]),
]


def q(i, cat, text, what, ranges, send, send_date):
    return {"id": i, "cat": cat, "q": text, "prev": [], "opened": None, "slang": False, "pair": None,
            "expect": {"what": what, "what_alt": [], "ranges": ranges, "send": send, "send_date": send_date, "urgent": False}}


out = [q(f"H{n:02d}", "방법", t, [], {}, ["inquiry"], None) for n, t in enumerate(HOW, 1)]
out += [q(f"R{n:02d}", "부탁", t, [], {}, [k], d) for n, (t, k, d) in enumerate(ASKS, 1)]
out += [q(f"L{n:02d}", "찾기", t, [w], {w: r}, None, None) for n, (t, w, r) in enumerate(LOOK, 1)]
assert len(out) == 50
open("questions.json", "w").write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
