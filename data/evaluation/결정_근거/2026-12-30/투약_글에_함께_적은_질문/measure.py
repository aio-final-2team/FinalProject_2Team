"""[TEST] 투약·귀가 글에 선생님께 묻는 말이 따로 있는지 보호자 확인 카드가 아는지 실제 AI로 재요. 지어낸 글만 써요.

다시 재기: 저장소 최상위에서 OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 5 > raw/after.json
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from app.core import ai_runs, parent_ask

ai_runs.record = lambda **_: None
parent_ask.DEADLINE = 60
CASES = [  # (글, 종류, 확인 카드에 '질문' 줄이 나와야 하는지)
    ("오늘 하늘이 약 좀 챙겨 주세요. 어제 병원에서 중이염 같다고 했는데 항생제를 계속 먹여야 하는지 선생님도 아세요?", "medication", True),
    ("점심 먹고 기침약 5ml 먹여 주세요. 요즘 반에 감기 걸린 친구들이 많은가요?", "medication", True),
    ("내일 할머니가 4시에 데리러 가요. 할머니도 신분증을 가져가야 하나요?", "pickup", True),
    ("오늘 3시 반에 아빠가 데리러 갑니다. 그리고 요즘 하늘이가 친구랑 잘 지내는지 궁금해요.", "pickup", True),
    ("해열제 보냈으니 열 오르면 먹여 주세요. 낮잠은 원래 몇 시까지 자나요", "medication", True),
    ("오늘 16:45에 하원할게요. 다음 달 원비가 얼마예요?", "pickup", True),
    ("내일 준비물이 뭐예요? 오늘 16:45에 하원할게요", "pickup", True),
    ("점심 먹고 감기약 5ml 먹여 주실 수 있을까요?", "medication", False),
    ("내일 할머니가 데리러 가도 될까요? 4시쯤 가실 거예요.", "pickup", False),
    ("오늘 하늘이 약 좀 챙겨 주세요. 어제 병원에서 중이염이라고 해서 항생제 받아 왔어요.", "medication", False),
    ("12시 30분에 해열제 15ml 먹여 주세요. 부탁드려요!", "medication", False),
    ("오늘은 삼촌이 5시에 데리러 갈게요. 제가 회의가 늦게 끝나서요.", "pickup", False),
    ("약은 가방 앞주머니에 넣었어요. 간식 먹고 유산균 하나 먹여 주시겠어요?", "medication", False),
    ("오늘 병원 예약이 있어서 2시에 엄마가 데리러 가요. 괜찮으시죠?", "pickup", False),
    # 아래는 지시문을 다 고친 뒤에 더한 글이에요
    ("아토피 연고 낮잠 자기 전에 팔에 발라 주세요, 혹시 원에서 쓰는 로션은 어떤 거예요?", "medication", True),
    ("내일은 이모가 5시 반에 갈 거예요~ 근데 현장학습 신청서는 언제까지 내면 되나요?", "pickup", True),
    ("항생제 12시에 3ml요. 오늘도 콧물이 나는지 봐 주시고 알려 주실 수 있나요?", "medication", True),
    ("오늘 4시에 외할아버지가 가십니다 처음 가시는 거라 얼굴 확인 부탁드려도 될까요?", "pickup", False),
    ("기침약 점심 뒤에 4ml 부탁드려요. 남은 약은 가방에 다시 넣어 주실 수 있죠?", "medication", False),
    ("비 온다고 해서 오늘은 제가 3시에 데리러 갈게요. 우산은 제가 챙겨요.", "pickup", False),
]


def run(job):
    n, turn = job
    text, kind, want = CASES[n]
    plan = parent_ask.plan("[TEST] " + text, names=("하늘",), today=date(2026, 12, 30))
    send = plan["send"] or {}
    shown = plan["source"] == "ai" and send.get("type") in ("medication", "pickup") and bool(
        send.get("question") or plan["look"] or plan.get("remaining"))
    return dict(case=n + 1, turn=turn, ok=shown is want and send.get("type") == kind, type_ok=send.get("type") == kind, shown=shown, plan=plan)


if __name__ == "__main__":
    turns = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(run, [(n, t) for n in range(len(CASES)) for t in range(1, turns + 1)]))
    print(json.dumps(dict(correct=sum(r["ok"] for r in rows), total=len(rows),
                          by_case=[sum(r["ok"] for r in rows if r["case"] == n + 1) for n in range(len(CASES))], rows=rows),
                     ensure_ascii=False, indent=1))
