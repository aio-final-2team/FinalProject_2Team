import json
from pathlib import Path
from sqlalchemy import text
from app.maintenance import withdraw_child, after_restore, media_sweep
from app.mock import seed
from tests.integration.db.test_maintenance import SOLO, SHARED
from tests.integration.db.test_purge import files


def test_restore(files, seeded_db):
    k = dict(child=seed.CHILD, org=seed.ORG, solo=SOLO, shared=SHARED, owner=seed.TEACHER, req=seed.REQUEST_COUGH)
    for key in ("solo","shared"):
        (files / f"{k[key]}.jpg").write_bytes(b"[TEST]")
    with seeded_db.begin() as c:
        def sql(q):
            return c.execute(text(q),k)
        k["card"]=sql("""INSERT INTO cards(org_id,request_id,kind,status)
                         VALUES (:org,:req,'reply_draft','done') RETURNING id""").scalar()
        k["memory"]=sql("""INSERT INTO memories(org_id,owner_id,kind,content,source_card_id)
                           VALUES(:org,:owner,'preference','[TEST]',:card) RETURNING id""").scalar()
        def snapshot():
            return dict(solo=sql("SELECT count(*) FROM feed_photos WHERE id=:solo").scalar(),
                        group_photo=sql("SELECT count(*) FROM feed_photos WHERE id=:shared").scalar(),
                        group_tag=sql("SELECT count(*) FROM feed_photo_children WHERE photo_id=:shared AND child_id=:child").scalar(),
                        guardians=sql("SELECT count(*) FROM child_guardians WHERE child_id=:child").scalar(),
                        memory_text=sql("SELECT count(*) FROM memories WHERE id=:memory AND content<>''").scalar(),
                        memory_rows=sql("SELECT count(*) FROM memories WHERE id=:memory").scalar(),
                        solo_file=int((files/f"{SOLO}.jpg").exists()),group_file=int((files/f"{SHARED}.jpg").exists()))
        out={"before":snapshot()}
        since=sql("SELECT now()").scalar()
        point=c.begin_nested()
        _,names=withdraw_child.run(c,seed.CHILD)
        withdraw_child.remove_files(names)
        out["withdrawn"]=snapshot()
        data=json.loads(json.dumps(after_restore.export(c,since),default=str))
        point.rollback()
        (files/f"{SOLO}.jpg").write_bytes(b"[TEST]")
        assert snapshot()==out["before"]
        assert after_restore.apply(c,data)["withdrawn_children"]==1
        out["restored"]=snapshot()
        out["orphan_candidates"]=len(media_sweep.orphans(c,min_age=0))
    Path("p20.json").write_text(json.dumps(out,indent=2))
