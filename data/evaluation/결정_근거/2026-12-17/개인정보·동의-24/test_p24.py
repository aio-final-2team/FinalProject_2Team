import json
from pathlib import Path
from sqlalchemy import text
from app.maintenance import withdraw_child, purge_withdrawn
from tests.integration.db.test_purge import records, files


def test_photos(files,seeded_db):
    groups={k:[] for k in ("solo","group","retag","note","legacy")}
    with seeded_db.begin() as c:
        old,keep=records(c,files)
        for name,ids in groups.items():
            for i in range(5):
                path=f"{name}{i}.jpg"
                (files/path).write_bytes(b"[TEST]")
                pid=c.scalar(text("""INSERT INTO class_photos(org_id,classroom_id,uploaded_by,taken_on,
                  storage_path,media_type,size_bytes,sha256) VALUES (:org,:classroom,:teacher,current_date,
                  :path,'image/jpeg',6,repeat('a',64)) RETURNING id"""),dict(old,path=path))
                ids.append(pid)
                for k in ([old,keep] if name=="group" else [old]):
                    c.execute(text("""INSERT INTO class_photo_faces(org_id,photo_id,box,det,decision,child_id)
                        VALUES (:org,:pid,'[0,0,1,1]',1,'auto',:child)"""),dict(k,pid=pid))
        withdraw_child.run(c,old["child"])
        eid,detail=c.execute(text("""SELECT id,detail FROM events WHERE action='photo_scope_changed'
                      AND detail->>'child_id'=:child ORDER BY id DESC LIMIT 1"""),{"child":str(old["child"])}).one()
        assert len(detail["solo_class_photo_ids"])==20
        detail["solo_class_photo_ids"]=[i for i in detail["solo_class_photo_ids"] if i not in set(map(str,groups["legacy"]))]
        c.execute(text("UPDATE events SET detail=CAST(:d AS jsonb) WHERE id=:id"),dict(d=json.dumps(detail),id=eid))
        c.execute(text("UPDATE class_photo_faces SET child_id=:child WHERE photo_id=ANY(:ids)"),dict(keep,ids=groups["retag"]))
        items=[dict(photo_ids=list(map(str,groups["note"])))]
        c.execute(text("UPDATE daily_note_inputs SET activity_items=CAST(:a AS jsonb) WHERE id=:input"),dict(old,a=json.dumps(items)))
    result={}
    for days in (364,365):
        with seeded_db.begin() as c:
            c.execute(text("UPDATE children SET withdrawn_at=now()-:n*interval '1 day' WHERE id=:child"),dict(old,n=days))
        purged=purge_withdrawn.purge_due()
        with seeded_db.connect() as c:
            result[days]=dict(purged=purged,remain={name:dict(
                rows=c.scalar(text("SELECT count(*) FROM class_photos WHERE id=ANY(:ids)"),dict(ids=ids)),
                files=sum((files/f"{name}{i}.jpg").exists() for i in range(5))) for name,ids in groups.items()})
    Path("p24.json").write_text(json.dumps(result,indent=2))
