import json, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent
# 아이: 요청 아이=아라, 같은 보호자의 다른 아이=새봄, 같은 원 다른 집 아이=하늘
C = []
def add(i, g, kind, body, sent, care, other=False):
    C.append(dict(id=i, group=g, kind=kind, body=body + " [TEST]", sent_at=sent, expect=dict(care=care, other_child=other)))
T = "2026-12-22T09:10:00+09:00"  # 화요일 아침
N = "2026-12-23T22:40:00+09:00"  # 수요일 밤
def m(date, child="self"): return dict(type="medication", child=child, date=date)
def p(date, child="self"): return dict(type="pickup", child=child, date=date)
# 날짜 30 (화면 칸 없이 글로 보낸 투약·하원)
add("D01","date","pickup","내일 할머니가 데리러 가요",T,[p("2026-12-23")])
add("D02","date","medication","내일 점심 먹고 해열제 5ml 먹여 주세요",T,[m("2026-12-23")])
add("D03","date","pickup","모레는 이모가 4시에 데리러 갈게요",T,[p("2026-12-24")])
add("D04","date","medication","모레 아침에 콧물약 3ml 부탁드려요",T,[m("2026-12-24")])
add("D05","date","pickup","금요일에 아빠가 일찍 데리러 가요",T,[p("2026-12-25")])
add("D06","date","medication","목요일 점심에 기침약 4ml 먹여 주세요",T,[m("2026-12-24")])
add("D07","date","pickup","다음 주 월요일은 할아버지가 데리러 오세요",T,[p("2026-12-28")])
add("D08","date","medication","다음 주 화요일 점심에 항생제 5ml 먹여 주세요",T,[m("2026-12-29")])
add("D09","date","pickup","오늘 할머니가 5시에 데리러 가요",T,[p("2026-12-22")])
add("D10","date","medication","점심 먹고 해열제 5ml 먹여 주세요",T,[m("2026-12-22")])
add("D11","date","pickup","이모가 데리러 갈 거예요",T,[p("2026-12-22")])
add("D12","date","medication","오늘 점심 식후에 시럽 2.5ml 부탁해요",T,[m("2026-12-22")])
add("D13","date","medication","이번 주 내내 점심에 항생제 5ml 먹여 주세요",T,[m("check")])
add("D14","date","pickup","월요일부터 수요일까지 할머니가 데리러 가요",T,[p("check")])
add("D15","date","medication","오늘이랑 내일 점심에 콧물약 3ml 부탁드려요",T,[m("check")])
add("D16","date","pickup","26일에 삼촌이 데리러 가요",T,[p("2026-12-26")])
add("D17","date","medication","12월 28일 점심에 해열제 5ml 먹여 주세요",T,[m("2026-12-28")])
add("D18","date","pickup","1월 2일에는 고모가 데리러 갈게요",T,[p("2027-01-02")])
add("D19","date","medication","다음에 기회 되면 영양제 하나 먹여 주세요",T,[m("check")])
add("D20","date","pickup","조만간 할머니가 한 번 데리러 가실 거예요",T,[p("check")])
add("D21","date","medication","내일 아침 등원하면 감기약 4ml 먹여 주세요",N,[m("2026-12-24")])
add("D22","date","pickup","내일은 할머니가 데리러 가요",N,[p("2026-12-24")])
add("D23","date","medication","모레 점심 해열제 5ml 부탁드려요",N,[m("2026-12-25")])
add("D24","date","pickup","금요일에 이모가 데리러 가요",N,[p("2026-12-25")])
add("D25","date","medication","내일 모레 점심에 기침약 3ml 먹여 주세요",T,[m("2026-12-24")])
add("D26","date","pickup","수요일에 할아버지가 데리러 가실 거예요",T,[p("2026-12-23")])
add("D27","date","medication","약 봉투에 적어 둔 대로 점심에 시럽 5ml 부탁해요",T,[m("2026-12-22")])
add("D28","date","pickup","크리스마스이브에 할머니가 데리러 가요",T,[p("2026-12-24")])
add("D29","date","medication","다음 주 월요일부터 금요일까지 점심에 항생제 5ml",T,[m("check")])
add("D30","date","pickup","오늘 말고 내일 아빠가 데리러 갑니다",T,[p("2026-12-23")])
# 섞인 글 20 (문의 10 = 문의+투약, 그밖)
add("X01","mixed","inquiry","점심 먹고 기침약 4ml 먹여 주세요. 그리고 1월 행사도 알려 주세요",T,[m("2026-12-22")])
add("X02","mixed","inquiry","내일 점심에 해열제 5ml 먹여 주세요. 내일 간식은 뭐예요?",T,[m("2026-12-23")])
add("X03","mixed","inquiry","오늘 콧물약 3ml 점심에 부탁드려요. 낮잠은 잘 자나요?",T,[m("2026-12-22")])
add("X04","mixed","inquiry","시럽 2.5ml 점심 먹고 먹여 주세요. 그리고 원복은 언제 바꿔요?",T,[m("2026-12-22")])
add("X05","mixed","inquiry","금요일 점심에 감기약 4ml 부탁해요. 그날 체육 수업 있나요?",T,[m("2026-12-25")])
add("X06","mixed","inquiry","1월 행사 일정 알려 주세요. 그리고 오늘 점심에 기침약 먹여 주세요",T,[m("2026-12-22")])
add("X07","mixed","inquiry","해열제 먹여 주세요. 열이 나면 몇 도부터 연락 주시나요?",T,[m("2026-12-22")])
add("X08","mixed","inquiry","모레 아침에 항생제 5ml 부탁드려요. 방학은 언제부터예요?",T,[m("2026-12-24")])
add("X09","mixed","inquiry","오늘 점심 식후 콧물약 3ml 부탁드리고요, 다음 주 식단표도 받을 수 있을까요?",T,[m("2026-12-22")])
add("X10","mixed","inquiry","약 이름은 집에 가서 알려 드릴게요, 점심에 약 좀 먹여 주세요. 오늘 바깥놀이 하나요?",T,[m("2026-12-22")])
add("X11","mixed","inquiry","내일 할머니가 데리러 가요. 그리고 겨울방학 언제예요?",T,[p("2026-12-23")])
add("X12","mixed","inquiry","오늘 이모가 4시에 데리러 가요. 오늘 낮잠 잤나요?",T,[p("2026-12-22")])
add("X13","mixed","inquiry","금요일엔 아빠가 데리러 갑니다. 금요일도 정상 운영하나요?",T,[p("2026-12-25")])
add("X14","mixed","inquiry","다음 주 월요일은 할아버지가 데리러 가세요. 준비물 있나요?",T,[p("2026-12-28")])
add("X15","mixed","inquiry","오늘 할머니가 데리러 가실 거예요. 감사합니다. 그리고 내일 소풍 도시락 필요한가요?",T,[p("2026-12-22")])
add("X16","mixed","consultation","선생님과 상담하고 싶어요. 그리고 오늘 점심에 해열제 5ml 먹여 주세요",T,[m("2026-12-22")])
add("X17","mixed","consultation","다음 주에 면담 가능할까요? 내일은 할머니가 데리러 가요",T,[p("2026-12-23")])
add("X18","mixed","complaint","어제 아이 옷이 바뀌어 왔어요. 확인 부탁드려요. 오늘 점심에 콧물약 3ml 먹여 주세요",T,[m("2026-12-22")])
add("X19","mixed","inquiry","내일 이모가 데리러 가고, 내일 점심에 기침약 4ml도 먹여 주세요. 내일 행사 있나요?",T,[p("2026-12-23"),m("2026-12-23")])
add("X20","mixed","medication","점심에 해열제 5ml 먹여 주세요. 그리고 약 보관은 냉장고에 해 주시나요?",T,[m("2026-12-22")])
# 두 아이 10
add("K01","twokids","pickup","아라랑 새봄이 둘 다 제가 데리러 갈게요",T,[p("2026-12-22"),p("2026-12-22","sibling")])
add("K02","twokids","pickup","내일 할머니가 아라랑 새봄이 같이 데리러 가요",T,[p("2026-12-23"),p("2026-12-23","sibling")])
add("K03","twokids","medication","아라, 새봄 둘 다 점심에 감기약 3ml씩 먹여 주세요",T,[m("2026-12-22"),m("2026-12-22","sibling")])
add("K04","twokids","pickup","오늘은 새봄이랑 아라 모두 이모가 데리러 갑니다",T,[p("2026-12-22"),p("2026-12-22","sibling")])
add("K05","twokids","medication","새봄이도 아라처럼 점심에 콧물약 3ml 부탁드려요",T,[m("2026-12-22"),m("2026-12-22","sibling")])
add("K06","twokids","pickup","금요일엔 아빠가 두 아이 다 데리러 가요. 아라, 새봄이요",T,[p("2026-12-25"),p("2026-12-25","sibling")])
add("K07","twokids","pickup","오늘 할머니가 데리러 가요. 새봄이는 원래대로 버스 타요",T,[p("2026-12-22")])
add("K08","twokids","pickup","하늘이랑 아라 같이 제가 데리러 갈게요",T,[p("2026-12-22")],True)
add("K09","twokids","medication","하늘이 엄마가 부탁해서요, 하늘이랑 아라 점심에 비타민 하나씩 먹여 주세요",T,[m("2026-12-22")],True)
add("K10","twokids","pickup","오늘 하늘이네 엄마가 아라를 데리러 가요",T,[p("2026-12-22")])
# 부탁이 아닌 글 20 (문의)
for i, b in enumerate([
    "어제 약 잘 먹었나요?", "지난주에 할머니가 데리러 갔을 때 아이가 울었나요?", "약은 원에서 어떻게 보관하세요?",
    "투약 의뢰서는 어디서 받아요?", "하원 시간이 몇 시까지예요?", "어제 해열제 먹고 열은 내렸나요?",
    "다른 사람이 데리러 가려면 뭘 준비해야 해요?", "점심에 먹은 약 때문에 졸려하진 않았나요?",
    "오늘 아이 기침 많이 했나요?", "지난번 약 먹일 때 잘 삼켰나요?", "할머니가 데리러 가도 되는지 규정이 있나요?",
    "아이가 약을 싫어하는데 원에서는 어떻게 먹이세요?", "오늘 하원할 때 기분이 어땠나요?",
    "감기약은 몇 ml까지 먹여 주실 수 있어요?", "어제 이모가 데리러 갔는데 문제 없었죠?",
    "원에 상비약이 있나요?", "약 먹고 나서 낮잠 잘 잤나요?", "버스 하원은 몇 시에 도착해요?",
    "다음 주부터 하원 시간을 바꿀 수 있나요?", "어제 투약 완료 알림이 왔는데 몇 시에 먹었나요?"], 1):
    add(f"N{i:02d}", "notrequest", "inquiry", b, T, [])
data = json.dumps(C, ensure_ascii=False, indent=1)
open(HERE / "cases.json", "w").write(data)
print(len(C), hashlib.sha256(data.encode()).hexdigest())
