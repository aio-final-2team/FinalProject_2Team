"""식단표 번호로 가릴 수 없는 알레르기 품목만 식단을 올린 사람에게 묻는다. 번호로 가려지는 것은 코드가 맞춘다."""

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import text

import agents
from agents.ask import MASKED, ask
from agents.guardrails.sensitive import mask_sensitive
from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST
from app.modules.documents import menu_book
from app.modules.memories.memories import classroom_allergy_items

log = logging.getLogger(__name__)
PROMPTS = Path(agents.__file__).with_name("prompts")
NAMES = tuple(menu_book.DEFAULT_NAMES.values())
UNKNOWN = ((), True)
FOODS_AT_ONCE = 30


def safe(value, names):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 100 and "○○" not in value
            and mask_sensitive(mask_child_names(value, names)) == value)


def _tight(value):
    return "".join(value.split())


def plain(value):
    """'호두(견과류)'처럼 풀이에 단 괄호는 떼고 본다."""
    return value.split("(")[0].strip()


def circled(number):
    return chr(0x245F + number) if number <= 20 else str(number)


def link(word, *, model=None):
    """품목이나 풀이 이름 하나가 기본 19가지 중 무엇인지, 그 밖의 식품도 가리키는지."""
    reply = ask("품목 잇기", (PROMPTS / "menu_allergy.md").read_text(), {"item": word, "names": list(NAMES)}, MASKED,
                model=model)
    names, beyond = reply.get("names"), reply.get("beyond")
    # 받은 이름을 통째로 되돌린 답은 고른 것이 아니다.
    if not isinstance(names, list) or not set(names) < set(NAMES) or type(beyond) is not bool or not (names or beyond):
        raise ValueError("품목 잇기 모양")
    return set(names), beyond


def doubt(items, foods, *, model=None):
    """음식마다 이름으로 보면 들어 있을 수 있는 품목. 올린 사람에게 묻는 데만 쓴다.
    빠뜨리거나 모양이 어긋난 음식만 한 번 더 묻는다. 그래도 못 읽은 음식은 결과에 없다."""
    found = {}
    for _ in range(2):
        left = {n: food for n, food in enumerate(foods) if food not in found}
        if not left:
            break
        rows = ask("음식 이름 읽기", (PROMPTS / "menu_names.md").read_text(), {"items": items, "foods": [
            {"food": n, "name": name, "marks": marks} for n, (name, marks) in left.items()]}, MASKED, model=model).get("foods")
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        for n, food in left.items():
            picks = [r.get("items") for r in rows if r.get("food") == n]
            if len(picks) == 1 and isinstance(picks[0], list) and all(item in items for item in picks[0]):
                found[food] = set(picks[0])
    return found


def suggest(item, foods, *, model=None):
    """그 품목이 들어갔을 법한 음식. 화면에 추천으로만 보이고 답으로는 쓰지 않는다."""
    picks = ask("음식 추천", (PROMPTS / "menu_question.md").read_text(),
                {"item": item, "foods": [[n, f] for n, f in enumerate(foods)]}, MASKED, model=model).get("picks")
    if not isinstance(picks, list) or any(type(n) is not int or not 0 <= n < len(foods) for n in picks):
        raise ValueError("음식 추천 모양")
    return [foods[n] for n in dict.fromkeys(picks)]


def to_link(pairs):
    """이어 둘 이름. 기본 이름 그대로면 물을 것이 없다."""
    words = {plain(w) for item, _, labels, listed in pairs for w in (item, *labels, *listed) if w}
    return {w for w in words if w and _tight(w) not in NAMES}


def _marks(labels):
    return ", ".join(sorted(labels))


def _known(conn, pairs):
    links = conn.execute(text("SELECT item,names,beyond FROM menu_item_links WHERE item=ANY(:words)"),
                         dict(words=list(to_link(pairs)))).all()
    reads = conn.execute(text("SELECT * FROM menu_name_reads WHERE item=ANY(:items) AND dish=ANY(:dishes)"),
                         dict(items=list({p[0] for p in pairs}), dishes=list({p[1] for p in pairs}))).all()
    return {r.item: (tuple(r.names), r.beyond) for r in links} | {(r.item, r.dish, r.marks): r.doubt for r in reads}


def _keep(links, reads):
    with transaction() as conn:
        for word, (names, beyond) in links.items():
            conn.execute(text("""INSERT INTO menu_item_links(item,names,beyond) VALUES (:item,CAST(:names AS jsonb),:beyond)
                ON CONFLICT DO NOTHING"""), dict(item=word, names=json.dumps(names, ensure_ascii=False), beyond=beyond))
        if reads:
            conn.execute(text("""INSERT INTO menu_name_reads(item,dish,marks,doubt) VALUES (:item,:dish,:marks,:doubt)
                ON CONFLICT DO NOTHING"""), [dict(item=i, dish=d, marks=m, doubt=v) for (i, d, m), v in reads.items()])


def learn(pairs, *, ai=True, model=None):
    """(품목, 음식, 풀이, 번호가 말해 줄 수 있는 식품)을 가릴 때 쓸 AI의 답. 품목 → 기본 이름, (품목, 음식, 풀이) → 의심.
    같은 글은 한 번만 묻고 남긴다. 서로 모르는 답을 합쳐 빠뜨림을 줄인다. 하나라도 실패하면 남기지 않아 사람에게 묻는 쪽이 된다.
    AI를 부르니 DB 연결을 쥐지 않은 채 불러야 한다."""
    with transaction() as conn:
        known = _known(conn, pairs)
    for word in sorted(to_link(pairs) - known.keys()) if ai else ():
        try:
            parts = [link(word, model=model) for _ in range(3)]
        except Exception as error:
            log.warning("알레르기 품목 잇기 실패 error_type=%s", type(error).__name__)
            continue
        known[word] = tuple(n for n in NAMES if any(n in names for names, _ in parts)), any(more for _, more in parts)
        _keep({word: known[word]}, {})
    left = {(item, (dish, _marks(labels))) for item, dish, labels, listed in pairs
            if ai and verdict(item, dish, labels, listed, known)[0] == "unread"}
    foods = sorted({food for _, food in left})
    for part in (foods[at:at + FOODS_AT_ONCE] for at in range(0, len(foods), FOODS_AT_ONCE)):
        mine = {(item, food) for item, food in left if food in part}
        items = sorted({item for item, _ in mine})
        try:
            first, second = doubt(items, part, model=model), doubt(items, part, model=model)
        except Exception as error:
            log.warning("음식 이름 읽기 실패 error_type=%s", type(error).__name__)
            continue
        reads = {(item, *food): item in first[food] | second[food] for item, food in mine if food in first and food in second}
        if len(reads) < len(mine):
            log.warning("음식 이름 읽기 빠짐 count=%s", len(mine) - len(reads))
        _keep({}, reads)
        known |= reads
    return known


def listed(meal):
    """이 끼니의 번호가 말해 줄 수 있는 식품. 번호를 하나도 안 쓴 끼니는 안 들었는지 빠뜨렸는지 알 수 없다."""
    return tuple(sorted(meal["listed"])) if any(d["numbers"] for d in meal["dishes"]) else ()


def verdict(item, dish, labels, listed, known):
    """(판정, 풀이 이름). mark=번호나 이름이 알려 준 것, clear=번호도 이름도 안 들었다는 것, ask=사람만 아는 것, unread=AI가 이름을 못 읽은 것.
    labels의 빈 이름은 번호의 뜻을 모르는 것이다. 물을 때의 풀이 이름은 그 음식에 번호가 안 적힌 것이다."""
    def of(word):
        word = plain(word)
        return ((_tight(word),), False) if _tight(word) in NAMES else known.get(word, UNKNOWN)

    def same(word):
        return _tight(item) == _tight(plain(word)) or not set(names).isdisjoint(of(word)[0])

    names, beyond = of(item)
    for label in filter(None, labels):
        if same(label):
            return "mark", label
    if _tight(item) == _tight(dish):
        return "mark", None
    if None in labels or _tight(item) not in {_tight(plain(w)) for w in listed} and (
            beyond or not set(names) <= {n for w in listed for n in of(w)[0]}):
        return "ask", None
    kind = {True: "ask", False: "clear", None: "unread"}[known.get((item, dish, _marks(labels)))]
    return kind, next(filter(same, listed), None)


def _foods(conn, org):
    """앞으로 남은 날짜의 (자료, 날짜·끼니·음식, 풀이, 끼니)와 그 반의 품목."""
    today = datetime.now(KST).date()
    names = conn.scalars(text("""
        SELECT display_name FROM children WHERE org_id=:org UNION SELECT name FROM classrooms WHERE org_id=:org
    """), dict(org=org)).all()
    for room in conn.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), dict(org=org)).all():
        items = [i for i in classroom_allergy_items(conn, org, room) if safe(i, names)]
        rows = menu_book.fetch(conn, org, room, today, today + timedelta(days=62)) if items else []
        for day in sorted({r["day"] for r in rows if r["day"]}):
            for meal in menu_book.select_day(rows, day)[0]:
                for dish in meal["dishes"]:
                    labels = tuple(dish["names"].values())
                    if all(safe(v, names) for v in (dish["name"], *filter(None, labels))):
                        yield meal["document_id"], (day.isoformat(), meal["meal"], dish["name"]), labels, meal, items


def food_key(day, meal, name):
    return f"{day} {meal} {name}"


def _pairs(foods):
    return {(item, food[2], labels, listed(meal)) for _, food, labels, meal, items in foods for item in items}


def _asked(foods, known):
    asked = defaultdict(dict)
    for doc, food, labels, meal, items in foods:
        for item in items:
            kind, label = verdict(item, food[2], labels, listed(meal), known)
            if kind in ("ask", "unread"):
                absent = label and f"{plain(label)} 번호({circled(int(meal['listed'][label]))})"
                asked[doc, item][food_key(*food)] = (*food, absent)
    return asked


def answers(conn, org, documents):
    return {(row.document_id, row.item): row for row in conn.execute(text("""
        SELECT document_id,item,suggested,foods FROM menu_answers
        WHERE org_id=:org AND document_id=ANY(CAST(:docs AS uuid[]))
    """), dict(org=org, docs=[str(d) for d in documents]))}


def _open(conn, org):
    """지금 식단과 지금 확인된 메모로 셈한 물음. 새 메모는 저절로 더해지고 지난 날짜는 저절로 빠진다."""
    foods = list(_foods(conn, org))
    return _asked(foods, _known(conn, _pairs(foods))), answers(conn, org, {food[0] for food in foods})


def refresh(org):
    """새 품목을 잇고 새 음식 이름을 읽은 뒤 추천을 한 번 고른다. DB 연결을 쥐지 않은 채 AI를 부르고, 실패하면 추천 없이 묻는다."""
    from app.modules.documents.answer import graph_enabled

    with transaction() as conn:
        pairs = _pairs(_foods(conn, org))
    with ai_run("document_menu", "checker", org_id=org, target_type="organization", target_id=org):
        learn(pairs, ai=graph_enabled())
    with transaction() as conn:
        asked, saved = _open(conn, org)
    for (doc, item), wanted in asked.items():
        if (doc, item) in saved:
            continue
        try:
            with ai_run("document_menu", "checker", org_id=org, target_type="document", target_id=doc):
                picks = suggest(item, sorted({name for _, _, name, _ in wanted.values()})) if graph_enabled() else []
        except Exception as error:
            log.warning("알레르기 음식 추천 실패 error_type=%s", type(error).__name__)
            picks = []
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO menu_answers(org_id,document_id,item,suggested)
                SELECT org_id,id,:item,CAST(:picks AS jsonb) FROM documents WHERE org_id=:org AND id=:doc
                ON CONFLICT DO NOTHING
            """), dict(org=org, doc=doc, item=item, picks=json.dumps(picks, ensure_ascii=False)))


def sweep():
    """새로 확인된 메모와 중간에 끊긴 준비를 5분마다 마저 한다."""
    with transaction() as conn:
        orgs = conn.scalars(text("SELECT DISTINCT org_id FROM menu_book WHERE day>=:today"),
                            dict(today=datetime.now(KST).date())).all()
    for org in orgs:
        refresh(org)


def questions(conn, org, doc):
    """자료 한 장에 모아 보일 물음. 품목과 음식만 싣고 누구 것인지는 싣지 않는다. 아직 준비 중이면 None이다."""
    asked, saved = _open(conn, org)
    mine = {item: foods for (key, item), foods in asked.items() if key == doc}
    if any((doc, item) not in saved for item in mine):
        return None
    return [dict(item=item, suggested=saved[doc, item].suggested, foods=[
        dict(day=day, meal=meal, name=name, absent=absent, answer=saved[doc, item].foods.get(key))
        for key, (day, meal, name, absent) in foods.items()]) for item, foods in sorted(mine.items())]


def waiting(conn, org):
    """답을 기다리는 물음이 있는 자료마다 품목 수. 모른다고 한 음식은 알게 될 때까지 다시 묻는다."""
    asked, saved = _open(conn, org)
    count = defaultdict(int)
    for key, foods in asked.items():
        count[key[0]] += key in saved and any(saved[key].foods.get(food) not in ("yes", "no") for food in foods)
    return {doc: n for doc, n in count.items() if n}


def tell(conn, org, days, items):
    """식단 화면에서 끼니마다 이 품목이 든 음식(yes)과 아직 모르는 음식(unknown). days는 (날짜, 끼니들)이다.
    안 들었다고 확인된 음식만 빠진다. AI를 부르지 않고, 아직 읽지 못한 음식은 모르는 것으로 준다."""
    dishes = [(day, meal, dish, tuple(dish["names"].values())) for day, meals in days for meal in meals for dish in meal["dishes"]]
    if not items or not dishes:
        return {}
    known = _known(conn, {(item, dish["name"], labels, listed(meal)) for _, meal, dish, labels in dishes for item in items})
    saved = answers(conn, org, {meal["document_id"] for _, meal, *_ in dishes})
    found = defaultdict(lambda: defaultdict(dict))
    for day, meal, dish, labels in dishes:
        for item in items:
            kind, _ = verdict(item, dish["name"], labels, listed(meal), known)
            row = saved.get((meal["document_id"], item))
            answer = row and row.foods.get(food_key(day, meal["meal"], dish["name"]))
            state = {"mark": "yes", "clear": "no"}.get(kind) or (answer if answer in ("yes", "no") else "unknown")
            if state != "no":
                found[day, meal["meal"]][item, state][dish["name"]] = None
    return {key: [dict(item=item, answer=state, foods=list(foods)) for (item, state), foods in sorted(
        lines.items(), key=lambda line: (line[0][1] != "yes", line[0][0]))] for key, lines in found.items()}


def save(user, key, change):
    from .ingest import in_scope
    from .menu_review import _can_edit, view

    doc = in_scope(user, key)
    with transaction() as conn:
        if not _can_edit(conn, user, doc):
            raise ApiError(403, "FORBIDDEN_ROLE")
        asked, saved = _open(conn, user.org_id)
        for reply in change.answers:
            # 화면을 연 뒤 바뀐 음식은 답을 받지 않는다. 다음에 새로 묻는다.
            wanted = asked.get((key, reply.item), {})
            foods = {k: f.answer for f in reply.foods if (k := food_key(f.day, f.meal, f.name)) in wanted}
            if (key, reply.item) not in saved or not foods:
                raise ApiError(409, "INVALID_TRANSITION")
            conn.execute(text("""
                UPDATE menu_answers SET foods=foods||CAST(:foods AS jsonb),answered_by=:user,answered_at=now()
                WHERE org_id=:org AND document_id=:doc AND item=:item
            """), dict(org=user.org_id, doc=key, item=reply.item, user=user.id, foods=json.dumps(foods, ensure_ascii=False)))
    return view(user, doc)
