"""[TEST] 실제 업로드와 측정 도구가 선택한 사진 묶음만 한 번 검토한다."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core import media, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.photos import class_photos, review
from tests.integration.db.test_class_photos import complete_photo_roster
from tests.integration.db.test_pr2fix_b import DAY, analyze, design, revoke, teacher as teacher
from tests.integration.db.test_r2fix_e import recheck, reviews_for
from tools.eval_compare import real


def upload_batch(teacher, count):
    data = seed.profile_photo(seed.CHILD).read_bytes()
    return [p["id"] for p in class_photos.create(
        teacher, seed.CLASS_STAR, DAY, [(data, media.inspect(data), None)] * count)]


def photo_reviews(engine):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT d.source_id,d.incident_id,r.id,r.kind,r.payload,r.input_version
            FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE d.source_kind='photo' ORDER BY r.created_at,r.id
        """)).mappings().all()


def test_upload_batch_waits_for_members_and_excludes_separate_upload(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    first, second = upload_batch(teacher, 2)
    separate, = upload_batch(teacher, 1)
    design(monkeypatch, "legacy")
    analyze(monkeypatch, teacher, second, seed.CHILD)
    waiting = photo_reviews(seeded_db)
    analyze(monkeypatch, teacher, separate, seed.CHILD)
    analyze(monkeypatch, teacher, first, seed.CHILD)
    rows = photo_reviews(seeded_db)
    assert len(rows) == 2
    assert not waiting
    grouped = {r.source_id: r for r in rows}
    assert set(grouped) == {str(first), str(separate)}
    assert set(grouped[str(first)].payload["evidence_ids"]) == {str(first), str(second)}
    assert len(grouped[str(first)].payload["text"].splitlines()) == 2
    assert grouped[str(separate)].payload["evidence_ids"] == [str(separate)]
    assert grouped[str(first)].incident_id == first
    with seeded_db.begin() as conn:
        for pid in (second, first, separate):
            photo = conn.execute(text("SELECT * FROM class_photos WHERE id=:id"), dict(id=pid)).mappings().one()
            review.finish(conn, photo, teacher.id)
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE seq IS NOT NULL")) == 2
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE status<>'done'"))
    assert photo_reviews(seeded_db) == rows
    old, = reviews_for(teacher, first)
    recheck(teacher, old)
    # 얼굴 확인 이력을 늘리지 않고 반 전원의 얼굴 동의를 갖춰요.
    complete_photo_roster(("db", None))
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [second])
    assert entry.sweep(datetime.now(KST), "api") == 1
    current, = reviews_for(teacher, first)
    assert current["id"] == old["id"] and "사진 2" in current["reason"] and "게시 중" in current["reason"]


def test_legacy_upload_batch_keeps_photo_responses_after_switch(teacher, seeded_db, monkeypatch):
    first, second = upload_batch(teacher, 2)
    design(monkeypatch, "a")
    for pid in (second, first):
        analyze(monkeypatch, teacher, pid, seed.CHILD)
    complete_photo_roster(("db", None))
    assert class_photos.publish(teacher, seed.CLASS_STAR, DAY, [first, second]) == {"photo_ids": [first, second]}
    assert {p["id"] for p in class_photos.parent_list(users.get_user(seed.PARENT))["items"]} == {first, second}
    assert not photo_reviews(seeded_db)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))


@pytest.mark.parametrize(("count", "blurry", "published", "withdrawn"), [
    (2, True, False, True), (3, True, False, False),
    (2, False, True, False), (4, True, False, True),
])
def test_measurement_submits_one_selected_batch(teacher, seeded_db, monkeypatch, count, blurry, published, withdrawn):
    ids = upload_batch(teacher, count)
    separate, = upload_batch(teacher, 1)
    for pid in (*ids, separate):
        analyze(monkeypatch, teacher, pid, seed.CHILD)
    if published:
        complete_photo_roster(("db", None))
        class_photos.publish(teacher, seed.CLASS_STAR, DAY, ids[:1])
    if blurry:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE class_photos SET status='blurry',blur_score=20 WHERE id=:id"), dict(id=ids[-1]))
    if withdrawn:
        revoke(seed.PARENT, "child_face")
    design(monkeypatch, "a")
    target = SimpleNamespace(org_id=str(seed.ORG), classroom_id=str(seed.CLASS_STAR), teacher_id=str(teacher.id),
                             child_id=None, photo_ids=tuple(map(str, ids)))
    for _ in range(2):
        assert real._submit("photo", None, target, None)
    rows = photo_reviews(seeded_db)
    cards = [r for r in rows if r.kind == "needs_info"]
    assert len(cards) == 1
    card, = cards
    assert card.source_id == str(ids[0])
    assert set(card.payload["evidence_ids"]) == set(map(str, ids))
    assert len(card.payload["text"].splitlines()) == count
    assert ("흐림" in card.payload["text"]) == blurry
    assert ("게시 중" in card.payload["text"]) == published
    assert ("공개 동의 없음" in card.payload["text"]) == withdrawn
    assert len([r for r in rows if r.kind == "director_report"]) == int(withdrawn)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE seq IS NULL")) == 1
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE seq IS NOT NULL")) == 1
        holds = conn.execute(text("SELECT code,evidence FROM agent_holds")).all()
        assert holds == [("H4", list(map(str, sorted(ids))))] if withdrawn else not holds
        assert conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), dict(id=separate)) == "ready"
