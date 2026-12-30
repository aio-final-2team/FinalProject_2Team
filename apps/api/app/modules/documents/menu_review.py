"""자료 올린 사람과 원장이 식단 원문을 대조한다. 수정 중 바뀐 판은 다시 연다."""

from sqlalchemy import text

from app.core import scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.documents import menu_book, menu_check, menu_jobs, menu_questions


def _can_edit(conn, user, doc):
    return user.role == "director" or (doc["uploaded_by"] == user.id and bool(doc["classroom_ids"])
                                       and all(scope._classroom(conn, user, r) for r in doc["classroom_ids"]))


def _rows(conn, org, doc):
    return [dict(row) for row in conn.execute(text("""
        SELECT id,day,meal,dishes,legend,status,evidence,confirmed_by,confirmed_at
        FROM menu_book WHERE org_id=:org AND document_id=:doc AND status<>'replaced'
        ORDER BY day NULLS LAST,meal
    """), dict(org=org, doc=doc)).mappings()]


def _alternatives(conn, doc, rows):
    # 받는 반이 같은 자료끼리만 고른다. 다른 반의 원문은 보여 주지 않는다.
    days = [row["day"] for row in rows if row["day"]]
    if not days:
        return []
    return sorted(({key: other[key] for key in ("id", "day", "meal", "dishes", "legend", "title")}
                   for group in menu_book.conflicts(conn, doc["org_id"], min(days), max(days))
                   if any(row["document_id"] == doc["id"] for row in group)
                   for other in group if other["document_id"] != doc["id"]), key=lambda row: str(row["id"]))


def view(user, doc):
    if user.role == "parent" or doc["ingest_status"] != "succeeded" or doc["status"] != "active":
        return None
    with transaction() as conn:
        rows = _rows(conn, user.org_id, doc["id"])
        if not rows:
            reading = conn.scalar(text("""
                SELECT 1 FROM agent_dispatch WHERE org_id=:org AND source_kind='menu_read' AND source_id=:doc
                  AND status='open'
            """), dict(org=user.org_id, doc=str(doc["id"])))
            if not reading:
                return None
            return {"state": "reading", "rows": [], "editable": False}
        editable = _can_edit(conn, user, doc)
        return dict(state="empty" if rows[0]["status"] == "empty" else "ready", editable=editable,
                    rows=rows, alternatives=_alternatives(conn, doc, rows) if editable else [],
                    questions=menu_questions.questions(conn, user.org_id, doc["id"]) if editable else [])


def _manual(item, lines, positions, start, legend, dated):
    cited = [n for n, s in lines if item.when in s and item.label in s]
    if not cited and (not any(item.when in s for _, s in lines) or not any(item.label in s for _, s in lines)):
        raise ValueError("날짜와 끼니 원문")
    weekday = item.when.removesuffix("요일")
    if (not menu_check._matches_day(item.when, item.day, start, menu_check.months(s for _, s in lines))
            and not (weekday == menu_check.WEEK[item.day.weekday()] and 0 <= (item.day-start).days <= 62)):
        raise ValueError("날짜")
    dishes, refs = [], []
    for name, marks in item.foods:
        for n, line in lines:
            # 그 날짜와 끼니가 함께 적힌 줄이 있으면, 다른 날짜가 적힌 줄의 음식은 이 날 것이 아니다.
            if n == 0 or cited and n in dated and n not in cited:
                continue
            try:
                value = menu_check.dish(name, marks, line, when=item.when, label=item.label, lines=[s for _, s in lines],
                                        person=True)
            except ValueError:
                continue
            dishes.append(value)
            refs.append(dict(positions[n], n=n, quote=line, when=item.when, label=item.label))
            break
        else:
            raise ValueError(f"음식 원문 {name}")
    return dict(day=item.day, meal=item.meal, status="pending", dishes=dishes,
                legend=legend, evidence=dict(lines=refs))


def confirm(user, key, change):
    from .ingest import in_scope

    doc = in_scope(user, key)
    org = user.org_id
    with transaction() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), dict(key=f"menu:{org}"))
        locked = conn.scalar(text("""
            SELECT id FROM documents WHERE org_id=:org AND id=:doc AND status='active'
              AND ingest_status='succeeded' FOR UPDATE
        """), dict(org=org, doc=key))
        if not locked:
            raise ApiError(409, "INVALID_TRANSITION")
        if not _can_edit(conn, user, doc):
            raise ApiError(403, "FORBIDDEN_ROLE")
        old = _rows(conn, org, key)
        alternatives = _alternatives(conn, doc, old)
        if (not old or [r["id"] for r in old] != change.version
                or [r["id"] for r in alternatives] != change.replace):
            raise ApiError(409, "INVALID_TRANSITION")
        data = menu_jobs.materials(conn, org, key)
        where = ""
        try:
            src, positions, _ = menu_check.source(data["title"], data["start"], data["chunks"], data["names"], person=True, menu=True)
            lines = src["lines"]
            legend, refs, dated = {}, [], {n for _, n, _ in src["date_refs"]}
            for number, name in change.legend:
                where = f"번호 풀이 {number}번 {name}"
                at = next(n for n, s in lines if menu_check.legend_matches(number, name, s))
                legend[str(number)] = name
                refs.append(positions[at])
            old_by_id = {r["id"]: r for r in old if r["day"] and r["status"] in ("pending", "confirmed")}
            rows = []
            for item in change.rows:
                where = f"{item.day.month}월 {item.day.day}일 {item.meal}"
                original = old_by_id.get(item.id)
                if original and (item.day, item.meal, item.foods) == (
                    original["day"], original["meal"], [(d["name"], d["marks"]) for d in original["dishes"]]
                ):
                    rows.append(dict(original, legend=legend, status="pending"))
                else:
                    rows.append(_manual(item, lines, positions, data["start"], legend, dated))
            where = ""
            if len({(r["day"], r["meal"]) for r in rows}) != len(rows):
                raise ValueError("중복 끼니")
            if legend:
                rows.append(menu_check.marker("pending", legend=legend, sources=refs, standalone=not rows))
            if alternatives and not all(any(r["day"] == a["day"] and r["meal"] == a["meal"] for r in rows)
                                        for a in alternatives):
                raise ValueError("엇갈림 확인")
            if not rows and not change.no_menu:
                raise ValueError("빈 식단")
        except (ValueError, StopIteration) as exc:
            food = str(exc).removeprefix("음식 원문 ") if str(exc).startswith("음식 원문 ") else ""
            raise ApiError(422, "VALIDATION_FAILED", message=(f"원문과 다른 곳: {where} {food}".rstrip() + ". " if where else "")
                           + "날짜·끼니·음식과 번호를 원문과 맞춰 주세요.") from exc
        args = dict(org=org, doc=key, user=user.id)
        if change.replace:
            conn.execute(text("""UPDATE menu_book SET status='replaced',confirmed_by=:user,confirmed_at=now()
                WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))"""), dict(args, ids=change.replace))
        conn.execute(text("DELETE FROM menu_book WHERE org_id=:org AND document_id=:doc"), args)
        menu_jobs.insert(conn, org, key, rows or [menu_check.marker("empty")])
        conn.execute(text("""
            UPDATE menu_book SET status=CASE WHEN status='empty' THEN 'empty' ELSE 'confirmed' END,
                confirmed_by=:user,confirmed_at=now() WHERE org_id=:org AND document_id=:doc
        """), args)
    return view(user, doc)
