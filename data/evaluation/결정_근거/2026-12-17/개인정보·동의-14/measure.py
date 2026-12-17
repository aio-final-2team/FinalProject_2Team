import os
import json
from pathlib import Path
from sqlalchemy import text, create_engine, __version__
from sqlalchemy.exc import DBAPIError
from app.core import db

url = db.database_url()
assert (url.host == "127.0.0.1" and url.port == 55433
        and url.database.startswith("t_") and len(url.database) == 14
        and os.environ["DATABASE_URL"] == os.environ["TEST_DATABASE_URL"])
rows = []
for hide in (False,True):
    engine = db.get_engine() if hide else create_engine(url,hide_parameters=False)
    assert engine.hide_parameters==hide
    with engine.connect() as c:
        c.execute(text("create temporary table messages(body varchar(24) unique)"))
        c.commit()
        for mode in ("length","unique"):
            for i in range(10):
                marker = f"sample-{i}-"+("x"*20 if mode=="length" else "text")
                query = text("insert into messages values(:body)")
                if mode=="unique":
                    c.execute(query,dict(body=marker))
                    c.commit()
                try:
                    c.execute(query,dict(body=marker))
                except DBAPIError as e:
                    assert e.orig.sqlstate==("22001" if mode=="length" else "23505")
                    rows.append(dict(hide=hide,mode=mode,case=i,sqlstate=e.orig.sqlstate,
                                     in_message=marker in str(e),in_driver=marker in str(e.orig),
                                     in_parameters=marker in str(e).split("[SQL:")[-1]))
                    c.rollback()
                else:
                    raise AssertionError("Expected a storage error")
    engine.dispose()
summary = {f"{m}_{h}":[sum(t[k] for t in rows if t["mode"]==m and t["hide"]==h)
                        for k in ("in_message","in_driver","in_parameters")] for m in ("length","unique") for h in (False,True)}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(version=__version__,summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]",summary)
