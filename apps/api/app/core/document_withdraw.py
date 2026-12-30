"""자료를 내릴 때 사라질 일정과 다른 자료에 남길 확인 기록. 두 저장소가 같은 규칙을 쓴다."""
from datetime import timedelta

from app.core.calendar import check_closed_day, check_event_change
from app.core.errors import ApiError

WITHDRAWN = ":withdrawn"


def released(document_id, digest):
    """내린 자료의 파일 지문에 표시를 붙여요. 같은 파일을 다시 올리면 새 자료로 받고, 목록에서는 내린 자료만 빠져요."""
    return f"{digest}:{document_id}{WITHDRAWN}"


def own_digest(digest, classroom_ids):
    """다른 반에만 있는 파일과 같아도 우리 반 자료로 따로 받아요. 담임에게는 그 자료가 보이지 않아서 이미 있다고 할 수 없어요."""
    return ":".join([digest, *sorted(map(str, classroom_ids))])


def check_document_target(user, *targets):
    """원 전체 자료는 원장만 올리고 바꿔요. 반 목록이 빈 자료가 원 전체 자료예요."""
    if user.role == "teacher" and any(target is not None and not target for target in targets):
        raise ApiError(403, "FORBIDDEN_ROLE", "원 전체 자료는 원장님만 올리거나 바꿀 수 있어요.")


def permission(user, document, events):
    check_event_change(user, document["classroom_ids"])
    check_closed_day(user, *(e["closed"] for e in events if e["document_id"] == document["id"]))


def plan(user, document, events, menus=(), classrooms=()):
    try:
        permission(user, document, events)
        allowed = document["status"] != "superseded"
    except ApiError:
        allowed = False
    empty = dict(allowed=allowed, events=0, closed_days=0, menu_days=0)
    if user.role == "parent" or document["status"] == "superseded":
        return empty, []
    own = [e for e in events if e["document_id"] == document["id"] and e["status"] in ("pending", "confirmed")]
    others = [e for e in events if e["document_id"] != document["id"] and e["status"] in ("pending", "confirmed")]
    def key(e):
        return e["occasion"], e["date"]
    remaining = {}
    for e in sorted(others, key=lambda e: (e["status"] != "confirmed", str(e["id"]))):
        remaining.setdefault(key(e), e)
    transfers = []
    for e in own:
        target = remaining.get(key(e))
        if e["status"] == "confirmed" and target and target["status"] == "pending":
            transfers.append((e, target))
            remaining[key(e)] = e  # 같은 행사를 적은 여러 줄 중 한 줄만 확인한다
    def shut(rows):
        return [dict(e, date=e["date"] + timedelta(days=n)) for e in rows if e["closed"]
                for n in range(((e["end_date"] or e["date"]) - e["date"]).days + 1)]
    def covered(row, alternatives):
        alternatives = [m for m in alternatives if row["visibility"] == "staff" or m["visibility"] != "staff"]
        return any(not m["classroom_ids"] for m in alternatives) or bool(alternatives) and set(row["classroom_ids"] or classrooms) <= {
            room for m in alternatives for room in m["classroom_ids"]}
    other_days = shut(others)
    return dict(empty, events=len({key(e) for e in own if not e["closed"] and not covered(
                    e, [o for o in others if not o["closed"] and key(o) == key(e)])}),
                closed_days=len({e["date"] for e in shut(own) if not covered(e, [o for o in other_days if o["date"] == e["date"]])}),
                menu_days=len({m["day"] for m in menus if m["document_id"] == document["id"] and not covered(
                    m, [o for o in menus if o["document_id"] != document["id"] and (o["day"], o["meal"]) == (m["day"], m["meal"])])})), transfers
