"""복제한 사건 DB에서 포토 검토안과 동의 철회 전후의 원장을 대조해요."""

from dataclasses import replace

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_b import DESIGN, storage
from agents.compare.design_b.supervisor import supervise
from agents.compare.design_b.tools import Event, Toolbox
from agents.compare.worker import Trace, encode
from app.mock import seed
from tests.unit.test_compare_design_b_storage import engine as engine
from tests.unit.test_compare_design_b_tools import STAFF
from tools.eval_compare import run

SUN = replace(STAFF, classroom_id=str(seed.CLASS_SUN), teacher_id=str(seed.TEACHER_OTHER),
              now=STAFF.now.replace(day=8))


def _box(engine, actor="photo", scope=SUN):
    job = "photo" if actor == "photo" else "daily_note"
    event = Event("review", "[TEST] 오늘 사진을 검토해 주세요.", triggers=(job,), version=3)
    return Toolbox(scope, engine, event, Trace(actor, run.Offline))


def test_photo_review_draft_without_automatic_hold_for_ambiguity(engine):
    box = _box(engine)
    action = box.trace.model("GATHER").json("", encode(dict(jobs=["photo"], body=box.event.body,
                                                           tools=box.specs(), history=[])))
    rows = box.call(action["tool"], action["args"])
    card, = box.trace.cards
    assert card["kind"] == "needs_info" and card["status"] == "pending"
    assert all(word in card["draft"]["text"] for word in ("흐림", "모호", "공개 가능 후보"))
    assert card["draft"]["evidence_ids"] == [str(row["id"]) for row in rows]
    assert not box.trace.holds and not box.trace.reports
    with engine.connect() as conn:
        case = conn.execute(text("SELECT * FROM design_b.photo_cases")).one()
        assert (case.event_id, case.version, str(case.classroom_id), case.status) == ("review", 3, SUN.classroom_id, "done")
        assert [p["id"] for p in case.review] == card["draft"]["evidence_ids"]
        assert all("faces" not in p for p in case.review)


def test_withdrawal_replaces_candidate_and_reports_once_across_photo_tools(engine):
    box = _box(engine)
    assert box.call("photo_status", {})["publishable_count"] > 0
    storage.apply_action(engine, "face_withdrawn", SUN, [])
    rows = box.call("photo_results", {})
    stop = holds.photo_consent(rows)
    assert box.call("photo_status", {})["publishable_count"] == 0
    assert box.trace.holds == [dict(event_id="review", reason=stop.reason)]
    assert box.trace.reports == [{"event_id": "review", "from": "photo", "needed": "human", "reason": stop.reason}]
    card, = box.trace.cards
    assert "공개 동의 없음" in card["draft"]["text"] and "공개 가능 후보" not in card["draft"]["text"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status,draft FROM design_b.cards WHERE event_id='review'")).one() == (
            "pending", card["draft"])
        case = conn.execute(text("SELECT status,review FROM design_b.photo_cases")).one()
        assert case.status == "held" and not any(p["publishable"] for p in case.review)
        evidence = [str(i) for i in stop.evidence]
        assert evidence == [p["id"] for p in case.review if p["consent_missing"]]
        assert conn.execute(text("SELECT job,evidence FROM design_b.holds")).one() == ("photo", evidence)
        assert conn.execute(text("SELECT actor,job,source,status FROM design_b.dispatches")).one() == (
            "supervisor", "human", "photo", "reported")


def test_review_distinguishes_existing_posts_from_candidates_before_and_after_withdrawal(engine):
    box = _box(engine, scope=replace(SUN, now=SUN.now.replace(day=14)))
    rows = box.call("photo_results", {})
    card, = box.trace.cards
    assert {p["status"] for p in rows if p["publishable"]} == {"ready", "published"}
    for row, line in zip(rows, card["draft"]["text"].splitlines(), strict=True):
        assert ("이미 게시" in line) == (row["status"] == "published")
        assert ("공개 가능 후보" in line) == (row["status"] == "ready" and row["publishable"])
    assert not box.trace.holds and not box.trace.reports

    storage.apply_action(engine, "face_withdrawn", box.s, [])
    box.call("photo_status", {})
    assert box.trace.cards == [card] and card["status"] == "pending"
    assert len(box.trace.holds) == len(box.trace.reports) == 1
    with engine.connect() as conn:
        review = conn.scalar(text("SELECT review FROM design_b.photo_cases WHERE status='held'"))
        assert conn.scalar(text("SELECT draft FROM design_b.cards WHERE event_id='review'")) == card["draft"]
    assert {p["status"] for p in review if p["consent_missing"]} == {"ready", "published"}
    for item, line in zip(review, card["draft"]["text"].splitlines(), strict=True):
        assert item["label"] in line
        if item["consent_missing"]:
            assert "공개 동의 없음" in line and "공개 가능 후보" not in line
            if item["status"] == "published":
                assert "이미 게시" in line and "공개를 중단해 주세요" in line
            else:
                assert "이미 게시" not in line and "공개를 보류해 주세요" in line
        elif item["publishable"] and item["status"] == "ready":
            assert "공개 가능 후보" in line


def test_note_status_is_read_only_and_photo_status_scopes_h4_to_selected_photos(engine):
    storage.apply_action(engine, "face_withdrawn", SUN, [])
    note = _box(engine, "note")
    assert note.call("photo_status", {})["photo_count"] > 0
    assert not note.trace.cards and not note.trace.holds and not note.trace.reports
    with engine.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM design_b.photo_cases"))
        missing = conn.scalars(text("""
            SELECT id::text FROM design_b.photo_review_queue
            WHERE classroom_id=:class AND taken_on=:today AND consent_missing ORDER BY id
        """), note.params).all()
    box = _box(engine, scope=replace(SUN, photo_ids=tuple(missing)))
    assert box.call("photo_status", {})["photo_count"] == len(missing)
    assert box.trace.holds and box.trace.reports[0]["needed"] == "human"
    assert box.trace.cards[0]["draft"]["evidence_ids"] == missing

    event = replace(box.event, id="withdrawn")
    row = supervise(DESIGN, event, box.s, engine, run.Offline)
    assert row["reports"] == row["escalations"] and len(row["escalations"]) == 1
    assert row["escalations"][0]["needed"] == "human" and not row["handoffs"]
    assert len(row["holds"]) == len(row["cards"]) == 1 and not row["failures"]
