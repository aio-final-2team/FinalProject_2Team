"""상담 기록의 본문은 복사하지 않고 예약·초안 ID로만 연결한다."""

from sqlalchemy import text

from app.core.ai_runs import ai_run
from app.core.log_policy import best_effort, edit_metrics, identifier
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.modules.requests.events import record
from app.modules.requests.ports import get_request


@best_effort
def legacy_child(conn, note):
    """A는 선점된 사건의 아이를 쓴다. 기존 작업은 예약의 접수에서 찾는다."""
    with conn.begin_nested():
        request = conn.scalar(text("SELECT request_id FROM consultation_bookings WHERE org_id=:org AND id=:booking"),
                              dict(org=note["org_id"], booking=note["booking_id"]))
        return get_request(conn, note["org_id"], request)["child_id"]


@best_effort
def legacy_context(conn, note):
    """모델 호출 전에 요청 당시 아이·반 상황을 읽는다."""
    with conn.begin_nested():
        request_id = conn.scalar(text("SELECT request_id FROM consultation_bookings WHERE org_id=:org AND id=:booking"),
                                 dict(org=note["org_id"], booking=note["booking_id"]))
        request = get_request(conn, note["org_id"], request_id)
        return {"child_id": request["child_id"],
                "who": situation_card(conn, note["org_id"], request["child_id"], request["classroom_id"],
                                      note["booking_id"])}


def situation_card(conn, org_id, child_id, classroom_id, booking_id=None):
    """상담 AI로 보낼 요청 당시 아이·반과 예약된 상담 날을 읽는다. 붙여 넣은 대본에는 예약이 없다."""
    child = conn.execute(text("SELECT display_name FROM children WHERE org_id=:org AND id=:child"),
                         dict(org=org_id, child=child_id)).mappings().one_or_none()
    room = conn.execute(text("SELECT name,age_group FROM classrooms WHERE org_id=:org AND id=:room"),
                        dict(org=org_id, room=classroom_id)).mappings().one_or_none()
    start = conn.scalar(text("SELECT lower(period) FROM consultation_bookings WHERE org_id=:org AND id=:booking"),
                        dict(org=org_id, booking=booking_id)) if booking_id else None
    return {"child": child["display_name"] if child else None,
            "event_day": start.astimezone(KST).date() if start else None,
            "classroom": room["name"] if room else None,
            "age_group": room["age_group"] if room else None}


def model_run(note, role):
    return ai_run("consultation", role, org_id=note.get("org_id"), child_id=note.get("child_id"),
                  target_type="consultation_note", target_id=note["id"],
                  trace_id=note.get("trace_id") or active_trace_id.get() or note["id"])


def changes_run(org_id, child_id, source_id):
    return ai_run("consultation", "changes", org_id=org_id, child_id=child_id,
                  target_type="consult_prep", target_id=source_id)


def note_changed(conn, user, booking, old, note):
    before = old["status"] if old else None
    after = note["status"]
    detail = dict(note_id=str(note["id"]), booking_id=str(note["booking_id"]), feature="consultation_note")
    if not old or note["id"] != old["id"] or (note["audio_path"] and note["audio_path"] != old["audio_path"]):
        action = "consultation_note_uploaded"
    elif before in ("draft", "failed") and after == "confirmed":
        action = "consultation_note_confirmed"
        request = get_request(conn, user.org_id, booking["request_id"])
        detail["classroom_id"] = identifier(request["classroom_id"])
        detail["edit"] = edit_metrics(note["ai_original"].get("content"), note["content"],
                                      note["drafted_at"], note["confirmed_at"])
    elif before in ("draft", "failed") and after == "draft" and old["content"] != note["content"]:
        action = "consultation_note_edited"
        metrics = edit_metrics(old["content"], note["content"])
        detail.update(chars_before=metrics["ai_chars"], chars_after=metrics["final_chars"],
                      edit_distance=metrics["edit_distance"],
                      changed_fields=sorted(k for k, v in note["content"].items() if (old["content"] or {}).get(k) != v))
    else:
        return  # 확정 재전송·음성 삭제·내용이 같은 저장은 새 결정이 아니다.
    # 요청 상태 이력과 카드 타임라인에는 담임 전용 기록을 노출하지 않는다.
    record(conn, dict(org_id=user.org_id, id=None), action, actor_type="user", actor_id=user.id,
           from_status=before, to_status=after, trace_id=identifier(active_trace_id.get()), **detail)


def resolve(conn, check_id, director_id):
    conn.execute(text("UPDATE event_checks SET resolved_at=clock_timestamp(),resolved_by=:actor WHERE id=:id"),
                 dict(id=check_id, actor=director_id))
