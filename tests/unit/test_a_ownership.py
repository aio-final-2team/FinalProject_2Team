"""[TEST] 공개 업무표 쓰기와 네 담당의 직접 의존성을 검사한다."""
import ast
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "apps/api/app"
MODULES = APP / "modules"
# SCOPE 1의 양의 목록이다. 피드·통학·계정·동의·알림·이력·기억·평가 등 나머지 서비스 표는 제외한다.
OWNERS = {
    "requests": "requests request_messages",
    "cards": "cards card_evidence approvals agent_reviews",
    "orchestration": "agent_dispatch agent_holds",
    "photos": "class_photos class_photo_faces face_gallery",
    "daily_records": "daily_records",
    "daily_notes": "daily_note_inputs daily_notes",
    "consultations": "rooms staff_busy_blocks consultation_slots consultation_bookings consultation_notes event_checks",
    "meetups": "class_meetups class_meetup_slots class_meetup_rsvps",
    "documents": "documents document_chunks document_classrooms",
}
TABLE = {t: owner for owner, tables in OWNERS.items() for t in tables.split()}
EXCLUDED = {
    "modules/accounts/", "modules/consents/", "core/scope.py", "core/users.py",  # 06 명부·권한
    "modules/notifications/", "modules/requests/events.py", "modules/audit/",  # 07 이력·알림
    "modules/feed/", "core/feed_ai.py", "core/growth_videos.py",  # 12 피드·영상
    "modules/memories/",  # 18 기억·승인 답
    "maintenance/", "modules/bus/", "modules/daily_notes/reset.py", "api/routes/qa_sandbox.py",  # 21 복원·초기화
}
EXCEPTIONS = {
    ("requests/agent_stub.py", "insert", "cards"),  # legacy thread 연결
    ("documents/answer.py", "update", "cards"),  # legacy 답변 적용
    ("orchestration/review_actions.py", "update", "agent_dispatch"),  # 재개 명령 추가 전 닫힌 배정 재개
}
ROLES = dict(photos="photo", daily_notes="note", daily_records="note", documents="reply",
             consultations="schedule", meetups="schedule")
FILES = {"requests/care.py": "note", "requests/care_read.py": "note", "requests/redraft.py": "reply"}
EXTERNAL = {"agents.graphs.answer": "reply", "agents.graphs.gather": "reply", "agents.graphs.daily_note": "note",
            "agents.graphs.note_gather": "note", "agents.photos": "photo", "agents.consultations": "schedule",
            "app.core.class_photos": "photo", "app.core.consultation_notes": "schedule"}


def sources():
    # 실행 코드만 포함한다. 마이그레이션·db/seeds·비교용 복제 표·21 MCP는 실행 루트 밖이다.
    for root in (APP, ROOT / "agents", ROOT / "tools"):
        for path in sorted(root.rglob("*.py")):
            if str(path.relative_to(ROOT)).startswith(("agents/compare/", "tools/mcp/", "tools/eval_")):
                continue
            if path.is_relative_to(APP) and str(path.relative_to(APP)).startswith(tuple(EXCLUDED)):
                continue
            name = str(path.relative_to(MODULES if path.is_relative_to(MODULES) else ROOT))
            yield name, ast.walk(ast.parse(path.read_text()))


def writes(sql):
    # shortcut: 정적 SQL 리터럴 대상. 표 이름을 동적으로 조립하는 명령이 생기면 생성기에서도 검사한다.
    words = sql.lower().replace('"', '').replace("public.", "").replace("(", " ").replace(";", " ").split()
    for i, word in enumerate(words):
        if word in TABLE and i and words[i-1] == "update":
            yield "update", word
        elif word in TABLE and i >= 2 and words[i-2:i] in (["insert", "into"], ["delete", "from"]):
            yield words[i-2], word


def test_sql_owners():
    assert list(writes('INSERT INTO "public"."cards"(id) UPDATE requests SET x=1; DELETE FROM agent_reviews')) == [
        ("insert", "cards"), ("update", "requests"), ("delete", "agent_reviews")]
    allowed, violations = EXCEPTIONS.copy(), []
    for name, nodes in sources():
        for node in nodes:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for verb, table in writes(node.value):
                    key = name, verb, table
                    if key in allowed:
                        allowed.remove(key)
                    elif name.split("/")[0] != TABLE[table] or name == "orchestration/review_actions.py":
                        violations.append((name, node.lineno, verb, table))
    assert not violations, "\n".join(map(str, violations))


def test_role_imports():
    violations = []
    for name, nodes in sources():
        package = name.removesuffix(".py").replace("/", ".").replace("apps.api.", "")
        package = package if package.startswith(("app.", "agents.", "tools.")) else "app.modules." + package
        role = FILES.get(name, ROLES.get(name.split("/")[0], EXTERNAL.get(package)))
        if not role:
            continue
        for node in nodes:
            if isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), package.rpartition(".")[0])
                targets = [base + "." + a.name for a in node.names]
            elif isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            else:
                continue
            for target in targets:
                other = next((r for base, r in EXTERNAL.items() if target == base or target.startswith(base + ".")), None)
                if target.startswith("app.modules.") and "ports" not in target.split(".")[3:4]:
                    module, _, rest = target.removeprefix("app.modules.").partition(".")
                    other = FILES.get(f"{module}/{rest.split('.')[0]}.py", ROLES.get(module))
                if other and role != other:
                    violations.append((name, node.lineno, target))
    assert not violations, "\n".join(map(str, violations))
