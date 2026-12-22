"""[TEST] 두 저장 방식에서 같은 역할·조회 30개의 HTTP 상태와 최상위 필드를 읽어요."""
import json
import faulthandler
import sys
from contextlib import asynccontextmanager
faulthandler.dump_traceback_later(20, repeat=True)
print('[TEST] 조회 프로세스 시작', file=sys.stderr, flush=True)
from fastapi.testclient import TestClient
from app.main import app
from app import backend
from app.core.auth import issue_token
from app.mock import seed

paths = ['/me', '/requests', '/notifications', '/cards', '/overview', '/consents',
         '/documents', '/daily-notes', '/memories', '/staff/teachers']
rows = []
# lifespan의 주기 작업은 실행하지 않아요. HTTP 라우터·인증·저장소는 실제 구현이에요.
@asynccontextmanager
async def without_startup(app):
    yield

app.router.lifespan_context = without_startup
client = TestClient(app)
client.__enter__()
for role, uid in [('parent', seed.PARENT), ('teacher', seed.TEACHER), ('director', seed.DIRECTOR)]:
    headers = {'Authorization': 'Bearer ' + issue_token(backend.users.get_user(uid))}
    for path in paths:
        print(f'[TEST] {role} {path}', file=sys.stderr, flush=True)
        response = client.get('/api/v1' + path, headers=headers)
        body = response.json()
        rows.append(dict(role=role, path=path, status=response.status_code,
                         fields=sorted(body) if isinstance(body, dict) else [],
                         error_code=body.get('error', {}).get('code') if isinstance(body, dict) else None))
client.__exit__(None,None,None)
faulthandler.cancel_dump_traceback_later()
print(json.dumps(rows, ensure_ascii=False),flush=True)
