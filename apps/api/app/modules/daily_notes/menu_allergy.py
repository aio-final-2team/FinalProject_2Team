"""그날 식단에 아이의 알레르기 음식이 있으면 담임 확인을 만들어요. 번호와 낱말만 맞추고 AI는 부르지 않아요.
여는 날 그날 식단을 하나도 못 찾으면, 맞춰 보지 못했다는 확인을 알레르기 메모가 있는 아이에게 둬요.

번호 1~19: 경기도교육청 「2026 유치원 급식 기본방향」 서식 6-1 '식품의약품안전처 고시 알레르기 유발 식품(19종)'
https://www.goe.go.kr/resource/goe/na/bbs_2675/2026/02/f2a9fb60-b57a-4cca-ab87-48210dd1ccf8.pdf (2026-12-23 확인)
품목은 식약처 고시이고 번호는 급식 식단표의 표시 관행이에요. 식단표에 번호 풀이가 있으면 그 풀이를 먼저 따라요.
"""

import logging
import re
from uuid import uuid4

from sqlalchemy import text

from app.core.schedule import school_day
from app.modules.documents.ports import closed_spans
from app.modules.memories.memories import load_allergy_notes

log = logging.getLogger(__name__)
# 번호: (담임에게 보일 이름, 메모와 음식 이름에서 찾는 같은 말). 한 글자 품목은 밀감·찌개·감잣국 같은 다른 말을 빼요.
ITEMS = {number: (name, re.compile(words)) for number, name, words in (
    (1, "달걀", r"달걀|계란|난류|알류|메추리알|난백|난황"),
    (2, "우유", r"우유|유제품|유당|치즈|요구르트|요거트"),
    (3, "메밀", r"메밀|모밀"),
    (4, "땅콩", r"땅콩"),
    (5, "대두", r"대두|(?<![땅두낭틸리홍])콩|두[부유](?=\s*(?:에\s*)?알[레러])"),
    (6, "밀", r"(?<![가-힣])밀(?![감크푀접어려리치])|통밀|우리밀|글루텐"),
    (7, "고등어", r"고등어"),
    (8, "게", r"꽃게|홍게|게맛?살|게장|게찜|게탕|크랩|(?<![가-힣])게(?=\s*(?:알[레러]|등|[,·/.)]|$)|[가를와랑나도는볶튀])"),
    (9, "새우", r"새우"),
    (10, "돼지고기", r"돼지|돈육|돈[까가]스|제육"),
    (11, "복숭아", r"복숭아|황도|백도"),
    (12, "토마토", r"토마토"),
    (13, "아황산류", r"아황산|이산화황"),
    (14, "호두", r"호두"),
    (15, "닭고기", r"닭|치킨|삼계탕"),
    (16, "쇠고기", r"[쇠소]고기|한우"),
    (17, "오징어", r"오징어"),
    (18, "조개류", r"조개|전복|홍합|바지락|가리비|꼬막|생굴|(?<![가-힣])굴(?![비러려리])"),
    (19, "잣", r"(?<!감)잣"),
)}
FISH = "생선|연어|삼치|갈치|동태|명태|코다리|가자미|참치|멸치|장어"
# 메모에 묶음으로 적힌 말: (메모의 말, 이름, 걸리는 번호, 번호 없이 음식 이름에서 찾는 말)
GROUPS = tuple((re.compile(said), name, set(numbers), re.compile(words)) for said, name, numbers, words in (
    ("견과", "견과류", (4, 14, 19), "견과|아몬드|캐슈|피스타치오|마카다미아|피칸|헤이즐넛"),
    ("갑각류", "갑각류", (8, 9), "갑각류|가재"),
    ("해산물|해물|어패류", "해산물", (7, 8, 9, 17, 18), f"해물|문어|낙지|주꾸미|{FISH}"),
    ("생선|어류", "생선", (7,), FISH),
    ("육류", "육류", (10, 15, 16), "불고기|갈비"),
))
PARTICLE = re.compile(r"(?:이나|이랑|에는|에도|에서|으로|하고|[은는이가을를와과랑도만에의로나류])$")
NOT_FOOD = re.compile(r"(?:여러|몇|한|두|세|네|\d)\s*가지|배(?:[가를도만]\s*)?(?:아[프파픈]|탈|앓)|밤(?:에|마다|새)|맑은")
OTHER_FOOD = re.compile("양배추|오리엔탈|아이스|우리[밀쌀]")  # 메모의 '배추'·'우리 아이'와 다른 말
CIRCLED = "[①-⑳]"
NUMBERS = re.compile(rf"{CIRCLED}|\(\s*\d{{1,2}}(?:\s*[.,]\s*\d{{1,2}})*\s*\.?\s*\)")


def day_meals(body, day):
    """식단표에서 그날 줄(날짜 또는 요일)만 골라 [(끼니, 음식 이름, 품목 번호)]로 읽어요."""
    lines = [line.strip() for line in body.splitlines()]
    legend = {ord(mark) - 0x245F: next((n for n, (_, words) in ITEMS.items() if words.search(word)), None)
              for line in lines if not line.startswith("|") for mark, word in re.findall(rf"({CIRCLED})\s*([가-힣]+)", line)}
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines if line.startswith("|")]
    first = re.compile(rf"(?:{day.year}\s*[-/.년]\s*)?0?{day.month}\s*[-/.월]\s*0?{day.day}(?!\d)|{'월화수목금토일'[day.weekday()]}(?:요일)?$")
    row = next((row for row in rows if first.match(row[0])), None)
    if row is None:
        return []
    found = []
    for at, cell in enumerate(row[1:], 1):
        meal = rows[0][at] if rows[0] is not row and at < len(rows[0]) else "식단"
        for dish in re.split(r",(?![^(]*\))", cell.replace("*", "")):
            marks = {int(m) if m.isascii() else ord(m) - 0x245F for part in NUMBERS.findall(dish)
                     for m in ([part] if len(part) == 1 else re.findall(r"\d+", part))}
            if name := NUMBERS.sub("", dish).strip():
                found.append((meal, name, {legend.get(n) or n for n in marks}))
    return found


def matches(notes, meals):
    """알레르기 메모와 그날 음식을 맞춰 [(끼니, 음식 이름, 걸린 품목 이름들)]을 돌려줘요. 글의 뜻은 가르지 않아요."""
    memo = NOT_FOOD.sub(" ", "\n".join(notes))
    wanted = {n for n, (_, words) in ITEMS.items() if words.search(memo)}
    groups = [group for group in GROUPS if group[0].search(memo)]
    wanted.update(*(group[2] for group in groups))
    said = {w for token in re.findall("[가-힣]+", memo) for w in (token, PARTICLE.sub("", token)) if w}
    found = []
    for meal, dish, numbers in meals:
        names = [name for n, (name, words) in ITEMS.items() if n in wanted and (n in numbers or words.search(dish))]
        names = names or [name for _, name, _, words in groups if words.search(dish)]
        plain, parts = OTHER_FOOD.sub(" ", dish), re.findall("[가-힣]+", dish)
        names = names or sorted((w for w in said if (w in parts if len(w) == 1 and w not in "깨꿀귤쌀떡" else
                                 w in (dish if OTHER_FOOD.search(w) else plain))), key=len)[-1:]
        if names:
            found.append((meal, dish, names))
    return found


def check(notes, meals):
    """걸린 음식을 한 확인에 묶어요. 담임 화면에만 보여요. 할 일을 안 그리는 화면이 있어 problem에 다 적어요."""
    found = matches(notes, meals)
    if not found:
        return None
    last = found[-1][2][-1]
    foods = ", ".join(f"{meal} '{dish}'에 {'·'.join(names)}" for meal, dish, names in found)
    return dict(id=str(uuid4()), item_key="child", kind="sensitive", sentence=None, request_id=None,
                problem=f"알레르기 메모가 있는 아이예요. {foods}{'이' if (ord(last[-1]) - 0xAC00) % 28 else '가'} 들어 있어요. "
                        "실제로 무엇을 먹었는지 확인해 주세요. 식단표의 번호·음식 이름과 돌봄 메모만 맞춰 봤어요.")


def unread():
    """여는 날인데 그날 식단을 하나도 못 찾았어요. 식단표 모양을 못 읽었거나 그날 식단표가 아직 없어요.
    안 걸린 것과 못 본 것을 담임이 가를 수 있게 따로 둬요."""
    return dict(id=str(uuid4()), item_key="child", kind="sensitive", sentence=None, request_id=None,
                problem="알레르기 메모가 있는 아이예요. 식단표에서 오늘 식단을 찾지 못해 알레르기 음식은 맞춰 보지 못했어요. "
                        "오늘 먹은 음식을 직접 확인해 주세요.")


def _day_rows(connection, entry):
    """그날 끼니별 음식과, 하나도 없을 때 그 까닭(no_menu·closed·unread)이에요. unread만 담임에게 보여요."""
    day = entry["note_date"]
    menus = connection.scalars(text("""
        SELECT string_agg(c.content, E'\n' ORDER BY c.chunk_index)
        FROM documents d JOIN document_chunks c ON (c.document_id,c.org_id)=(d.id,d.org_id)
        WHERE d.org_id=:org AND d.doc_type='menu' AND d.status='active' AND d.ingest_status='succeeded'
          AND d.visibility IN ('parents','all') AND coalesce(d.effective_from,:day)<=:day
          AND coalesce(d.effective_to,:day)>=:day
          AND (NOT EXISTS (SELECT FROM document_classrooms r WHERE (r.document_id,r.org_id)=(d.id,d.org_id))
               OR EXISTS (SELECT FROM document_classrooms r
                          WHERE (r.document_id,r.org_id,r.classroom_id)=(d.id,d.org_id,:room)))
        GROUP BY d.id ORDER BY d.effective_from DESC NULLS LAST, d.created_at DESC, d.id
    """), dict(org=entry["org_id"], room=entry["classroom_id"], day=day)).all()
    if not menus:
        return [], "no_menu"  # 식단표를 안 올리는 원이에요.
    meals = {}  # 끼니마다 가장 최근 식단표 하나만 써요. 점심표와 오전 간식표는 따로 있어요.
    for body in menus:
        fresh = [row for row in day_meals(body, day) if row[0] not in meals]
        for row in fresh:
            meals.setdefault(row[0], []).append(row)
    if meals:
        return [row for part in meals.values() for row in part], None
    # 쉬는 날은 급식이 없어요. 식단표는 있는데 여는 날 줄을 못 찾았으면 못 읽었거나 그날 식단표가 아직 없는 거예요.
    return [], "unread" if school_day(day, closed_spans(connection, entry["org_id"])) else "closed"


def checks(connection, entry, child_ids):
    """아이별 확인. 식단이나 메모를 못 읽어도 알림장 작성은 막지 않아요.
    식단표가 있고 여는 날인데 그날 식단을 하나도 못 찾으면, 알레르기 메모가 있는 아이에게 '못 찾음' 확인을 둬요.
    그날 줄을 읽었는데 한 끼만 빠진 경우는 여기서 알 수 없어요. 원 장부 식단 표가 올릴 때 가려요."""
    try:
        with connection.begin_nested():
            rows, reason = _day_rows(connection, entry)
    except Exception as error:  # noqa: BLE001 - 글 내용이 섞일 수 있어 오류 종류만 남겨요
        log.error("식단 알레르기 확인 실패 input_id=%s error_type=%s", entry["id"], type(error).__name__)
        rows, reason = [], "unread"
    if not rows:
        log.warning("식단 알레르기 확인 못 함 input_id=%s reason=%s", entry["id"], reason)
        if reason != "unread":
            return {}
    try:
        with connection.begin_nested():
            notes = {child: memo for child in child_ids
                     if (memo := load_allergy_notes(connection, entry["org_id"], child, entry["author_id"]))}
    except Exception as error:  # noqa: BLE001 - 메모 글이 섞일 수 있어 오류 종류만 남겨요
        log.error("식단 알레르기 확인 실패 input_id=%s error_type=%s", entry["id"], type(error).__name__)
        return {}
    if not rows:
        return {child: unread() for child in notes}
    return {child: found for child, memo in notes.items() if (found := check(memo, rows))}
