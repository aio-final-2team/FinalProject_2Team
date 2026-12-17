"""공공 명단 갱신·QA 명단 연결은 일회용 DB에서만 시험해요."""

from app.core.pii_fields import read_value
from app.core.field_crypto import encrypt

from dataclasses import replace

from sqlalchemy import text

from app.core.onboarding import virtual_directory
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from tools.load_org_directory import read_directory, save_directory


def test_signup_onboarding_csv_upsert_preserves_claim_and_other_sources(seeded_db, tmp_path):
    path = tmp_path / "[가상] sample.csv"
    path.write_text("source_code,name,kind,address\nTEST01,[가상] 공공원,public_kindergarten,[가상] 가상로\n")
    rows = read_directory(path, "kindergarten")
    # 연결을 닫을 때 시험용 공공 명단과 선점 행을 함께 되돌려요.
    with seeded_db.connect() as connection:
        save_directory(connection, rows)
        connection.execute(text("INSERT INTO organizations(name,directory_id) VALUES ('[가상] 열린 원',:id)"),
                           {"id": rows[0]["id"]})
        save_directory(connection, [{**rows[0], "name": "[가상] 바뀐 이름"}])
        saved = connection.execute(text("SELECT * FROM org_directory WHERE id=:id"),
                                   {"id": rows[0]["id"]}).mappings().one()
        assert saved["name"] == "[가상] 바뀐 이름" and saved["loaded_at"]
        assert connection.scalar(text("SELECT count(*) FROM org_directory WHERE source='virtual'")) == 20
        assert connection.scalar(text("SELECT count(*) FROM organizations WHERE directory_id=:id"), {"id": saved["id"]}) == 1
        assert connection.scalar(text("SELECT count(*) FROM org_directory WHERE source='kindergarten' AND source_code='TEST01'")) == 1


def test_signup_onboarding_qa_seed_links_each_org_and_preserves_edits(seeded_db, monkeypatch, tmp_path):
    from db.seeds import qa_orgs
    from app.core import media
    settings = replace(qa_orgs.settings, qa_tools=True, qa_password="[TEST] QA password", media_dir=str(tmp_path))
    monkeypatch.setattr(qa_orgs, "settings", settings)
    monkeypatch.setattr(media, "settings", settings)
    with seeded_db.begin() as connection:
        qa_orgs.seed_qa_orgs(connection)
        for row in virtual_directory():
            linked = connection.scalar(text("SELECT directory_id FROM organizations WHERE id=:id"),
                                       {"id": row["organization_id"]}) if row["organization_id"] else None
            assert linked == row["id"] if row["organization_id"] else linked is None
        for org in QA_ORGS:
            child_id = qa_id(org["tag"], seed.CHILD)
            assert read_value(connection.scalar(text("SELECT birth_date FROM children WHERE id=:id"),
                                     {"id": child_id}), "children.birth_date") == seed.CHILDREN[0]["birth_date"]
        connection.execute(text('UPDATE children SET birth_date=:_pii_name WHERE id=:id'), {**({"id": qa_id("sj", seed.CHILD)}), '_pii_name': encrypt('2022-12-25', field='children.birth_date')})
        qa_orgs.seed_qa_orgs(connection)
        assert connection.scalar(text("SELECT count(*) FROM organizations WHERE directory_id IS NOT NULL")) == 6
        assert str(read_value(connection.scalar(text("SELECT birth_date FROM children WHERE id=:id"),
                                     {"id": qa_id("sj", seed.CHILD)}), "children.birth_date")) == "2022-12-25"
