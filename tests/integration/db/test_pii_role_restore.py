"""공용 역할을 건드리지 않고 비어 있는 역할 이름 공간의 재해 복원을 검사한다."""
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from alembic import command
from sqlalchemy import create_engine, text
from psycopg import sql

from test_pii_backup import DOCKER, ROOT


def test_skip_export_restores_dump_after_creating_missing_roles(seeded_db, tmp_path, alembic_config):
    # 공용 클러스터의 yuchion_*는 다른 시험 DB도 사용한다. 이 시험의 덤프·역할 이름만 치환한다.
    prefix = 'restore_' + uuid4().hex[:10] + '_'
    docker = tmp_path / 'bin/docker'
    docker.parent.mkdir()
    shim = DOCKER.replace('sys.exit(subprocess.run(command, check=False).returncode)', '''
if 'pg_dump' in ' '.join(command):
    result = subprocess.run(command, capture_output=True)
    sys.stdout.buffer.write(result.stdout.replace(b'yuchion_', os.environ['TEST_ROLE_PREFIX'].encode()))
    sys.exit(result.returncode)
if 'app.maintenance.bootstrap_roles' in command:
    command = [sys.executable, '-c',
        "import os; from app.maintenance import bootstrap_roles as m; "
        "m.ROLE_PREFIX=os.environ['TEST_ROLE_PREFIX']; m.main()",
        *command[command.index('app.maintenance.bootstrap_roles')+1:]]
sys.exit(subprocess.run(command, check=False).returncode)
''')
    docker.write_text(f'#!{sys.executable}\n' + shim)
    docker.chmod(0o700)
    env_file = tmp_path / 'server.env'
    env_file.write_text('# test only\n')
    media = tmp_path / 'media'
    media.mkdir()
    url = seeded_db.url
    names = [prefix + role for role in ('app', 'bus', 'migration', 'backup', 'support')]
    environment = {**os.environ, 'PATH': str(docker.parent)+':'+os.environ['PATH'],
        'PYTHONPATH': str(ROOT/'apps/api')+':'+str(ROOT), 'CALL_LOG': str(tmp_path/'calls'),
        'MEDIA_DIR': str(media), 'BACKUP_DIR': str(tmp_path/'backups'), 'TEST_ROLE_PREFIX': prefix,
        'DB_BOOTSTRAP_URL': url.render_as_string(hide_password=False),
        'DB_BACKUP_URL': url.set(drivername='postgresql', username='yuchion_backup', password=os.environ['DB_BACKUP_PASSWORD']).render_as_string(hide_password=False),
        'PGHOST': url.host, 'PGPORT': str(url.port), 'PGUSER': url.username, 'PGPASSWORD': url.password,
        'PGDATABASE': url.database, 'POSTGRES_DB': url.database, 'POSTGRES_USER': url.username}
    def run(script, *args):
        return subprocess.run(['bash', str(ROOT/'infra/backup'/script), *map(str,args)],
                              env=environment, capture_output=True, text=True, timeout=180)
    result = run('backup.sh', env_file)
    assert result.returncode == 0, result.stderr
    folder, = Path(environment['BACKUP_DIR']).iterdir()
    with seeded_db.connect() as c:
        assert c.scalar(text('SELECT count(*) FROM pg_roles WHERE rolname=ANY(:names)'), {'names': names}) == 0
    seeded_db.dispose()
    try:
        environment['SKIP_EXPORT'] = '1'
        result = run('restore.sh', folder, env_file, '--yes')
        assert result.returncode == 0, result.stdout + result.stderr
        seeded_db.dispose()
        with seeded_db.connect() as c:
            assert c.scalar(text('SELECT count(*) FROM pg_roles WHERE rolname=ANY(:names)'), {'names': names}) == 5
            assert c.scalar(text('SELECT count(*) FROM children')) > 0
            assert c.scalar(text("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='children'::regclass")) == prefix+'migration'
        login = create_engine(url.set(username=prefix+'app', password=os.environ['DB_APP_PASSWORD']))
        try:
            with login.connect() as c:
                assert c.scalar(text('SHOW log_error_verbosity')) == 'terse'
        finally:
            login.dispose()
        calls = [json.loads(line) for line in Path(environment['CALL_LOG']).read_text().splitlines()]
        bootstrap = next(i for i,a in enumerate(calls) if 'app.maintenance.bootstrap_roles' in a and '--check' not in a)
        load = next(i for i,a in enumerate(calls) if any('psql -q' in arg for arg in a))
        assert bootstrap < load
    finally:
        seeded_db.dispose()
        # 덤프의 ACL 복원 메타데이터가 아직 참조하는 시험 역할을 지우기 전에 0060을 되돌린다.
        command.downgrade(alembic_config, "0057")
        # 시험 전용 역할과 이 DB의 소유권만 정리한다. 공용 역할을 DROP하지 않는다.
        with seeded_db.begin() as c:
            for name in names:
                if c.scalar(text('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=:n)'), {'n': name}):
                    for statement in ('REASSIGN OWNED BY {} TO {}', 'DROP OWNED BY {}', 'DROP ROLE {}'):
                        identifiers = [sql.Identifier(name)]
                        if ' TO ' in statement:
                            identifiers.append(sql.Identifier(url.username))
                        c.exec_driver_sql(sql.SQL(statement).format(*identifiers).as_string())

        command.upgrade(alembic_config, "head")
