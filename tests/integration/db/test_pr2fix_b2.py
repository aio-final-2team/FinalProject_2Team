"""[TEST] 지정한 아이의 포토 검토와 일반 반 사진 검토의 저장 범위."""

from db.seeds.pii import seed_text


from datetime import date
import json
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import text

from agents.compare.design_a.events import apply_action
from app.mock import seed
from app.modules.photos import ports, review
from tools.eval_compare import score, seed_extra

FOLDER = Path("data/evaluation/agent_compare/2026-12-16-150")


@pytest.fixture
def photos(monkeypatch, request):
    # 현재 기본 명부에서 빠진 동결 시드의 햇님반 네 가족만 복원한다.
    parents, children = [], []
    for n in range(1, 5):
        parent = seed.demo_id(f"45{n:02d}")
        parents.append(dict(id=parent, role="parent", login_id=f"parent-c5-{n}", display_name=f"[TEST] 보호자 {n}"))
        children.append(dict(id=seed.demo_id(f"55{n:02d}"), classroom_id=seed.CLASS_SUN, birth_date=date(2021, 1, n),
                             display_name=f"[TEST] 아이 {n}", guardian_ids=[parent]))
    monkeypatch.setattr(seed, "USERS", seed.USERS + parents)
    monkeypatch.setattr(seed, "CHILDREN", seed.CHILDREN + children)
    seeded_db = request.getfixturevalue("seeded_db")
    rows = json.loads((FOLDER / "parts/b6/seed/rows.json").read_text())
    cases = score.contracts(FOLDER)
    ids = {pid for key in ("P05", "P08") for pid in cases[key]["event"][0]["scope"]["photo_ids"]}
    with seeded_db.begin() as conn:
        seed_extra.insert_rows(conn, {
            "class_photos": [p for p in rows["class_photos"] if p["id"] in ids],
            "class_photo_faces": [f for f in rows["class_photo_faces"] if f["photo_id"] in ids],
        })
    return seeded_db


@pytest.mark.parametrize("case_id", ["P05", "P08"])
def test_photo_review_keeps_selected_child(photos, case_id):
    case = score.contracts(FOLDER)[case_id]
    event, = case["event"]
    target = event["scope"]
    apply_action(photos, event.get("action"), None, [])
    teacher, child = UUID(target["teacher_id"]), UUID(target["child_id"])
    ids = tuple(map(UUID, target["photo_ids"]))
    with photos.begin() as conn:
        photo = conn.execute(text("SELECT * FROM class_photos WHERE id=:id"), dict(id=ids[0])).mappings().one()
        selected = dict(photo, child_id=child, photo_ids=ids)
        incident, _ = review.enqueue(conn, selected, teacher)
        for _ in range(2):
            review.finish(conn, selected, teacher)
        row, = conn.execute(seed_text(conn, """
            SELECT d.child_id AS assigned, r.child_id, r.payload, r.status, h.code, h.evidence
            FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            LEFT JOIN agent_holds h ON h.dispatch_id=d.id
            WHERE r.kind='needs_info' AND d.source_kind='photo'
        """, reads=('agent_reviews.payload', 'agent_holds.evidence')))
        assert row.child_id == row.assigned == incident.scope.child_id == child
        assert row.status == "pending"
        assert row.payload["evidence_ids"] == [group[0] for group in case["evidence_ids"]["main.needs_info"]]
        assert not score.card_errors(case, case["expected_cards"][0], {
            "event_id": event["id"], "kind": "needs_info", "draft": row.payload,
        }, "".join(row.payload["text"].split()))
        if case["expect_hold"]:
            assert (row.code, row.evidence) == ("H4", [str(ids[1])])
            assert conn.scalar(text("SELECT child_id FROM agent_reviews WHERE kind='director_report'")) == child
        else:
            assert row.code is None
            daily = ports.child_photos(conn, seed.ORG, incident.scope, photo["taken_on"])
            assert ids[1] not in {p["id"] for p in daily}
            conn.execute(text("DELETE FROM user_consents WHERE user_id=:parent AND item='child_face'"),
                         dict(parent=seed.demo_id("4501")))
            assert not ports.photo_results(conn, seed.ORG, incident.scope, ids)


def test_class_review_does_not_infer_child_from_single_face(photos):
    with photos.begin() as conn:
        photo = conn.execute(text("SELECT * FROM class_photos ORDER BY created_at LIMIT 1")).mappings().one()
        with pytest.raises(PermissionError):
            review.enqueue(conn, dict(photo, child_id=seed.CHILD), seed.DIRECTOR)
        review.enqueue(conn, photo, photo["uploaded_by"])
        review.finish(conn, photo, photo["uploaded_by"])
        assert conn.execute(text("SELECT child_id FROM agent_reviews WHERE kind='needs_info'")).scalar_one() is None
