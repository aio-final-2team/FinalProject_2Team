"""[TEST] 공용 시험 서버 안의 독립 DB로만 가상 백업 일곱 세트를 복원해요."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns
import gzip
import json
import os
import random
import subprocess
import tarfile

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

BIN = Path('/usr/lib/postgresql/16/bin')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def test_measure():
    url = make_url(os.environ['TEST_DATABASE_URL'])
    assert url.host == '127.0.0.1' and url.port == 55433
    assert url.database.startswith('t_') and os.environ['DATABASE_URL'] == os.environ['TEST_DATABASE_URL']
    credentials = dict(host=url.host, port=url.port, user=url.username, password=url.password,
                       connect_timeout=5, autocommit=True)
    process_env = dict(os.environ, PGPASSWORD=url.password)
    connection_args = ['-h', url.host, '-p', str(url.port), '-U', url.username]
    active_databases = set()
    completed_databases = []

    def connect(database):
        return psycopg.connect(dbname=database, **credentials)

    def drop(database):
        with connect(url.database) as admin:
            admin.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(database)))
        active_databases.discard(database)

    def snapshot(root, day, age):
        stamp = datetime(2026, 12, day, 3, tzinfo=timezone(timedelta(hours=9)))
        folder = root / str(day)
        media = folder / 'media'
        media.mkdir(parents=True)
        rng = random.Random(day)
        latest = day * 100
        with connect(url.database) as conn:
            conn.execute('TRUNCATE intake')
            conn.execute("""INSERT INTO intake SELECT i,%s::timestamptz - (%s-i)*interval '1 minute',
                          '등원 안내 요청 '||i FROM generate_series(1,%s) i""", (stamp, latest, latest))
            for i in range(day * 4):
                (media / f'{i}.bin').write_bytes(rng.randbytes(65536))
            backup = folder / 'db.sql.gz'
            dump = subprocess.check_output([str(BIN/'pg_dump'), *connection_args, '-d', url.database,
                                            '--no-owner', '--no-acl'], env=process_env)
            backup.write_bytes(gzip.compress(dump))
            archive = folder / 'media.tar.gz'
            with tarfile.open(archive, 'w:gz') as handle:
                handle.add(media, arcname='.')
            files = {path.name: digest(path) for path in media.iterdir()}
            meta = dict(stamp=stamp.isoformat(), failure=(stamp+timedelta(hours=age)).isoformat(),
                        rows=latest, files=files, checksums={path.name:digest(path) for path in (backup, archive)},
                        db_bytes=backup.stat().st_size, media_bytes=archive.stat().st_size)
            (folder/'meta.json').write_text(json.dumps(meta))
            conn.execute("""INSERT INTO intake SELECT %s+i,%s::timestamptz + i*interval '1 hour',
                          '추가 접수 '||i FROM generate_series(1,%s) i""", (latest, stamp, age))
            for i in range(age):
                (media/f'extra{i}.bin').write_bytes(rng.randbytes(65536))
            original = conn.execute('SELECT * FROM intake ORDER BY id').fetchall()
        runs = []
        for repeat in range(1, 4):
            database = f'{url.database}_restore_{day}_{repeat}'
            destination = folder / database
            start = monotonic_ns()
            saved_meta = json.loads((folder/'meta.json').read_text())
            assert all(digest(folder/name) == value for name,value in saved_meta['checksums'].items())
            with connect(url.database) as admin:
                admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(database)))
            active_databases.add(database)
            try:
                subprocess.run([str(BIN/'psql'), '-Xq', '-v', 'ON_ERROR_STOP=1', *connection_args,
                                '-d', database], input=gzip.decompress(backup.read_bytes()),
                               env=process_env, check=True, stdout=subprocess.DEVNULL)
                destination.mkdir()
                with tarfile.open(archive, 'r:gz') as handle:
                    handle.extractall(destination, filter='data')
                with connect(database) as conn:
                    restored = conn.execute('SELECT * FROM intake ORDER BY id').fetchall()
                actual = {path.name:digest(path) for path in destination.iterdir()}
                assert restored == original[:latest] and actual == saved_meta['files']
                elapsed = round((monotonic_ns()-start)/1e6, 3)
                gap = (datetime.fromisoformat(saved_meta['failure'])-restored[-1][1]).total_seconds()/3600
                lost = len(original)-len(restored)
                lost_files = len(list(media.iterdir()))-len(actual)
                assert gap == lost == lost_files == age
                runs.append(dict(database=database, restore_ms=elapsed, restored=len(restored),
                                 restored_files=len(actual), snapshot_errors=0, gap_hours=gap,
                                 missing_new_rows=lost, missing_new_files=lost_files))
            finally:
                drop(database)
            completed_databases.append(database)
        print('[TEST]', day, age, [row['restore_ms'] for row in runs], flush=True)
        return dict(meta=meta, runs=runs, median_ms=median(row['restore_ms'] for row in runs))

    with TemporaryDirectory() as directory:
        with connect(url.database) as conn:
            version = conn.execute('SHOW server_version').fetchone()[0]
            conn.execute('CREATE TABLE intake(id int primary key, at_time timestamptz, body text)')
        try:
            sets = [snapshot(Path(directory), day, age)
                    for day,age in enumerate((0,1,6,12,18,23,47), 1)]
        finally:
            for database in list(active_databases):
                drop(database)
    with connect(url.database) as conn:
        remaining = conn.execute('SELECT datname FROM pg_database WHERE datname=ANY(%s)',
                                 (completed_databases,)).fetchall()
    assert not remaining and len(completed_databases) == 21
    times = [row['restore_ms'] for item in sets for row in item['runs']]
    output = dict(commit='ad2958df', postgres=version, database='shared-server-per-run', model_calls=0,
                  sets=sets, median_ms=median(times), max_ms=max(times), min_ms=min(times),
                  restored_database_count=len(completed_databases), remaining_restore_databases=len(remaining))
    Path(__file__).with_name('results.json').write_text(json.dumps(output, indent=2)+'\n')
    print('[TEST] restore summary', output['median_ms'], output['max_ms'], output['min_ms'], flush=True)
