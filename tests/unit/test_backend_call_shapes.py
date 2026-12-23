"""[TEST] 주소(라우트)가 부르는 backend 함수의 칸이 실제 함수와 맞는지 전부 맞춰 봐요.

알림장 답장에서 라우트는 새 값(client_request_id)을 넘기는데 backend의 전달 함수가 받지 않아 팀 서버에서만 500이 났어요.
다른 시험은 그 전달 함수를 바꿔 끼우고 돌아서 잡지 못했어요."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECK = '''
import ast, inspect
from pathlib import Path
from app import backend

bad, seen = [], 0
for path in sorted(Path("apps/api/app/api").rglob("*.py")):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        chain, at = [node.func.attr], node.func.value
        while isinstance(at, ast.Attribute):
            chain.insert(0, at.attr)
            at = at.value
        if not (isinstance(at, ast.Name) and at.id == "backend"):
            continue
        target = backend
        try:
            for name in chain:
                target = getattr(target, name)
        except AttributeError:
            bad.append(f"{path.name}:{node.lineno} backend.{'.'.join(chain)} 없음")
            continue
        if inspect.isbuiltin(target):  # 문자열 메서드 같은 것
            continue
        seen += 1
        given = [None] * sum(not isinstance(a, ast.Starred) for a in node.args)
        named = {k.arg: None for k in node.keywords if k.arg}
        spread = any(k.arg is None for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args)
        signature = inspect.signature(target)
        try:
            signature.bind_partial(*given, **named) if spread else signature.bind(*given, **named)
        except TypeError as error:
            bad.append(f"{path.name}:{node.lineno} backend.{'.'.join(chain)}: {error}")
print("SEEN", seen)
print("\\n".join(bad))
'''


# 그 모드에서는 부르기 전에 404로 막거나 다른 갈래로 가서 실제로 부르지 않는 것
UNREACHED = {"mock": ("backend.notes.draft: got an unexpected keyword argument 'closing'", "backend.notes.revision 없음"),
             "db": ("backend.users.classroom_in_scope 없음",)}


@pytest.mark.parametrize("data_backend", ["mock", "db"])
def test_every_route_calls_backend_with_a_matching_shape(data_backend):
    env = {**os.environ, "DATA_BACKEND": data_backend, "JWT_SECRET": "[TEST] call shapes " + "0" * 32, "PYTHONPATH": f"{ROOT / 'apps/api'}{os.pathsep}{ROOT}",
           "DATABASE_URL": os.environ.get("DATABASE_URL") or "postgresql+psycopg://x:x@127.0.0.1:1/x"}
    done = subprocess.run([sys.executable, "-c", CHECK], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-1500:]
    first, *bad = done.stdout.strip().splitlines()
    assert int(first.split()[1]) > 100
    assert [line for line in bad if not line.endswith(UNREACHED[data_backend])] == []
