"""[TEST] 상담 날짜를 이어 쓴 글로 바꾸거나 덧붙일 때, 접수부터 희망 시간 읽기까지 이어서 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

다시 재기: 저장소 최상위에서 OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 6 > raw/after.json
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date, datetime
from types import SimpleNamespace

from agents.ask import MASKED, Door, ask
from agents.graphs.role_tools import SourceClassifier
from app.core import ai_runs
from app.core.schedule import KST
from app.modules.consultations import slots
from app.modules.orchestration import entry
from app.modules.requests import supervisor
from app.modules.requests.requests import mixed_items

ai_runs.record = lambda **_: None
entry.audit = SimpleNamespace(incident_run=lambda *_, **__: nullcontext())
supervisor.request_model = lambda _: Door("분류", MASKED)
TODAY, NOW = date(2026, 12, 30), datetime(2026, 12, 30, 9, tzinfo=KST)
LIMIT = "상담은 오늘부터 14일 안의 날짜로 잡을 수 있어요. 그 안에서 가능한 날짜를 알려 주세요."
CASES = [
    (["2월 8일이나 2월 9일 오후에 담임 선생님과 상담하고 싶어요.", LIMIT, "그럼 1월 6일 오후 2시 이후로 부탁드려요."],
     dict(date_from="2027-01-06", date_to="2027-01-06", after="14:00")),
    (["2월 16일이나 2월 17일 오전에 담임 선생님과 상담하고 싶어요.", LIMIT, "1월 7일 오후 3시는 어떠세요?"],
     dict(date_from="2027-01-07", date_to="2027-01-07", after="15:00")),
    (["2월 둘째 주에 담임 선생님과 상담하고 싶어요.", LIMIT, "아 그러면 1월 5일이나 6일 오전에 가능할까요?"],
     dict(date_from="2027-01-05", date_to="2027-01-06", part_of_day="am")),
    (["2월 8일 오후 2시에 상담하고 싶어요.", LIMIT, "그럼 1월 6일 오후 2시 이후로요."],
     dict(date_from="2027-01-06", date_to="2027-01-06", after="14:00")),
    (["3월 첫째 주에 상담 부탁드려요. 친구 관계 이야기예요.", LIMIT, "다음 주 목요일 오후면 괜찮아요."],
     dict(date_from="2027-01-07", date_to="2027-01-07", part_of_day="pm")),
    (["1월 6일 오후 2시에 상담하고 싶어요.", "무슨 이야기를 나누고 싶으신가요?", "요즘 친구랑 자주 다퉈서요. 어제 3시쯤에도 울었대요."],
     dict(date_from="2027-01-06", date_to="2027-01-06", after="14:00")),
    (["1월 7일에 상담하고 싶어요.", "몇 시쯤이 좋으세요?", "오후 3시 이후면 좋겠어요."],
     dict(date_from="2027-01-07", date_to="2027-01-07", after="15:00")),
    (["상담 부탁드려요.", "언제가 좋으세요?", "1월 5일 오전이요."],
     dict(date_from="2027-01-05", date_to="2027-01-05", part_of_day="am")),
]


def run(job):
    number, turn = job
    texts, want = CASES[number]
    body = supervisor.Dialogue([dict(id=i, body=t if i == 2 else f"[TEST] {t}", sender_role="teacher" if i == 2 else "parent")
                                for i, t in enumerate(texts, 1)], None, reread=True)
    me = SimpleNamespace(body=body, plan={}, event=SimpleNamespace(request_type="consultation", scope=SimpleNamespace(today=TODAY)))
    model = SimpleNamespace(json=lambda system, user: entry._Run.json(me, system, user))
    try:
        proposal = supervisor.classify_request("consultation", supervisor.safe_body(body), SourceClassifier(model, "consultation", TODAY), TODAY)
        proposal = dict(proposal, items=supervisor.message_items(body, proposal.get("items")))
        whole, pieces = mixed_items("consultation", body, proposal)
        if not pieces:
            whole, pieces = supervisor.classify_items("consultation", body, SimpleNamespace(json=lambda *_: proposal))
        _, _, wanted = entry._Run.group_consultations(me, pieces or [("consultation", (0, len(body)), whole)], proposal, whole)
        text = next(iter(wanted.values()), None) or str(body)
        raw = ask("상담 희망 시간", slots.PREFERENCE_PROMPT, slots.preference_input(text, NOW), MASKED)
        got = slots.checked_preference(raw, [t for t, _ in slots._written_times(text)]) or {}
    except Exception as error:  # 부르기 오류도 틀린 것으로 세고 까닭을 남겨요
        return dict(case=number + 1, turn=turn, ok=False, error=repr(error)[:200])
    return dict(case=number + 1, turn=turn, ok=all(got.get(k) == v for k, v in want.items()), read=text, got=got)


if __name__ == "__main__":
    turns = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(run, [(n, t) for n in range(len(CASES)) for t in range(1, turns + 1)]))
    print(json.dumps(dict(correct=sum(r["ok"] for r in rows), total=len(rows),
                          by_case=[sum(r["ok"] for r in rows if r["case"] == n + 1) for n in range(len(CASES))], rows=rows),
                     ensure_ascii=False, indent=1))
