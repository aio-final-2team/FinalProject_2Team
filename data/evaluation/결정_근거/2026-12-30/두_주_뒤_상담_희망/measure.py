"""[TEST] 상담 희망 날짜 읽기: 지시문 옛 판과 새 판을 번갈아 재요. 지어낸 글만 써요."""
import json, os, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
sys.path[:0] = ['/app', '/app/apps/api']
from app.core import ai_runs
ai_runs.record = lambda **kw: None
from app.core.schedule import KST
from app.modules.consultations import slots
from agents.ask import MASKED, ask
NOW = datetime(2026, 12, 30, 9, tzinfo=KST)
CUR = slots.PREFERENCE_PROMPT
A = "- 날짜는 입력의 calendar에서 고른다. calendar는 날짜를 찾는 데만 쓴다.\n"
B = "- calendar는 지금 상담을 잡을 수 있는 두 주다. 날짜는 여기서 찾는다. 보호자가 그보다 뒤의 날을 바라면 null로 비우지 말고, today 뒤로 가장 가까운 그 날짜를 적는다. 비우면 아무 날이나 좋다는 뜻이 된다.\n"
assert CUR.count(B) == 1
OLD = CUR.replace(B, A)
MARK = "- 떨어진 날 여럿을 바라면"
ADD = "- text는 보호자가 차례로 보낸 글을 이어 붙인 것일 수 있다. 앞에서 바란 날 대신 뒤에서 다른 날을 말했으면 뒤의 날이 희망이고, 앞의 날은 버린다. 뒤의 글이 말하지 않은 조건은 앞의 것을 그대로 둔다.\n"
NEW = CUR if ADD in CUR else CUR.replace(MARK, ADD + MARK)
OLD = OLD.replace(ADD, '')
L = '2027-01-13'
one = lambda d, **k: lambda r: r.get('date_from') == r.get('date_to') == d and all(r.get(a) == b for a, b in k.items())
rng = lambda a, b, **k: lambda r: r.get('date_from') == a and r.get('date_to') == b and all(r.get(x) == y for x, y in k.items())
far = lambda r: (r.get('date_from') or '') > L
free = lambda r: not r.get('date_from') and not r.get('date_to')
C = [
 ('out', '2월 8일이나 2월 9일 오후에 담임 선생님과 상담하고 싶어요.', rng('2027-02-08', '2027-02-09', part_of_day='pm')),
 ('out', '2월 8일 오후 2시에 담임 선생님과 상담하고 싶어요.', one('2027-02-08', after='14:00')),
 ('out', '2월 10일 오후 3시에 담임 선생님과 상담하고 싶어요.', one('2027-02-10', after='15:00')),
 ('out', '1월 20일 오전에 상담하고 싶어요.', one('2027-01-20', part_of_day='am')),
 ('out', '1월 넷째 주에 상담 가능할까요?', far),
 ('out', '3월 첫째 주 오후 4시 이후에 상담 부탁드려요.', far),
 ('out', '1/18 오후 3시 반에 상담 가능할까요?', one('2027-01-18', after='15:30')),
 ('out', '방학 끝나고 1월 25일 월요일에 뵙고 싶어요.', one('2027-01-25')),
 ('in', '1월 5일 오후 3시에 상담하고 싶어요.', one('2027-01-05', after='15:00')),
 ('in', '다음 주 화요일 오전에 상담 부탁드려요.', one('2027-01-05', part_of_day='am')),
 ('in', '내일 오후에 상담 가능할까요?', one('2026-12-31', part_of_day='pm')),
 ('in', '1월 6일이나 7일 4시 이전이면 좋아요. 상담 부탁드려요.', rng('2027-01-06', '2027-01-07', before='16:00')),
 ('in', '월요일 말고는 다 괜찮아요. 상담 부탁드려요.', lambda r: free(r) and r.get('weekdays') and 0 not in r['weekdays']),
 ('in', '날짜는 언제든 좋아요. 상담 부탁드려요.', free),
 ('in', '1월 8일은 안 되고 다른 날 오후면 좋아요. 상담하고 싶어요.', lambda r: free(r) and r.get('except_dates') == ['2027-01-08'] and r.get('part_of_day') == 'pm'),
 ('in', '지난 12월 22일에 친구랑 다퉜다고 해요. 상담 부탁드려요.', free),
 ('in', '1월 13일 오후 5시에 상담하고 싶어요.', one('2027-01-13', after='17:00')),
 ('in', '다음 주 목요일 오후 2시에서 4시 사이에 상담해 주세요.', one('2027-01-07', after='14:00', before='16:00')),
 ('in', '2월 8일에 이사해요. 그래서 요즘 아이가 불안해해요. 상담 부탁드려요.', free),
 ('in', '2월 10일에 여행을 가요. 상담은 다음 주 아무 때나 괜찮아요.', lambda r: r.get('date_from') == '2027-01-04' and r.get('date_to') in ('2027-01-08', '2027-01-09', '2027-01-10')),
 ('in', '8일 오전에 상담 가능할까요?', one('2027-01-08', part_of_day='am')),
 ('in', '1월 7일 3시 이후에 상담하고 싶어요.', one('2027-01-07', after='15:00')),
 ('again', '2월 8일이나 2월 9일 오후에 담임 선생님과 상담하고 싶어요. 그럼 1월 6일 오후 2시 이후로 부탁드려요.', one('2027-01-06', after='14:00')),
 ('again', '2월 8일이나 2월 9일 오후에 담임 선생님과 상담하고 싶어요. 1월 7일 오후 3시는 어떠세요?', one('2027-01-07', after='15:00')),
 ('again', '2월 16일이나 2월 17일 오전에 상담 부탁드려요. 다음 주 목요일 오후면 괜찮아요.', one('2027-01-07', part_of_day='pm')),
 ('again', '2월 8일 오후 2시에 상담하고 싶어요. 그러면 1월 5일 오전은 될까요?', one('2027-01-05', part_of_day='am')),
 ('again', '3월 첫째 주에 상담 부탁드려요. 1월 11일이나 12일 오후 3시 이후로 할게요.', rng('2027-01-11', '2027-01-12', after='15:00')),
 ('again', '1월 5일 오후 3시에 상담하고 싶어요. 죄송해요, 1월 7일 오후 3시로 바꿔 주세요.', one('2027-01-07', after='15:00')),
 ('again', '1월 6일 오후에 상담하고 싶어요. 4시 이후면 더 좋아요.', one('2027-01-06', after='16:00')),
 ('again', '2월 8일 오후에 상담하고 싶어요. 그럼 1월 6일로 할게요.', one('2027-01-06', part_of_day='pm')),
 ('again', '2월 8일에 상담하고 싶어요. 그럼 2월 1일은 될까요?', one('2027-02-01')),
]
def run(job):
    i, rep, side = job
    kind, text, ok = C[i]
    try:
        raw = ask('상담 희망 시간', NEW if side == 'new' else OLD, slots.preference_input('[TEST] ' + text, NOW), MASKED)
        got = slots.checked_preference(raw, [t for t, _ in slots._written_times(text)]) or {}
        return dict(i=i, rep=rep, side=side, kind=kind, ok=bool(ok(got)), got=got)
    except Exception as e:
        return dict(i=i, rep=rep, side=side, kind=kind, ok=False, got=type(e).__name__ + ' ' + str(e)[:80])
jobs = [(i, rep, side) for rep in range(5) for i in range(len(C)) for side in ('old', 'new')]
with ThreadPoolExecutor(6) as pool:
    rows = list(pool.map(run, jobs))
for side in ('old', 'new'):
    for kind in ('out', 'in', 'again'):
        r = [x for x in rows if x['side'] == side and x['kind'] == kind]
        print(side, kind, sum(x['ok'] for x in r), '/', len(r))
for i, (kind, text, _) in enumerate(C):
    n = {s: sum(x['ok'] for x in rows if x['i'] == i and x['side'] == s) for s in ('old', 'new')}
    bad = [json.dumps(x['got'], ensure_ascii=False) for x in rows if x['i'] == i and x['side'] == 'new' and not x['ok']]
    print(kind, n, text[:34], '| 새 판에서 다른 답:', sorted(set(bad))[:3])
