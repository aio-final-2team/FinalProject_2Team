"""교직원 검토함의 메모리 대역."""
from agents.compare import holds
from agents.guardrails.sensitive import mask_sensitive
from app.core.consultation_notes import require_transcript_consent
from app.core.errors import ApiError
from app.mock import agent_reviews, consultation_notes, daily_records, store
from app.mock.onboarding import _roster_classroom
from app.modules.consultations import notes, preparation
from app.modules.daily_notes.ports import story_lines
from app.modules.requests.supervisor import validate_proposal


def _target(user, room, child):
    if user.role != "teacher":
        raise ApiError(403, "FORBIDDEN_ROLE")
    _roster_classroom(user, room)
    if not any(c.id == child for c in store.classroom_children(user, room)):
        store.deny(user)


def memo(user, key, find=True):
    with store._lock:
        for row in store.state().agent_reviews.values():
            if (row["org_id"], row["assignee_id"], row["source_id"], row["purpose"]) == (
                    user.org_id, user.id, str(key), "consult_prep"):
                room, child = row["classroom_id"], row["child_id"]
                _target(user, room, child)
                rows = daily_records._rows(user.org_id, room, store.now().date())
                # 모의 서버는 바깥 AI를 부르지 않아 달라진 것(changes)은 비워 둔다.
                since = preparation.semester_start(store.now().date())
                sent = sorted((n for n in store.state().notes.values()
                               if n.child_id == child and n.status == "sent" and n.note_date >= since), key=lambda n: n.note_date)
                return dict(changes=None, notes=[dict(date=r["date"], text=mask_sensitive(r["content"]))
                                                 for r in story_lines((n.note_date, n.content) for n in sent)],
                            summaries=[], observations=[mask_sensitive(r["body"]) for r in reversed(rows)
                                                        if r["child_id"] == child][:3])
        store.deny(user)


def summary(user, key):
    with store._lock:
        note = store.state().consultation_notes.get(key)
        if (not note or note["created_by"] != user.id or note["org_id"] != user.org_id
                or note["booking_id"] or note["created_at"] < store.now() - notes.KEEP):
            store.deny(user)
        _target(user, note["classroom_id"], note["child_id"])
        return dict(status=note["status"], content=note["content"])


def submit(user, data):
    key = data.source_id(user)
    with store._lock:
        if data.consultation:
            _target(user, data.classroom_id, data.child_id)
        children = store.classroom_children(user, data.classroom_id)
        if data.child_id and not any(c.id == data.child_id for c in children):
            store.deny(user)
        if any(r["source_id"] == str(key) for r in store.state().agent_reviews.values()):
            return key
        if data.work_type == "consult_summary":
            require_transcript_consent(consultation_notes.child_guardians(user.org_id, data.child_id))
        stop = holds.classification(validate_proposal("inquiry", data.body, {}))
        if stop and stop.skip_worker:
            agent_reviews.add(user.org_id, data.classroom_id, store.director_of(user.org_id), "director_report",
                              "human", "inquiry", "staff_instruction", key, {"summary": stop.reason},
                              {stop.code: {"reason": stop.reason}} if stop.hold else None)
        elif data.work_type == "consult_summary":
            try:
                draft = preparation.text_draft(data.transcript, store.now().date(), mock=True)
            except ValueError:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE") from None
            store.state().consultation_notes[key] = dict(
                id=key, org_id=user.org_id, created_by=user.id, classroom_id=data.classroom_id, child_id=data.child_id,
                status="draft", content=draft["content"], ai_original=draft, created_at=store.now(),
                booking_id=None, audio_path=None)
            agent_reviews.add(user.org_id, data.classroom_id, user.id, "consult_summary", "consult_summary",
                              "consult_summary", "consult_summary", key, {})
        elif data.work_type == "consult_prep":
            review = agent_reviews.add(user.org_id, data.classroom_id, user.id, "director_report", "consult_prep",
                                       "consult_prep", "consult_prep", key, {"summary": "상담 준비 메모를 확인해 주세요."})
            store.state().agent_reviews[review]["child_id"] = data.child_id
        else:
            teacher = user.id if user.role == "teacher" else store.homeroom_teacher(data.classroom_id)
            agent_reviews.add(user.org_id, data.classroom_id, teacher, "reply_draft", "inquiry", "inquiry",
                              "staff_instruction", key, {"text": "교직원 문의 답변을 확인해 주세요."})
    return key
