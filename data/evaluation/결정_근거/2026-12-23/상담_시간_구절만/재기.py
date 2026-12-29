"""상담 희망 시간을 글 전체로 읽을 때와 접수 때 뽑은 구절로 읽을 때를 견준다. 가상 글만 쓴다.

실행: 저장소 뿌리에서 PYTHONPATH=apps/api:. OPENAI_API_KEY=… LLM_MODEL_SUPERVISOR=gpt-6-luna python <이 파일> 결과.jsonl
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from agents.graphs.role_tools import SourceClassifier
from agents.graphs.role_worker import consultation_items
from agents.llm import OpenAIModel
from app.core.schedule import KST
from app.modules.consultations import slots
from app.modules.orchestration.interfaces import WorkItem
from app.modules.requests import supervisor

TODAY = date(2026, 12, 23)  # 수요일
NOW = datetime(2026, 12, 23, 9, tzinfo=KST)
STORIES = ["요즘 집안 사정으로 아이가 밤에 자주 울어요.", "지난주 금요일 4시에 병원에 다녀왔는데 약을 먹고 있어요.",
           "동생이 태어난 뒤로 떼가 늘어서 걱정이에요."]
# (희망 시간이 든 문장, 기대하는 구조값). 하루가 정해진 글만 이 자리에서 AI를 부른다.
WISHES = [
    ("12월 28일 오후 3시 이후에 상담하고 싶어요.", dict(date_from="2026-12-28", date_to="2026-12-28", after="15:00")),
    ("내일 오전에 상담할 수 있을까요?", dict(date_from="2026-12-24", date_to="2026-12-24", part_of_day="am")),
    ("모레 말고 12월 29일 오후에 뵙고 싶어요.", dict(date_from="2026-12-29", date_to="2026-12-29", part_of_day="pm")),
    ("12월 30일 4시 이전이면 언제든 좋아요. 상담 부탁드려요.", dict(date_from="2026-12-30", date_to="2026-12-30", before="16:00")),
    ("12/28 점심 지나서 두 시쯤 상담 가능할까요?", dict(date_from="2026-12-28", date_to="2026-12-28", after="14:00", before="14:30")),
    ("12월 31일 오전 10시에서 12시 사이에 상담해 주세요.", dict(date_from="2026-12-31", date_to="2026-12-31", after="10:00", before="12:00")),
    ("내일 하원 시간 뒤, 다섯 시 이후로 상담 부탁드려요.", dict(date_from="2026-12-24", date_to="2026-12-24", after="17:00")),
    ("2026년 12월 29일 11시에 상담 원해요.", dict(date_from="2026-12-29", date_to="2026-12-29", after="11:00", before="11:30")),
]


def same(got, want):
    """시각이 있으면 오전·오후 표시는 더 있어도 같은 뜻이다."""
    got = dict(got or {})
    if "part_of_day" not in want and {"after", "before"} & got.keys():
        got.pop("part_of_day", None)
    return got == want


def one(case):
    turn, story, (ask, want) = case
    body = f"{STORIES[story]} {ask}"
    planner = SourceClassifier(OpenAIModel("SUPERVISOR"), "consultation", TODAY)
    system = """
items에 마지막 보호자 글의 업무마다 분류 칸과 work_type, quote를 원문 순으로 넣는다. 공백 외에는 빠짐없이 그대로 나눈다.
답이나 처리를 따로 바라지 않는 배경·상태 설명과 상담에서 나눌 걱정은 새 업무로 나누지 않고, 그 말이 뒷받침하는 업무의 quote에 넣는다."""

    class Model:
        def json(self, base, user):
            return planner.json(base + system, user)

    supervisor.classify_request("consultation", body, Model(), TODAY, {})
    item = WorkItem(1, "consultation", (0, len(body)))
    _, _, wanted = consultation_items({item: dict(intent="ask")}, body, TODAY, 0, planner.items[:1])
    quote = wanted.get(item)
    if quote is None and len(planner.items) > 1:  # 두 항목으로 나눠도 구절은 원문에 있는 것만 쓴다.
        quote = next((q for p in planner.items if isinstance(p, dict) and isinstance(q := p.get("slot_quote"), str)
                      and body.count(q) == 1), None)
    raw, read = {}, {}
    for name, value in (("글 전체", body), ("구절", quote)):
        if not value:
            continue
        replies = raw[name] = []
        outside = OpenAIModel("SUPERVISOR", timeout=8.0, retry_delays=())
        class Recorded:
            def json(self, system, user):
                reply = outside.json(system, user)
                replies.append(dict(input=json.loads(user), answer=reply))
                return reply
        read[name] = slots.read_preference(value, NOW, model=Recorded())
    return dict(AI_원문=raw, 회차=turn, 글=body, 구절=quote, 기대=want, 사연이_나감=bool(quote and STORIES[story] in quote),
                글_전체=read["글 전체"], 구절로=read.get("구절"),
                글_전체_맞음=same(read["글 전체"], want), 구절로_맞음=same(read["구절"], want) if quote else None)


if __name__ == "__main__":
    cases = [(turn, story, wish) for turn in range(1, 5) for story in range(len(STORIES)) for wish in WISHES]
    with ThreadPoolExecutor(6) as pool, open(sys.argv[1], "w", encoding="utf-8") as out:
        rows = list(pool.map(one, cases))
        out.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    print("글", len(rows), "구절 뽑음", sum(r["구절"] is not None for r in rows), "사연이 구절에 섞임", sum(r["사연이_나감"] for r in rows))
    print("전: 글 전체로 맞음", sum(r["글_전체_맞음"] for r in rows),
          "이제: 구절로, 못 뽑으면 글 전체로 맞음", sum(r["글_전체_맞음"] if r["구절"] is None else r["구절로_맞음"] for r in rows))
    print("글자 수 가운데 값", sorted(len(r["글"]) for r in rows)[len(rows) // 2],
          sorted(len(r["구절"]) for r in rows if r["구절"])[sum(r["구절"] is not None for r in rows) // 2])
