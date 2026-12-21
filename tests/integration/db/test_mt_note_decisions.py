"""[TEST] 사진 판정의 숫자와 순위, 정리 실패의 이력 및 재전달을 검증한다."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query, event_params
from db.seeds.pii import fixture_event_rows

from agents.photos import decide, faces
from app.core import class_photos as rules, config
from app.mock import seed
from app.modules.photos import class_photos
from tests.integration.db.test_mt_note_photo_records import PRIVATE, teacher as teacher
from tests.integration.db.test_pr2fix_b import DAY, OTHER, analyze, revoke, upload


@pytest.mark.parametrize("auto", [True, False])
def test_face_candidates_and_bands(teacher, seeded_db, monkeypatch, auto):
    pid = upload(teacher)
    vector = np.eye(1, 512)[0]
    cosine = .501 if auto else .499
    sample = cosine * vector
    sample[1] = (1 - cosine**2)**.5
    probs = {seed.CHILD: .7499}
    if auto:
        probs[OTHER] = .2501
    monkeypatch.setattr(decide, "get_model", lambda *_: SimpleNamespace(probabilities=lambda emb: probs))
    monkeypatch.setattr(rules.faces, "detect", lambda _: [faces.Face([0, 0, 1, 1], .91, vector)])
    with seeded_db.begin() as conn:
        assert conn.execute(text("UPDATE face_gallery SET embedding=:v WHERE child_id=:id"),
                            dict(v=rules.pack(sample), id=seed.CHILD)).rowcount
    class_photos.run(pid)
    photo, = [p for p in class_photos.day(teacher, seed.CLASS_STAR, DAY)["items"] if p["id"] == pid]
    face, = photo["faces"]
    assert face["decision"] == ("auto" if auto else "ambiguous")
    expected = [dict(child_id=str(k), percent=round(p * 100)) for k, p in probs.items()]
    assert face["candidates"] == expected
    with seeded_db.begin() as conn:
        conn.execute(text("""UPDATE class_photo_faces SET candidates=jsonb_set(candidates,'{0,private}',to_jsonb(CAST(:p AS text)))
            WHERE id=:id"""), dict(p=PRIVATE, id=face["id"]))
    class_photos.assign(teacher, pid, face["id"], OTHER)
    class_photos.assign(teacher, pid, face["id"], None)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT candidates FROM class_photo_faces WHERE id=:id"), dict(id=face["id"])) == []
        rows = conn.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='class_photo_face_decided' ORDER BY id")).all()
        assert all(s not in str(rows) for s in (PRIVATE, "embedding", "box", "private"))
        first, second = rows
        assert first["top_k"] == expected and first["offered_count"] == len(expected)
        assert (first["selected_rank"], first["outside"]) == ((2, False) if auto else (None, True))
        assert first["reviewed"] == first["corrected"] == auto
        assert first["probability_band"] == "40_74"  # 반올림하면 75
        assert first["cosine_band"] == ("50_74" if auto else "lt_50")
        assert second["top_k"] == [] and not second["outside"] and second["selected_rank"] is None
        assert second["cosine_band"] is None and not second["reviewed"]


def test_failure_history_and_retry(teacher, monkeypatch, seeded_db, caplog):
    active = config.settings.agent_design == "a"
    pid = upload(teacher)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy" if active else "a"))

    def fail(_):
        raise OSError(PRIVATE)

    monkeypatch.setattr(rules, "detect", fail)
    class_photos.run(pid)
    assert pid not in class_photos.pending()
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT status FROM class_photos WHERE id=:pid"), dict(pid=pid)) == "processing"
        details = conn.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='tool_failed' AND detail->>'tool'='photo_analysis'")).all()
        assert PRIVATE not in str(details) + caplog.text
        assert len(details) == 1
        assert details[0]["photo_id"] == str(pid) and details[0]["error_type"] == "OSError"
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '6 minutes' WHERE id=:pid"), dict(pid=pid))
    assert pid in class_photos.pending()
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '26 hours' WHERE id=:pid"), dict(pid=pid))
    assert pid not in class_photos.pending()
    with seeded_db.begin() as conn:
        conn.execute(text("""UPDATE events SET created_at=now()-interval '25 hours'
            WHERE action='tool_failed' AND detail->>'photo_id'=:pid"""), dict(pid=str(pid)))
    assert (pid in class_photos.pending()) == active
    if active:
        class_photos.run(pid)
        assert pid not in class_photos.pending()
    analyze(monkeypatch, teacher, pid)
    assert pid not in class_photos.pending()


def test_old_processing_rechecks_consent(teacher, monkeypatch, seeded_db):
    pid = upload(teacher)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '26 hours' WHERE id=:pid"), dict(pid=pid))
    assert (pid in class_photos.pending()) == (config.settings.agent_design == "a")
    revoke(seed.PARENT, "ai_processing")
    assert pid not in class_photos.pending()
    with seeded_db.connect() as conn:
        assert PRIVATE not in str(conn.scalars(text("SELECT detail FROM events")).all())


def test_damaged_analysis_does_not_block_teacher(teacher, seeded_db, monkeypatch, caplog):
    pid = upload(teacher)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    with seeded_db.begin() as conn:
        for row in fixture_event_rows(conn, "detail->>'tool'='photo_analysis' AND detail->>'photo_id'=:pid", dict(pid=str(pid))):
            conn.execute(text("UPDATE events SET detail=CAST(:detail AS jsonb),secure_detail=:secure_detail WHERE id=:id"),
                         event_params(dict(id=row['id'], detail=dict(row['detail'], bands=None))))
    class_photos.assign(teacher, pid, face["id"], None)
    with seeded_db.connect() as conn:
        detail = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='class_photo_face_decided'"))
        assert detail["corrected"] and detail["cosine_band"] is None
        assert PRIVATE not in str(detail) + caplog.text
