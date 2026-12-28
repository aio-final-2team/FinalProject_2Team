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
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST
from app.modules.documents import menu_book
from app.modules.memories.memories import classroom_allergy_items

log = logging.getLogger(__name__)
PROMPTS = Path(agents.__file__).with_name("prompts")
NAMES = tuple(menu_book.DEFAULT_NAMES.values())
UNKNOWN = ((), True, None)


def safe(value, names):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 100 and "○○" not in value
            and mask_sensitive(mask_child_names(value, names)) == value)


def _tight(value):
    return "".join(value.split())


def plain(value):
    """'호두(견과류)'처럼 풀이에 단 괄호는 떼고 본다."""
    return value.split("(")[0].strip()


def link(word, *, model=None):
    """품목이나 풀이 이름 하나가 기본 19가지 중 무엇인지, 그 밖의 식품도 가리키는지, 음식 이름에는 어떤 말로 나오는지."""
    reply = ask("품목 잇기", (PROMPTS / "menu_allergy.md").read_text(), {"item": word, "names": list(NAMES)}, MASKED,
                model=model)
    names, beyond, words = reply.get("names"), reply.get("beyond"), reply.get("words")
    if (not isinstance(names, list) or not set(names) <= set(NAMES) or type(beyond) is not bool or not (names or beyond)
            or not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words)):
        raise ValueError("품목 잇기 모양")
    return tuple(dict.fromkeys(names)), beyond, tuple(dict.fromkeys(map(_tight, words)))


def suggest(item, foods, *, model=None):
    """그 품목이 들어갔을 법한 음식. 화면에 추천으로만 보이고 답으로는 쓰지 않는다."""
    picks = ask("음식 추천", (PROMPTS / "menu_question.md").read_text(),
                {"item": item, "foods": [[n, f] for n, f in enumerate(foods)]}, MASKED, model=model).get("picks")
    if not isinstance(picks, list) or any(type(n) is not int or not 0 <= n < len(foods) for n in picks):
        raise ValueError("음식 추천 모양")
    return [foods[n] for n in dict.fromkeys(picks)]


def to_link(items, labels):
    """이어 둘 이름. 번호 풀이가 기본 이름 그대로면 물을 것이 없다."""
    return {plain(w) for w in items} | {w for w in map(plain, filter(None, labels)) if w and _tight(w) not in NAMES}


def _linked(conn, words):
    return {row.item: (tuple(row.names), row.beyond, tuple(row.words)) for row in conn.execute(text(
        "SELECT item,names,beyond,words FROM menu_item_links WHERE item=ANY(:words)"), dict(words=list(words)))}


def links(items, labels, *, ai=True, model=None):
    """이름마다 (기본 이름들, 그 밖도 있는지, 음식 이름에 나오는 말). 이름 하나는 한 번만 AI에 묻는다.
    실패하면 남기지 않고 올린 사람에게 묻는 쪽으로 둔다. AI를 부르니 DB 연결을 쥐지 않은 채 불러야 한다."""
    words = to_link(items, labels)
    if not words:
        return {}
    with transaction() as conn:
        found = _linked(conn, words)
    fresh = {}
    for word in sorted(words - found.keys()) if ai else ():
        try:
            fresh[word] = link(word, model=model)
        except Exception as error:
            log.warning("알레르기 품목 잇기 실패 error_type=%s", type(error).__name__)
    if fresh:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO menu_item_links(item,names,beyond,words)
                VALUES (:item,CAST(:names AS jsonb),:beyond,CAST(:words AS jsonb)) ON CONFLICT DO NOTHING
            """), [dict(item=w, names=json.dumps(n, ensure_ascii=False), beyond=b, words=json.dumps(s, ensure_ascii=False))
                   for w, (n, b, s) in fresh.items()])
    return found | fresh


def listed(meal):
    """이 끼니의 번호가 말해 줄 수 있는 식품. 번호를 하나도 안 쓴 끼니는 안 들었는지 빠뜨렸는지 알 수 없다."""
    return tuple(sorted(meal["listed"])) if any(d["numbers"] for d in meal["dishes"]) else ()


def verdict(item, dish, labels, listed, linked):
    """(판정, 알려 준 풀이 이름). mark=번호나 이름이 알려 준 것, clear=번호로 안 들었다고 보는 것, ask=사람만 아는 것.
    labels의 빈 이름은 번호의 뜻을 모르는 것이다."""
    def of(word):
        word = plain(word)
        return ((_tight(word),), False) if _tight(word) in NAMES else linked.get(word, UNKNOWN)[:2]

    names, beyond = of(item)
    words = linked.get(plain(item), UNKNOWN)[2]
    said = {_tight(plain(word)) for word in listed}
    for label in filter(None, labels):
        if _tight(item) == _tight(plain(label)) or set(names) & set(of(label)[0]):
            return "mark", label
    if _tight(item) == _tight(dish):
        return "mark", None
    if words is None or None in labels or _tight(item) not in said and (
            beyond or not set(names) <= {n for word in listed for n in of(word)[0]}):
        return "ask", None
    # 이름에 그 품목을 부르는 말이 있는데 번호가 없으면 빠뜨렸을 수 있다. 글자는 묻는 데만 쓰고 답으로는 쓰지 않는다.
    return ("ask" if any(w in _tight(dish) for w in (_tight(plain(item)), *names, *words)) else "clear"), None


def _foods(conn, org):
    """앞으로 남은 날짜의 (자료, 날짜, 끼니, 음식, 풀이, 번호가 말해 줄 수 있는 식품)과 그 반의 품목."""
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
                    if safe(dish["name"], names):
                        yield (meal["document_id"], (day.isoformat(), meal["meal"], dish["name"]),
                               tuple(dish["names"].values()), listed(meal), items)


def food_key(day, meal, name):
    return f"{day} {meal} {name}"


def _asked(foods, linked):
    asked = defaultdict(dict)
    for doc, food, labels, known, items in foods:
        for item in items:
            if verdict(item, food[2], labels, known, linked)[0] == "ask":
                asked[doc, item][food_key(*food)] = food
    return asked


def _words(foods):
    return ({i for *_, items in foods for i in items},
            {w for _, _, labels, known, _ in foods for w in (*labels, *known)})


def answers(conn, org, documents):
    return {(row.document_id, row.item): row for row in conn.execute(text("""
        SELECT document_id,item,suggested,foods FROM menu_answers
        WHERE org_id=:org AND document_id=ANY(CAST(:docs AS uuid[]))
    """), dict(org=org, docs=[str(d) for d in documents]))}


def _open(conn, org):
    """지금 식단과 지금 확인된 메모로 셈한 물음. 새 메모는 저절로 더해지고 지난 날짜는 저절로 빠진다."""
    foods = list(_foods(conn, org))
    return _asked(foods, _linked(conn, to_link(*_words(foods)))), answers(conn, org, {food[0] for food in foods})


def refresh(org):
    """새로 생긴 물음의 품목을 잇고 추천을 한 번 고른다. DB 연결을 쥐지 않은 채 AI를 부르고, 실패하면 추천 없이 묻는다."""
    from app.modules.documents.answer import graph_enabled

    with transaction() as conn:
        words = _words(list(_foods(conn, org)))
    links(*words, ai=graph_enabled())
    with transaction() as conn:
        asked, saved = _open(conn, org)
    for (doc, item), wanted in asked.items():
        if (doc, item) in saved:
            continue
        try:
            picks = suggest(item, sorted({name for _, _, name in wanted.values()})) if graph_enabled() else []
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
        dict(day=day, meal=meal, name=name, answer=saved[doc, item].foods.get(key))
        for key, (day, meal, name) in foods.items()]) for item, foods in sorted(mine.items())]


def waiting(conn, org):
    """답을 기다리는 물음이 있는 자료마다 품목 수."""
    asked, saved = _open(conn, org)
    count = defaultdict(int)
    for key, foods in asked.items():
        count[key[0]] += key in saved and not foods.keys() <= saved[key].foods.keys()
    return {doc: n for doc, n in count.items() if n}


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
