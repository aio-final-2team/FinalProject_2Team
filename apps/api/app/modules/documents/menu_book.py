"""식단 장부의 한 가지 읽기 규칙. 문서 접근 범위와 사용 중인 판을 조회 때마다 대조한다."""

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text

from app.core import scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST, school_day
from app.modules.documents import calendar
from app.modules.memories.memories import classroom_allergy_items, load_allergy_items

# 기존 급식 표준 표시 이름. 문서에 풀이가 있으면 그 풀이가 먼저다.
DEFAULT_NAMES = dict(enumerate(
    "난류 우유 메밀 땅콩 대두 밀 고등어 게 새우 돼지고기 복숭아 토마토 아황산류 호두 닭고기 쇠고기 오징어 조개류 잣".split(), 1))
ORDER = ("아침", "오전 간식", "점심", "오후 간식", "저녁")
USABLE = ("pending", "confirmed")


def fetch(conn, org, room, first, last, *, staff=False):
    return conn.execute(text("""
        SELECT b.*,coalesce(d.display_title,d.title) AS title,d.effective_from,d.effective_to,
               EXISTS (SELECT FROM document_classrooms c WHERE (c.org_id,c.document_id)=(d.org_id,d.id)) AS scoped
        FROM menu_book b JOIN documents d ON (d.id,d.org_id)=(b.document_id,b.org_id)
        WHERE b.org_id=:org AND (b.day BETWEEN :first AND :last OR (b.day IS NULL AND b.legend <> '{}'::jsonb))
          AND d.status='active' AND d.ingest_status='succeeded' AND b.status NOT IN ('empty','replaced')
          AND (:staff OR d.visibility IN ('parents','all'))
          AND (NOT EXISTS (SELECT FROM document_classrooms c WHERE (c.org_id,c.document_id)=(d.org_id,d.id))
            OR EXISTS (SELECT FROM document_classrooms c WHERE (c.org_id,c.document_id,c.classroom_id)=(d.org_id,d.id,:room)))
          AND (b.day IS NULL OR (coalesce(d.effective_from,b.day)<=b.day AND coalesce(d.effective_to,b.day)>=b.day))
        ORDER BY scoped DESC, b.confirmed_at DESC NULLS LAST, d.created_at DESC, d.id
    """), dict(org=org, room=room, first=first, last=last, staff=staff)).mappings().all()


def _resolve(dish, legend, guides):
    names, uncertain = {}, False
    for number in dish["numbers"]:
        key = str(number)
        options = {g["legend"][key] for g in guides if key in g["legend"]}
        if key in legend:
            name = legend[key]
        elif len(options) == 1:
            name = next(iter(options))
        elif not options:
            name = DEFAULT_NAMES.get(number)
        else:
            name = None
        if not name:
            uncertain = True
        names[key] = name
    return dict(dish, names=names, uncertain=uncertain)


def listed(row, guides=()):
    """그 끼니에 쓰는 번호 풀이에 이름이 오른 식품과 그 번호. 여기 없는 식품은 번호가 안 붙어도 안 들었다는 뜻이 아니다."""
    numbers = {key for source in (row, *guides) for key in source["legend"]}
    if numbers:
        names = _resolve(dict(numbers=numbers), row["legend"], guides)["names"]
        return {name: number for number, name in names.items() if name}
    return {} if row["evidence"].get("legend_unread") else {name: str(n) for n, name in DEFAULT_NAMES.items()}


def _differ(rows, guides=()):
    """한 끼에 겹친 줄들이 서로 다른 식단이거나 못 읽은 줄이 섞였는지. 번호를 적은 모양(②·(2))은 달라도 같아요."""
    if any(r["status"] not in USABLE or not r["dishes"] for r in rows):
        return True
    recipes = {tuple((d["name"], tuple(sorted(d["names"].items()))) for d in (
        _resolve(d, r["legend"], guides) for d in r["dishes"])) for r in rows}
    return len(recipes) > 1


def conflicts(conn, org, first, last):
    """받는 반이 같은 자료끼리 한 끼에 서로 다른 식단이 실린 묶음. 어느 쪽이 맞는지는 사람이 골라요."""
    groups = defaultdict(list)
    for row in conn.execute(text("""
        SELECT b.*,coalesce(d.display_title,d.title) AS title,d.visibility='staff' AS private,
               ARRAY(SELECT classroom_id FROM document_classrooms c
                     WHERE (c.org_id,c.document_id)=(d.org_id,d.id) ORDER BY 1) AS rooms
        FROM menu_book b JOIN documents d ON (d.id,d.org_id)=(b.document_id,b.org_id)
        WHERE b.org_id=:org AND b.day BETWEEN :first AND :last AND b.status NOT IN ('empty','replaced')
          AND d.status='active' AND d.ingest_status='succeeded'
          AND coalesce(d.effective_from,b.day)<=b.day AND coalesce(d.effective_to,b.day)>=b.day
        ORDER BY d.created_at,b.id
    """), dict(org=org, first=first, last=last)).mappings():
        groups[row["day"], row["meal"], tuple(row["rooms"]), row["private"]].append(row)
    return [rows for rows in groups.values() if len(rows) > 1 and _differ(rows)]


def select_day(rows, day):
    """반 한 곳에 해당하는 행만 받는다. 끼니마다 합치되 값이 엇갈리면 공개하지 않는다."""
    groups, guides = defaultdict(list), []
    for row in rows:
        if row["day"] == day:
            groups[row["meal"]].append(row)
        elif (row["day"] is None and row["evidence"].get("standalone")
              and (row["effective_from"] or day) <= day <= (row["effective_to"] or day)):
            guides.append(row)
    result, missing = [], []
    for meal in ORDER:
        choices = groups.get(meal, [])
        if not choices:
            continue
        first = choices[0]
        choices = [r for r in choices if r["scoped"] == first["scoped"]]
        if _differ(choices, guides):
            missing.append(meal)
            continue
        dishes = [_resolve(d, first["legend"], guides) for d in first["dishes"]]
        result.append(dict(meal=meal, dishes=dishes, listed=listed(first, guides), status=first["status"],
                           document_id=first["document_id"], title=first["title"]))
    if "점심" not in groups:
        missing.append("점심")
    return result, missing


def note_menu(conn, org, room, day):
    meals, _ = select_day(fetch(conn, org, room, day, day), day)
    if not meals:
        return None
    parts = [m["meal"] + ": " + ", ".join(d["name"] + d["marks"] for d in m["dishes"]) for m in meals]
    main = next((m for m in meals if m["meal"] == "점심"), meals[0])
    return dict(day=day.isoformat(), document_id=str(main["document_id"]), title=main["title"], text=" / ".join(parts),
                sources=[dict(meal=m["meal"], document_id=str(m["document_id"])) for m in meals])


def _allergies(conn, user, child, room):
    """식단 옆에 알려 줄 품목. 보호자는 고른 아이 것만, 교직원은 보고 있는 반(원장이 반을 안 고르면 원 전체) 것만이고 누구 것인지는 없다."""
    if user.role == "parent":
        return sorted({item for note in load_allergy_items(conn, user.org_id, child, user.id) for item in note["items"] or ()})
    rooms = [room] if room else conn.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), dict(org=user.org_id)).all()
    return sorted({item for one in rooms for item in classroom_allergy_items(conn, user.org_id, one)})


def listing(user, first, last, child, room):
    from app.modules.documents.menu_questions import tell

    if not 0 <= (last - first).days <= 31:
        raise ApiError(422, "VALIDATION_FAILED")
    with transaction() as conn:
        if user.role == "parent":
            if not child:
                raise ApiError(422, "VALIDATION_FAILED")
            room = scope.child_in_scope(user, child, connection=conn)["classroom_id"]
        elif room or user.role != "director":
            scope.classroom_in_scope(user, room, connection=conn)
        staff = user.role != "parent"
        rows = fetch(conn, user.org_id, room, first, last, staff=staff)
        closed = calendar.closed_spans(conn, user.org_id)
        # 이미 먹은 날은 다시 묻지 않으므로 오늘부터만 알린다.
        ahead = max(first, datetime.now(KST).date())
        told = tell(conn, user.org_id, [(day, select_day(rows, day)[0]) for day in sorted({r["day"] for r in rows if r["day"]}) if day >= ahead],
                    _allergies(conn, user, child, room))
    items = []
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        if not school_day(day, closed):
            continue
        meals, missing = select_day(rows, day)
        visible = [dict(meal=m["meal"], dishes=m["dishes"], **({"status": m["status"]} if staff else {}),
                        **({"allergy": told[day, m["meal"]]} if (day, m["meal"]) in told else {}))
                   for m in meals]
        items.append(dict(date=day, meals=visible, missing=missing))
    return {"items": items}


def overview(conn, org, today=None):
    from app.modules.documents.menu_questions import waiting

    today = today or datetime.now(KST).date()
    # 이미 지난 날의 빈칸은 할 일로 남기지 않는다. 날짜를 하나도 모르면 사람이 볼 때까지 남긴다.
    tasks = dict(conn.execute(text("""
        SELECT DISTINCT d.id,coalesce(d.display_title,d.title) FROM menu_book b
        JOIN documents d ON (d.id,d.org_id)=(b.document_id,b.org_id)
        WHERE b.org_id=:org AND d.status='active' AND b.status='unread'
          AND coalesce(b.day,(b.evidence->>'until')::date,:today)>=:today
          AND NOT (b.day IS NULL AND coalesce(b.evidence->'failures'='["date"]'::jsonb,false) AND EXISTS(
              SELECT FROM agent_dispatch j WHERE j.org_id=b.org_id AND j.source_id=b.document_id::text
                AND j.source_kind='event_read' AND j.status='done'))
    """), dict(org=org, today=today)).all())
    # 두 자료가 엇갈리면 나중에 올린 자료에서 고른다. 고르기 전에는 보호자에게 확인 중으로 보인다.
    tasks.update((rows[-1]["document_id"], rows[-1]["title"])
                 for rows in conflicts(conn, org, today, today + timedelta(days=62)))
    missing = set()
    if today.weekday() >= 4:
        monday = today + timedelta(days=7-today.weekday())
        closed = calendar.closed_spans(conn, org)
        for room in conn.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), dict(org=org)):
            rows = fetch(conn, org, room, monday, monday + timedelta(days=4))
            for offset in range(5):
                day = monday + timedelta(days=offset)
                if school_day(day, closed) and select_day(rows, day)[1]:
                    missing.add(day)
    documents = [dict(id=key, title=title) for key, title in sorted(tasks.items(), key=lambda t: (t[1], str(t[0])))]
    asks = waiting(conn, org)
    titles = conn.execute(text("SELECT id,coalesce(display_title,title) FROM documents WHERE id=ANY(CAST(:ids AS uuid[]))"),
                          dict(ids=[str(key) for key in asks])).all()
    return {"documents": documents[:50], "missing": sorted(missing),
            "questions": [dict(id=key, title=title, count=asks[key]) for key, title in sorted(titles, key=lambda t: (t[1], str(t[0])))]}
