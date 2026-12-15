"""[TEST] tools/test_db.sh의 격리 DB에서 python -m pytest db/seeds/test_fill.py 로 검사해요."""
from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import media
from app.core.constants import CONSENT_VERSION
from app.core.consents import required_items
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from app.modules.documents import embedding
from db.seeds import qa_orgs
from db.seeds.care_notes import seed_care_notes
from db.seeds.documents import seed_documents
from db.seeds.fill import fill_existing
from tests import conftest

alembic_config, db_engine, seeded_db = conftest.alembic_config, conftest.db_engine, conftest.seeded_db


def test_standin_dates_and_vectors_skip_uploads_and_edits(seeded_db, monkeypatch):
    monkeypatch.setattr(embedding, "embed", lambda rows: [[1.] + [0.] * 1023 for _ in rows])
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM documents WHERE effective_from IS NOT NULL")) == 3
        seed_documents(c)
        c.execute(text("UPDATE documents SET effective_from=NULL WHERE status='superseded'"))
        c.execute(text("UPDATE documents SET effective_from='2025-01-01' WHERE id=:id"), {"id": seed.NOTICE})
        c.execute(text("UPDATE documents SET source='uploaded' WHERE id=:id"), {"id": seed.MENU})
        fill_existing(c)
        monkeypatch.setattr(embedding, "embed", lambda rows: pytest.fail("이미 채운 벡터 재계산"))
        fill_existing(c)
        assert c.scalar(text("SELECT effective_from=(created_at AT TIME ZONE 'Asia/Seoul')::date "
                             "FROM documents WHERE id=:id AND status='superseded'"), {"id": seed.OLD_NOTICE})
        assert c.scalar(text("SELECT effective_from='2025-01-01' FROM documents WHERE id=:id"), {"id": seed.NOTICE})
        assert c.execute(text("SELECT d.id,effective_from FROM documents d JOIN document_chunks c "
                              "ON d.id=c.document_id WHERE embedding IS NULL")).all() == [(seed.MENU, None)]


def test_care_category_and_replay_preserve_decisions(seeded_db):
    with seeded_db.begin() as c:
        seed_care_notes(c)
        assert c.scalar(text("SELECT count(*) FROM memories WHERE structured->>'category'='알레르기' "
                             "AND confirm_status='confirmed'")) == 12
        assert c.scalar(text("SELECT count(*) FROM memories WHERE NOT structured ? 'category'")) == 15
        c.execute(text("UPDATE memories SET structured=jsonb_set(structured,'{category}','\"건강\"') "
                       "WHERE owner_id=:owner AND structured ? 'category'"), {"owner": seed.PARENT})
        c.execute(text("UPDATE memories SET content='', structured='{}', deleted_at=now() WHERE owner_id=:owner"),
                  {"owner": seed.PARENT_OTHER})
        c.execute(text("UPDATE memories SET content='', structured='{}', confirm_status='discarded' "
                       "WHERE confirm_status='pending' AND deleted_at IS NULL"))
        before = c.execute(text("SELECT * FROM memories ORDER BY id")).all()
        seed_care_notes(c)
        assert c.execute(text("SELECT * FROM memories ORDER BY id")).all() == before


def test_guardians_only_for_missing_fixture_links(seeded_db):
    with seeded_db.begin() as c:
        children = [row["id"] for row in seed.CHILDREN if not row["guardian_ids"]]
        c.execute(text("INSERT INTO events(org_id,actor_type,action,detail) VALUES "
                       "(:org,'system','photo_scope_changed',jsonb_build_object('withdrawn',true,'child_id',CAST(:id AS text)))"),
                  {"org": seed.ORG, "id": children[0]})
        fill_existing(c)
        fill_existing(c)
        assert c.execute(text("SELECT g.child_id,count(*) FROM child_guardians g JOIN user_consents s "
                              "ON g.user_id=s.user_id WHERE s.terms_version=:v AND g.child_id=ANY(:ids) GROUP BY 1"),
                         {"v": CONSENT_VERSION, "ids": children}).all() == [(children[1], len(required_items("parent")))]


def test_existing_qa_org_fills_only_missing_values(seeded_db, monkeypatch, tmp_path):
    org = QA_ORGS[1]
    settings = replace(qa_orgs.settings, qa_tools=True, qa_password="[TEST] password", media_dir=str(tmp_path))
    monkeypatch.setattr(qa_orgs, "settings", settings)
    monkeypatch.setattr(media, "settings", settings)
    args = {"org": qa_id(org["tag"], seed.ORG), "child": qa_id(org["tag"], seed.CHILD)}
    with seeded_db.begin() as c:
        source = qa_orgs.template(c)
        from db.seeds.history import FEED_FILES
        posts = {p["post_id"] for p in source["feed_photos"] if p["id"] in FEED_FILES}
        legacy = dict(source, class_photos=[], class_photo_faces=[], feed_comments=[], feed_likes=[],
                      feed_posts=[p for p in source["feed_posts"] if p["id"] not in posts],
                      feed_photos=[p for p in source["feed_photos"] if p["id"] not in FEED_FILES],
                      feed_photo_children=[r for r in source["feed_photo_children"] if r["photo_id"] not in FEED_FILES])
        keep = source["daily_note_inputs"][0]
        legacy.update(daily_note_inputs=[keep], daily_notes=[], events=[], notifications=[],
                      cards=[r for r in source["cards"] if r["subject_type"] != "daily_note_batch"])
        qa_orgs.populate(c, org, legacy)
        c.execute(text("UPDATE documents SET effective_from=NULL WHERE org_id=:org AND status='superseded'"), args)
        c.execute(text("UPDATE children SET birth_date=NULL WHERE org_id=:org"), args)
        c.execute(text("UPDATE children SET birth_date='2022-12-25' WHERE id=:child"), args)
        c.execute(text("UPDATE memories SET structured=(structured-'category') || '{\"keep\": true}'::jsonb "
                       "WHERE org_id=:org AND kind='care_note'"), args)
        c.execute(text("DELETE FROM staff_busy_blocks WHERE org_id=:org"), args)
        for _ in range(2):
            fill_existing(c, org, qa_password=settings.qa_password)
            qa_orgs.fill_legacy_history(c, org, source)
        expected = sum(n["input_id"] != keep["id"] for n in source["daily_notes"])
        assert c.scalar(text("SELECT count(*) FROM daily_notes WHERE org_id=:org"), args) == expected
        assert c.scalar(text("SELECT count(*) FROM feed_photos WHERE org_id=:org"), args) == len(source["feed_photos"])
        assert c.scalar(text("SELECT count(*) FROM class_photos WHERE org_id=:org"), args) == len(source["class_photos"])
        assert c.scalar(text("SELECT count(*) FROM staff_busy_blocks WHERE org_id=:org"), args) == 40
        assert c.scalar(text("SELECT count(*) FROM documents WHERE org_id=:org AND effective_from IS NULL"), args) == 0
        assert c.scalar(text("SELECT count(*) FROM children WHERE org_id=:org AND birth_date IS NULL"), args) == 0
        assert c.scalar(text("SELECT birth_date='2022-12-25' FROM children WHERE id=:child"), args)
        assert c.scalar(text("SELECT count(*) FROM memories WHERE org_id=:org AND structured ? 'keep' "
                             "AND structured->>'category'='알레르기'"), args) == 12
        assert c.scalar(text("SELECT count(*) FROM memories WHERE org_id=:org"), {"org": seed.ORG}) == 0
