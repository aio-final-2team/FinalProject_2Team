"""마감 자료를 다시 읽어 담임에게만 빈 칸을 안내한다. 초안과 보류에는 쓰지 않는다."""

from collections import defaultdict

from sqlalchemy import text

from app.core.care import care_view
from app.core.pii_fields import read_rows, pii_json
from app.modules.daily_notes import review
from app.modules.daily_notes.care_service import close_inputs
from app.modules.daily_notes.runner import care_requests
from app.modules.daily_records.records import with_record_memos
from app.modules.photos import ports as photos


def note_fields(entry, child, has_photo):
    # 작성기처럼 묶음 입력이 있으면 교사가 확정한 활동만 쓴다.
    items = entry.get("activity_items", [])
    activity, observation, care = close_inputs({
        "activities": None if items else entry["activities"], "activity_items": items, "children": [child],
    })
    present = {"activity": activity, "observation": observation, "care": care, "photo": has_photo}
    return [code for code, filled in present.items() if not filled]


def _photographed(conn, target, day):
    # child_photos와 같은 판정으로 한 반을 한 번에 읽는다. 대표 사진과 얼굴 후보는 증거가 아니다.
    rows = photos._results(conn, target.org_id, target, day=day)
    ids = [r["id"] for r in rows if r["status"] != "processing" and r["ai_allowed"] and not r["consent_missing"]]
    faces = photos.face_metadata(conn, target.org_id, ids) if ids else {}
    return {f["child_id"] for group in faces.values() for f in group if f["decision"] == "auto" and f["child_id"]}


def for_class(conn, user, room, day):
    """목록 쪽수와 무관하게 마감 한 건을 본다. H5면 아직 아이별 초안이 없다."""
    if user.role != "teacher" or not room:
        return {}
    values = dict(org=user.org_id, room=room, day=day)
    entry = conn.execute(pii_json("""
        SELECT id,org_id,classroom_id,note_date,activities,activity_items,child_memos,draft_status
        FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:room AND note_date=:day
          AND draft_status IN ('succeeded','failed')
    """, reads=("daily_note_inputs.activities", "daily_note_inputs.activity_items", "daily_note_inputs.child_memos")), values).mappings().one_or_none()
    if not entry or not review.active(conn, entry["id"]):
        return {}
    children = sorted(read_rows(conn.execute(text("""
        SELECT c.id,c.display_name FROM children c LEFT JOIN daily_notes n
          ON (n.org_id,n.input_id,n.child_id)=(c.org_id,:input,c.id)
        WHERE c.org_id=:org AND c.classroom_id=:room AND (n.status<>'sent' OR (:failed AND n.id IS NULL))
        ORDER BY c.id
    """), dict(values, input=entry["id"], failed=entry["draft_status"] == "failed")).mappings(), "children"),
                      key=lambda child: (child["display_name"], child["id"]))
    if not children:
        return {}
    target = review.user_scope(conn, user, room)
    memos = with_record_memos(conn, entry, {m["child_id"]: m["memo"] for m in entry["child_memos"]})
    requests = defaultdict(list)
    for r in care_requests(conn, target, day):
        state = care_view(r["care_history"], r["type"], r["care_detail"])
        requests[r["child_id"]].append({"type": r["type"], "care": state})
    pictured = _photographed(conn, target, day)
    gaps = {}
    for child_row in children:
        key = child_row["id"]
        child = {"memo": memos.get(str(key)), "requests": requests[key]}
        if fields := note_fields(entry, child, key in pictured):
            gaps[key] = fields
    return {"missing_fields": gaps} if gaps else {}
