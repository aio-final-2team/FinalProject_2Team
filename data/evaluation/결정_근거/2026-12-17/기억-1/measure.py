"""[TEST] 가상 알림장의 초안 작성 직전 입력 길이를 재요."""
import json
from pathlib import Path
from statistics import mean
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import tiktoken
from sqlalchemy import create_engine
from tools.eval_compare import env

env.configure()
from tools.eval_daily_note import payloads, persona_tones
from agents.graphs.daily_note import write
from app.modules.memories import memories as mem

enc = tiktoken.get_encoding("o200k_base")
assert (mem.TONE_LIMIT, mem.TONE_READ_LIMIT) == (12, 8)
shared = ["긴 문장은 둘로 나눠요", "쉬운 낱말을 골라요", "외래어보다 익숙한 말을 써요", "주어가 바뀌면 이름을 밝혀요",
          "한 문단에 한 가지 이야기를 담아요", "반복하는 낱말을 줄여요", "관찰한 행동을 먼저 적어요", "시간 순서대로 적어요",
          "비교하는 표현을 피해요", "한 문장에 같은 조사를 거듭 쓰지 않아요", "어려운 한자말을 풀어서 적어요", "놀이 이름은 줄이지 않아요"]
inputs = [(p,c) for p in payloads() for c in [child for child in p["children"] if child["memo"]][:6]]
assert len(inputs) == len({(p["note_date"], c["child_id"]) for p,c in inputs}) == 30

class Counter:
    def json(self, system, user):
        self.size = len(enc.encode(system)) + len(enc.encode(user))
        self.tones = json.loads(user)["memories"]
        return {"child": "", "requests": []}

def get_examples(conn, persona, unlimited):
    user = SimpleNamespace(id=UUID(int=ord(persona)+100*unlimited), org_id=UUID(int=1))
    texts = shared + persona_tones(persona)
    with patch.object(mem, "TONE_LIMIT", 16 if unlimited else mem.TONE_LIMIT):
        for i, msg in enumerate(texts):
            card = dict(id=UUID(int=1000*user.id.int+i), version=1)
            mem.save_tones(conn, user, card, [dict(kind="tone", content=msg)], [])
    output = {}
    for size in (["all"] if unlimited else ["4", "8", "12"]):
        limit = len(texts) if unlimited else int(size)
        with patch.object(mem, "TONE_READ_LIMIT", limit):
            values = mem.load_tones(conn, user.org_id, user.id)
        assert len(values) == limit
        assert [v["content"] for v in values] == list(reversed(texts))[:limit]
        output[size] = values
    return output

examples, cases = {}, []
engine = create_engine(env._url())
with engine.connect() as conn:
    conn.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    conn.exec_driver_sql("""CREATE TEMP TABLE memories(id bigserial, org_id uuid, owner_id uuid,
        kind text, content text, structured jsonb, source_card_id uuid, deleted_at timestamptz,
        created_at timestamptz default now(), confirm_status text default 'confirmed')""")
    for persona in "ABC":
        examples[persona] = get_examples(conn, persona, False) | get_examples(conn, persona, True)
    assert conn.exec_driver_sql("SELECT count(*) FROM memories WHERE deleted_at IS NOT NULL").scalar() == 12
    conn.rollback()
engine.dispose()
for idx, (payload, child) in enumerate(inputs):
    persona = "ABC"[idx%3]
    for size, tones in examples[persona].items():
        repetitions = []
        for _ in range(3):
            counter = Counter()
            write(counter, dict(payload, memories=tones), child, [])
            assert len(counter.tones) == len(tones)
            repetitions.append(counter.size)
        assert len(set(repetitions)) == 1
        cases.append(dict(case=idx+1, date=payload["note_date"], persona=persona, size=size,
                          input_tokens=repetitions))

totals = {}
for key in examples["A"]:
    counts = [v for r in cases if r["size"] == key for v in r["input_tokens"]]
    assert len(counts) == 90
    totals[key] = dict(n=len(counts), mean=round(mean(counts), 2), minimum=min(counts),
                       maximum=max(counts), total=sum(counts))
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", encoding=enc.name, totals=totals, teacher_ratings=0,
         examples=examples, cases=cases), ensure_ascii=False, indent=2)+"\n")
print(totals)
