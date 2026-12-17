"""[TEST] 사설 소켓의 임시 PostgreSQL 16에서만 가상 접수와 사진 대역을 백업하고 복원해요."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns
import gzip
import json
import os
import pwd
import random
import subprocess
import tarfile
import psycopg

BIN = Path("/usr/lib/postgresql/16/bin")
account = pwd.getpwnam("postgres") if os.getuid()==0 else pwd.getpwuid(os.getuid())
env = dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8")


def ctl(name,*args):
    subprocess.run([BIN/name,*args], cwd=td, env=env, user=account.pw_uid, group=account.pw_gid,
                   extra_groups=[] if os.getuid()==0 else None, check=True, stdout=subprocess.DEVNULL)


def connect(db):
    return psycopg.connect(dbname=db,host=td,user="probe",port=5432,autocommit=True)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def snapshot(day,age):
    stamp = datetime(2026,12,day,3,tzinfo=timezone(timedelta(hours=9)))
    folder = Path(td)/str(day)
    media = folder/"media"
    media.mkdir(parents=True)
    rng = random.Random(day)
    with connect("source") as c:
        c.execute("TRUNCATE intake")
        c.execute("""INSERT INTO intake SELECT i,%s::timestamptz - (%s-i)*interval '1 minute',
                   '등원 안내 요청 '||i FROM generate_series(1,%s) i""",(stamp,day*100,day*100))
        latest = day*100
        for i in range(day*4):
            (media/f"{i}.bin").write_bytes(rng.randbytes(65536))
        backup = folder/"db.sql.gz"
        backup.write_bytes(gzip.compress(subprocess.check_output([BIN/"pg_dump","-h",td,"-p","5432",
            "-U","probe","-d","source"],env=env)))
        archive = folder/"media.tar.gz"
        with tarfile.open(archive,"w:gz") as f:
            f.add(media,arcname=".")
        files = {p.name:digest(p) for p in media.iterdir()}
        meta = dict(stamp=stamp.isoformat(),failure=(stamp+timedelta(hours=age)).isoformat(),
                    rows=latest,files=files,checksums={p.name:digest(p) for p in (backup,archive)},
                    db_bytes=backup.stat().st_size,media_bytes=archive.stat().st_size)
        (folder/"meta.json").write_text(json.dumps(meta))
        # 백업 뒤 한 시간마다 접수와 파일을 하나씩 더 넣어요.
        c.execute("""INSERT INTO intake SELECT %s+i,%s::timestamptz + i*interval '1 hour',
                    '추가 접수 '||i FROM generate_series(1,%s) i""",(latest,stamp,age))
        for i in range(age):
            (media/f"extra{i}.bin").write_bytes(rng.randbytes(65536))
        original = c.execute("SELECT * FROM intake ORDER BY id").fetchall()
    runs = []
    for rep in range(1,4):
        db = f"restore_{day}_{rep}"
        dest = folder/db
        start = monotonic_ns()
        m = json.loads((folder/"meta.json").read_text())
        assert all(digest(folder/k)==v for k,v in m["checksums"].items())
        with connect("postgres") as admin:
            admin.execute("CREATE DATABASE "+db)
        subprocess.run([BIN/"psql","-Xq","-v","ON_ERROR_STOP=1","-h",td,"-p","5432","-U","probe","-d",db],
                       input=gzip.decompress(backup.read_bytes()),env=env,check=True,stdout=subprocess.DEVNULL)
        dest.mkdir()
        with tarfile.open(archive,"r:gz") as f:
            f.extractall(dest,filter="data")
        with connect(db) as c:
            restored = c.execute("SELECT * FROM intake ORDER BY id").fetchall()
        actual = {p.name:digest(p) for p in dest.iterdir()}
        assert restored == original[:latest] and actual == m["files"]
        elapsed = round((monotonic_ns()-start)/1e6,3)
        gap = (datetime.fromisoformat(m["failure"])-restored[-1][1]).total_seconds()/3600
        lost = len(original)-len(restored)
        lost_files = len(list(media.iterdir()))-len(actual)
        assert gap == lost == lost_files == age
        runs.append(dict(db=db,restore_ms=elapsed,restored=len(restored),restored_files=len(actual),
                         snapshot_errors=0,gap_hours=gap,missing_new_rows=lost,missing_new_files=lost_files))
    print(day,age,[r["restore_ms"] for r in runs],flush=True)
    return dict(meta=meta,runs=runs,median_ms=median(r["restore_ms"] for r in runs))


with TemporaryDirectory() as td:
    os.chown(td,account.pw_uid,account.pw_gid)
    ctl("initdb","-D","cluster","-U","probe","-A","trust","-E","UTF8","--no-locale")
    ctl("pg_ctl","-D","cluster","-l","log","-o",f"-k {td} -h '' -p 5432","-w","-t","180","start")
    try:
        with connect("postgres") as c:
            version = c.execute("SHOW server_version").fetchone()[0]
            c.execute("CREATE DATABASE source")
        with connect("source") as c:
            c.execute("CREATE TABLE intake(id int primary key, at_time timestamptz, body text)")
        sets = [snapshot(day,age) for day,age in enumerate((0,1,6,12,18,23,47),1)]
    finally:
        ctl("pg_ctl","-D","cluster","-m","fast","-t","180","-w","stop")
times = [r["restore_ms"] for s in sets for r in s["runs"]]
output = dict(commit="ad2958df",postgres=version,sets=sets,median_ms=median(times),max_ms=max(times),min_ms=min(times))
print(version,median(times),max(times),min(times))
Path(__file__).with_name("results.json").write_text(json.dumps(output,indent=2)+"\n")
