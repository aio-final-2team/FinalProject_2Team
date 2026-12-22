"""공통 측정 템플릿을 격리 컨테이너에 복사하고 현재 식단 시드를 확인한다."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from tools.eval_compare import env
env.configure()
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
folder = env.DEFAULT_FOLDER.with_name('2026-12-16-150')
assert env.template_ready(folder)
src, dest = env._container(), os.environ['YCCMP_REAL_CONTAINER']
with env.restore(folder) as engine:
    dump = subprocess.check_output(['docker','exec',src,'pg_dump','-U','yuchion','-Fc',engine.url.database])
env.CONTAINER = dest
url = env._url()
assert url.port != 5432
for _ in range(60):
    try:
        with env._admin(url): break
    except env.psycopg.OperationalError: time.sleep(1)
subprocess.run(['docker','exec','-i',dest,'pg_restore','--exit-on-error','-U','yuchion','-d',env.template_name(folder)],input=dump,check=True)
os.environ['DATABASE_URL'] = url.set(database=env.template_name(folder)).render_as_string(hide_password=False)
command.upgrade(Config(str(env.API/'alembic.ini')), 'head')
from app.core.db import get_engine
from db.seeds import documents
from app.modules.documents.parsing import parse_document
with get_engine().begin() as conn:
    # 기존 상황의 숫자 근거 ID를 보존하며 빠진 식단 문서만 덧붙인다.
    added=[]
    for path in sorted((documents.FIXTURES/'menu').glob('*.md')):
        parsed=parse_document(path.read_text())
        if conn.scalar(text('SELECT count(*) FROM documents WHERE content_sha256=:sha'),dict(sha=parsed.content_sha256)):
            continue
        from unittest.mock import patch
        with patch.object(documents,'fixture_files',lambda: [path]):
            # 전체 문서 상태를 바꾸지 않도록 이 적재는 savepoint에서 후보를 확보한 뒤 원래 상태를 복원한다.
            statuses=dict(conn.execute(text('SELECT id,status FROM documents')).all())
            result=documents.seed_documents(conn)
            for key,status in statuses.items():
                conn.execute(text('UPDATE documents SET status=:status WHERE id=:id'),dict(id=key,status=status))
            added.extend(result['added'])
    documents.seed_vectors(conn)
    chunks=[dict(r) for r in conn.execute(text("SELECT c.id,c.content,d.title FROM document_chunks c JOIN documents d ON d.id=c.document_id WHERE d.doc_type='menu' AND d.status='active' ORDER BY c.id")).mappings()]
    assert any('12-22' in c['content'] for c in chunks)
    metadata=dict(added_menu_documents=added,menu_chunks=chunks,document_chunks=conn.scalar(text('SELECT count(*) FROM document_chunks')))
Path(sys.argv[1]).write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
get_engine().dispose()
with env._admin(url) as db:
    db.execute('ALTER DATABASE yccmp_seed_150 ALLOW_CONNECTIONS false')
print('[TEST] 격리 템플릿·식단 확인 완료',flush=True)
