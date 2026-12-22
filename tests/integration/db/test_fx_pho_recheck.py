"""[TEST] 같은 사진의 재점검 결과를 교사와 원장 검토 목록에서 확인한다."""

from datetime import datetime

import pytest
from sqlalchemy import text

from app.api.schemas.agent_reviews import ReviewDecision
from app.core import users
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry, review_actions
from app.modules.photos import class_photos, review
from tests.integration.db.test_class_photos import complete_photo_roster
from tests.integration.db.test_pr2fix_b import DAY, analyze, design, teacher as teacher, upload
from tests.integration.db.test_r2fix_e import recheck, reviews_for


def test_second_access_loss_after_director_confirmation(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    director = users.get_user(seed.DIRECTOR)
    now = datetime.now(KST)

    def set_active(active):
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE users SET is_active=:active WHERE id=:id"), dict(active=active, id=teacher.id))

    def handoff():
        row, = reviews_for(teacher, pid)
        recheck(teacher, row)
        set_active(False)
        assert entry.sweep(now, "api") == 1
        reports = [r for r in reviews_for(director, pid) if r["kind"] == "director_report"]
        assert len(reports) == 1
        return reports[0]

    first = handoff()
    recheck(director, first)
    assert entry.sweep(now, "api") == 1
    report, = [r for r in reviews_for(director, pid) if r["kind"] == "director_report"]
    confirmation = ReviewDecision(version=report["version"], action="confirm")
    review_actions.decide(director, report["id"], confirmation)
    assert all(r["kind"] != "director_report" for r in reviews_for(director, pid))

    set_active(True)
    second = handoff()
    assert second["id"] == first["id"] and second["version"] == confirmation.version + 2
    assert second["allowed_actions"] == ["confirm", "recheck"]
    assert second["reason"] == first["reason"]
    # 첫 확인의 재전송은 두 번째 보고를 닫지 않는다.
    review_actions.decide(director, report["id"], confirmation)
    assert entry.sweep(now + entry.INTERVAL, "api") == 0
    assert second in reviews_for(director, pid)
    recheck(director, second)
    assert entry.sweep(now + entry.INTERVAL, "api") == 1


def test_published_photo_refreshes_open_review(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    class_photos.assign(teacher, pid, face["id"], seed.CHILD)
    old, = reviews_for(teacher, pid)
    assert "공개 가능 후보" in old["reason"]
    recheck(teacher, old)
    design(monkeypatch, "legacy")
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])
    now = datetime.now(KST)
    assert entry.sweep(now, "api") == 1
    current, = reviews_for(teacher, pid)
    assert "게시 중" in current["reason"] and "공개 가능 후보" not in current["reason"]
    assert current["id"] == old["id"] and current["version"] == old["version"] + 2
    with pytest.raises(ApiError, match="CARD_VERSION_CONFLICT"):
        review_actions.decide(teacher, old["id"], ReviewDecision(version=old["version"] + 1, action="confirm"))

    # 내용이 같으면 사람의 재점검 결정만 한 번 센다.
    recheck(teacher, current)
    assert entry.sweep(now + entry.INTERVAL, "api") == 1
    assert reviews_for(teacher, pid) == [dict(current, version=current["version"] + 1)]


def test_legacy_photo_stays_out_of_reviews_after_switch(teacher, monkeypatch):
    design(monkeypatch, "legacy")
    pid = upload(teacher)
    design(monkeypatch, "a")
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    complete_photo_roster(("db", None))
    assert class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid]) == {"photo_ids": [pid]}
    assert entry.sweep(datetime.now(KST), "api") == 0
    assert reviews_for(teacher, pid) == []


def test_recheck_keeps_all_photos_selected_for_one_child(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    first, second = upload(teacher), upload(teacher)
    for pid in (first, second):
        analyze(monkeypatch, teacher, pid, seed.CHILD)
    selected = dict(org_id=seed.ORG, id=first, classroom_id=seed.CLASS_STAR,
                    child_id=seed.CHILD, photo_ids=(first, second))
    with seeded_db.begin() as conn:
        review.finish(conn, selected, teacher.id, version=2)
    old, = reviews_for(teacher, first)
    assert "사진 2" in old["reason"]
    recheck(teacher, old)
    # 재점검할 묶음과 검토 이력을 유지하며 반 전원의 얼굴 동의를 갖춰요.
    complete_photo_roster(("db", None))
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [second])
    assert entry.sweep(datetime.now(KST), "api") == 1
    current, = reviews_for(teacher, first)
    assert current["id"] == old["id"]
    assert "사진 2" in current["reason"] and "게시 중" in current["reason"]
    with seeded_db.connect() as conn:
        ids = conn.scalar(text("SELECT payload->'evidence_ids' FROM agent_reviews WHERE id=:id"), dict(id=old["id"]))
        assert ids == [str(first), str(second)]
