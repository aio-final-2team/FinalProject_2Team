"""상담 준비를 앱 API(담임 지시 만들기 → 준비 열기)로 열어 실제 AI가 고른 말과 근거 날짜의 글을 나란히 남겨요.

저장소 루트에서: DATABASE_URL=<2학기 자료를 넣은 시험 DB> OPENAI_API_KEY=... PYTHONPATH=apps/api:. python <이 파일> <결과.json> [아이 이름 …]
결과.json에는 AI의 원답(raw)도 들어가요. 실제 서비스 DB에는 쓰지 마세요. 시험용 아이 둘과 담임 지시를 넣어요."""
import json, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4, uuid5
os.environ["LANGSMITH_TRACING"] = "false"
from sqlalchemy import text
from fastapi.testclient import TestClient
from agents import ask as door
from app.core import config
from app.core.db import transaction
from app.mock import seed
from app.main import app
from tests.integration.db.test_cards import BASE, auth
config.settings = replace(config.settings, agent_design="a")

NAMES = ["유나", "가온", "로운", "은호", "해든", "여름", "시우", "지훈"]
# 평범한 줄만 20일치. 서로 이어지지 않는 놀이 글이라 달라진 것이 없어야 해요.
PLAIN = {"평범하나": ["블록으로 네모난 집을 지었어요.", "모래놀이터에서 삽으로 구덩이를 팠어요.", "색종이로 비행기를 접어 날렸어요.",
 "그림책에서 기차가 나오는 쪽을 골랐어요.", "점심에 미역국을 먹었어요.", "바깥에서 개미가 지나가는 것을 봤어요.", "자석을 냉장고 놀잇감에 붙여 봤어요.",
 "실로폰을 한 음씩 두드렸어요.", "종이컵 세 개를 쌓았어요.", "점토를 납작하게 눌러 과자라고 했어요.", "공을 바구니에 넣는 놀이를 했어요.",
 "창밖에 지나가는 소방차를 가리켰어요.", "노란 크레용으로 해를 그렸어요.", "소꿉에서 컵에 차를 따르는 흉내를 냈어요.", "퍼즐 모서리 조각을 먼저 찾았어요.",
 "신문지를 길게 찢어 비처럼 뿌렸어요.", "나무 구슬을 끈에 끼웠어요.", "그림자를 밟는 놀이를 했어요.", "간식으로 나온 사과를 먹었어요.", "도장으로 별 모양을 찍었어요."],
 "평범둘": ["거울 앞에서 모자를 써 봤어요.", "물감에 손바닥을 찍었어요.", "의자를 나란히 놓고 기차라고 했어요.", "낙엽 한 장을 책 사이에 끼웠어요.",
 "점심에 두부조림을 먹었어요.", "풍선을 손등으로 쳐서 띄웠어요.", "동물 카드에서 기린을 골랐어요.", "빨대로 비눗방울을 불었어요.", "북을 두드리며 걸었어요.",
 "스티커를 종이 가장자리에 붙였어요.", "물병에 콩을 넣고 흔들었어요.", "바닥 줄을 따라 걸었어요.", "수건을 접어 바구니에 넣었어요.", "우산 그림에 점을 찍었어요.",
 "고리를 막대에 던져 넣었어요.", "딸기 그림을 빨갛게 칠했어요.", "인형을 유모차에 태웠어요.", "돌멩이 두 개를 나란히 놓았어요.", "간식으로 고구마를 먹었어요.", "종이 왕관을 만들어 썼어요."]}

def add_plain():
    with transaction() as c:
        for name, lines in PLAIN.items():
            kid = uuid5(seed.ORG, "plain:" + name)
            if c.scalar(text("SELECT 1 FROM children WHERE id=:id"), dict(id=kid)): continue
            c.execute(text("INSERT INTO children SELECT (jsonb_populate_record(ch, jsonb_build_object('id',CAST(:id AS text),'display_name',CAST(:name AS text)))).* "
                           "FROM children ch WHERE id=:src"), dict(id=str(kid), name=name, src=seed.CHILD))
            days = c.execute(text("SELECT id,note_date FROM daily_note_inputs WHERE classroom_id=:r AND note_date<='2026-12-11' ORDER BY note_date"), dict(r=seed.CLASS_STAR)).all()
            for row, line in zip(days[::3], lines):
                content = json.dumps(dict(items=[dict(key="child", label="아이 메모", value=line)]))
                c.execute(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,ai_original,confirmed_by,confirmed_at,sent_at)
                    VALUES (:o,:i,:k,:d,'sent',CAST(:c AS jsonb),CAST(:c AS jsonb),:t,now(),now())"""),
                    dict(o=seed.ORG, i=row.id, k=kid, d=row.note_date, c=content, t=seed.TEACHER))

raw, local = {}, threading.local()
real = door.OpenAIModel.json
def spy(self, system, user):
    out = real(self, system, user)
    if "changes" in out: raw.setdefault(local.name, []).append(out)
    return out
door.OpenAIModel.json = spy

def main(out, only):
    add_plain()
    with transaction() as c:
        kids = {r.display_name: r for r in c.execute(text("SELECT id,display_name,classroom_id FROM children WHERE org_id=:o AND withdrawn_at IS NULL"), dict(o=seed.ORG))}
    result, mode = {}, [""]
    # 라우트 함수는 다른 스레드에서 돌아 이름을 못 받으니, 준비 여는 함수에서 이름을 잡아요.
    from app.modules.consultations import preparation
    inner = preparation.consultations.changes
    def named(lines, name, **kw):
        local.name = name + mode[0]; return inner(lines, name, **kw)
    preparation.consultations.changes = named
    with TestClient(app) as client:
        def one(name):
            kid = kids[name]; who = auth(seed.TEACHER if kid.classroom_id == seed.CLASS_STAR else seed.TEACHER_OTHER)
            r = client.post(f"{BASE}/staff/instructions", headers=who, json=dict(work_type="consult_prep", classroom_id=str(kid.classroom_id),
                child_id=str(kid.id), body="상담을 준비해 주세요", client_request_id=str(uuid4())))
            assert r.status_code == 200, r.text
            t = time.time(); m = client.get(f"{BASE}/staff/instructions/{r.json()['source_id']}/preparation", headers=who); took = time.time() - t
            assert m.status_code == 200, m.text
            t = time.time(); again = client.get(f"{BASE}/staff/instructions/{r.json()['source_id']}/preparation", headers=who)
            return name, dict(m.json(), seconds=round(took, 1), again=round(time.time() - t, 2), same=again.json() == m.json(), calls=len(raw.get(name + mode[0], [])))
        near = preparation.RECENT_CONSULT
        # 먼저 학기 전체(지난 상담을 무시), 그다음 11월에 상담한 세 명을 앱 규칙대로 상담 다음 날부터.
        for tail, names, recent in (("", [*NAMES, *PLAIN], timedelta(days=999)), ("(상담뒤)", ["유나", "가온", "로운"], near)):
            mode[0], preparation.RECENT_CONSULT = tail, recent
            names = [n for n in names if not only or n in only]
            with ThreadPoolExecutor(5) as pool:
                for name, memo in pool.map(one, names): result[name + tail] = memo
    keep = ("changes", "seconds", "again", "same", "calls")  # 알림장 전문은 남기지 않고 근거로 댄 글만 화면에 찍어요
    json.dump({name: dict({k: m[k] for k in keep}, lines=len(m["notes"]), raw=raw.get(name)) for name, m in result.items()}, open(out, "w"), ensure_ascii=False, indent=1)
    for name, m in result.items():
        given = sum(len(x["changes"]) for x in raw.get(name) or [])
        print(f"\n## {name} · 줄 {len(m['notes'])} · {m['seconds']}s · 다시 {m['again']}s 같음={m['same']} 부름={m['calls']} · AI {given}개 → {len(m['changes'] or [])}개{' 실패' if m['changes'] is None else ''}")
        note = {n["date"]: n["text"] for n in m["notes"]}
        for ch in m["changes"] or []:
            print("-", ch["text"])
            for d in ch["dates"]: print("   ", d[5:], note[d])

main(sys.argv[1], sys.argv[2:])
