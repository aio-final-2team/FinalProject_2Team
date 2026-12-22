import json
from pathlib import Path
from sqlalchemy import text
from app.maintenance import purge_org
from tests.integration.db.test_purge import files


def test_share(files,seeded_db):
    out=[]
    for shared in (0,2,4):
        with seeded_db.begin() as c:
            def sql(q,**kwargs):
                return c.execute(text(q),kwargs)
            a,b=[sql("INSERT INTO organizations(name) VALUES ('[TEST]') RETURNING id").scalar() for _ in range(2)]
            ids=[]
            paths=[]
            for i in range(4):
                account=sql("INSERT INTO accounts(display_name,is_active) VALUES ('[TEST]',false) RETURNING id").scalar()
                ids.append(account)
                path=f"meal{shared}-{i}.jpg"
                paths.append(path)
                (files/path).write_bytes(b"[TEST]")
                for org in ([a,b] if i<shared else [a]):
                    sql("INSERT INTO users(org_id,role,display_name,account_id) VALUES (:org,'parent','[TEST]',:acct)",org=org,acct=account)
                    sql("""INSERT INTO meal_photos(org_id,meal_date,main_dish,storage_path,media_type,size_bytes)
                           VALUES (:org,current_date+:n,'[TEST]',:path,'image/jpeg',6)""",org=org,n=i,path=path)
        preview=purge_org.purge(a)
        applied=purge_org.purge(a,apply=True)
        with seeded_db.connect() as c:
            remaining=sql("SELECT count(*) FROM accounts WHERE id=ANY(:ids)",ids=ids).scalar()
            other=sql("SELECT count(*) FROM users WHERE org_id=:org",org=b).scalar()
            photos=sql("SELECT count(*) FROM meal_photos WHERE org_id=:org",org=b).scalar()
            left=sum((files/p).exists() for p in paths)
            audit=sql("SELECT counts FROM purged_orgs WHERE org_id=:org AND purged_at IS NOT NULL",org=a).scalar()
            out.append(dict(shared=shared,planned=[preview["counts"]["accounts"],preview["files"]],
                            deleted=[4-remaining,4-left],neighbor=[other,photos],retained=[remaining,left],
                            exact=preview["counts"]==applied["counts"]==audit,
                            correct_paths=[p for p in paths if (files/p).exists()]==paths[:shared],
                            correct_accounts=set(sql("SELECT id FROM accounts WHERE id=ANY(:ids)",ids=ids).scalars())==set(ids[:shared])))
    Path("p25.json").write_text(json.dumps(out,indent=2))
