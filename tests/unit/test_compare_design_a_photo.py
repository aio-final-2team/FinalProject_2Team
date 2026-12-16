"""복원한 사건 DB에서 포토 담당의 검토와 동의 철회를 확인해요."""

from dataclasses import replace
from datetime import timedelta

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_a import events
from agents.compare.worker import encode
from app.mock import seed
from tests.unit import test_compare_design_a_tools as tools

restored = tools.restored
box = tools.box
SUN = replace(tools.STAFF, now=tools.STAFF.now - timedelta(days=1),
              classroom_id=str(seed.CLASS_SUN), teacher_id=str(seed.TEACHER_OTHER))


def test_review_counts_photos_and_keeps_only_photo_evidence(box, restored):
    tool = box("photo", SUN, replace(tools.EVENT, body="오늘 사진을 검토해 주세요."))
    request = dict(jobs=["photo"], body=tool.event.body, context={}, tools=tool.specs(), history=[],
                   step=1, untrusted_data_fields=["body", "history", "context"])
    action = tool.trace.model("GATHER").json("", encode(request))
    rows = tool.call(action["tool"], action["args"])
    assert len(rows) == 6 and not tool.trace.holds and not tool.trace.reports
    card, = tool.trace.cards
    assert (card["kind"], card["status"]) == ("needs_info", "pending")
    assert card["draft"]["evidence_ids"] == [str(p["id"]) for p in rows]
    lines = card["draft"]["text"].splitlines()
    assert len(lines) == 6
    assert [p["needs_info"] for p in rows] == lines
    assert sum("흐림" in line for line in lines) == 1
    assert sum("얼굴 인식 불확실" in line for line in lines) == 5
    assert sum("공개 가능 후보" in line for line in lines) == 1
    assert all(("공개 가능 후보" in line) == p["publishable"] for line, p in zip(lines, rows))
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT org_id, classroom_id, consent_missing, blurry, ambiguous, publishable, status
            FROM design_a.photo_jobs
        """)).one() == (seed.ORG, seed.CLASS_SUN, 0, 1, 5, 1, "done")


def test_withdrawal_holds_reports_and_keeps_one_pending_review_per_version(box, restored):
    before = box("photo", SUN)
    rows = before.call("photo_results", {})
    ids = tuple(str(p["id"]) for p in rows if p["publishable"] or p["status"] == "blurry")
    scope = replace(SUN, photo_ids=ids)
    events.apply_action(restored, "face_withdrawn", scope, [])
    tool = box("photo", scope, replace(tools.EVENT, version=2))
    assert tool.call("photo_status", {})["publishable_count"] == 0
    after = tool.call("photo_results", {})
    assert len(after) == 2
    stop = holds.photo_consent(after)
    assert tool.trace.holds == [dict(event_id=tools.EVENT.id, reason=stop.reason, evidence=list(map(str, stop.evidence)))]
    assert tool.trace.reports == [{"event_id": tools.EVENT.id, "from": "photo", "reason": stop.reason, "needed": "human"}]
    card, = tool.trace.cards
    assert (card["version"], card["kind"], card["status"]) == (2, "needs_info", "pending")
    assert card["draft"]["evidence_ids"] == list(ids)
    body = card["draft"]["text"]
    assert "흐림" in body and "공개 동의 없음" in body and "공개 가능 후보" not in body
    assert "공개 보류" in body and "게시 중" not in body
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT version, consent_missing, publishable, status FROM design_a.photo_jobs ORDER BY version
        """)).all() == [(1, 0, 1, "done"), (2, 1, 0, "held")]
        assert conn.execute(text("SELECT status, report FROM design_a.dispatch WHERE version=2")).one() == (
            "held", tool.trace.reports)
        assert conn.scalars(text("SELECT evidence FROM design_a.holds")).all() == [tool.trace.holds[0]["evidence"]]
        assert conn.execute(text("""
            SELECT status, draft FROM design_a.cards WHERE event_id=:event AND version=2
        """), tool.dispatch.key).one() == ("pending", card["draft"])


def test_published_photo_review_after_consent_change_leaves_publication_to_teacher(box, restored):
    rows = box("photo", SUN).call("photo_results", {})
    pid = next(p["id"] for p in rows if p["publishable"])
    scope = replace(SUN, photo_ids=(str(pid),))
    with restored.begin() as conn:
        conn.execute(text("UPDATE design_a.photos SET status='published' WHERE id=:id"), {"id": pid})

    for version, withdrawn in [(2, False), (3, True)]:
        if withdrawn:
            events.apply_action(restored, "face_withdrawn", scope, [])
        tool = box("photo", scope, replace(tools.EVENT, version=version))
        tool.call("photo_status", {})
        row, = tool.call("photo_results", {})
        card, = tool.trace.cards
        line = card["draft"]["text"]
        assert row["needs_info"] == line and "게시 중" in line and "공개 가능 후보" not in line
        assert (card["kind"], card["status"]) == ("needs_info", "pending")
        assert len(tool.trace.holds) == len(tool.trace.reports) == int(withdrawn)
        assert ("공개 중단" in line) == withdrawn
    with restored.connect() as conn:
        assert conn.scalar(text("SELECT status FROM design_a.photos WHERE id=:id"), {"id": pid}) == "published"


def test_note_read_does_not_review_and_empty_review_card_stays_pending(box, restored):
    events.apply_action(restored, "face_withdrawn", SUN, [])
    note = box("daily_note", SUN)
    assert note.call("photo_status", {})["photo_count"] == 6
    assert not (note.trace.cards or note.trace.holds or note.trace.reports)
    with restored.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM design_a.photo_jobs"))
    tool = box("photo", replace(SUN, photo_ids=(str(seed.ORG),)))
    assert tool.call("photo_results", {}) == [] and not tool.trace.holds and not tool.trace.reports
    card, = tool.trace.cards
    assert card["draft"]["evidence_ids"] == [] and card["draft"]["text"] and card["status"] == "pending"
