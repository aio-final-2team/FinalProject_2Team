"""[TEST] 공개 업무표 쓰기와 네 담당의 직접 의존성을 검사한다."""
import ast
import warnings
from collections import Counter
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
SQL_EXCEPTIONS = {
    ("requests/agent_stub.py", "new_card"): "legacy thread 연결 또는 알림 없는 원장 카드 생성",
    ("documents/answer.py", "save_legacy_metadata"): "legacy 답변의 편집판을 유지하며 검사 결과 저장",
    ("daily_notes/notes.py", "draft"): "기존 반 카드 생성, A는 review.create_batch 사용",
    ("daily_notes/notes.py", "regenerate"): "기존 재생성 시각 저장, A는 review.enqueue 사용",
    ("daily_notes/runner.py", "requeued"): "기존 재시도 시각 저장, A 배정이 없을 때만 실행",
    ("daily_notes/runner.py", "run_daily_note_drafts"): "기존 대기 시간·시작 시각과 검증 결과를 legacy 카드에 저장",
    ("documents/public_sources.py", "_legacy_law"): "기존 법령 근거 추가와 미확인 표시, scope 없는 옛 회신 전용",
    ("requests/requests.py", "_expire"): "develop부터 공유하는 기한 보류 복귀와 판 증가",
    ("requests/requests.py", "parent_message"): "기존 회신 재개, A는 추가 글 배정 후 먼저 반환",
}
# 같은 함수에 다른 표나 추가 쓰기가 들어와도 잡도록, 확인한 명령만 한 번씩 소진한다.
SQL_WRITES = {
    ("requests/agent_stub.py", "new_card"): [("insert", "cards")],
    ("documents/answer.py", "save_legacy_metadata"): [("update", "cards")],
    ("daily_notes/notes.py", "draft"): [("insert", "cards")],
    ("daily_notes/notes.py", "regenerate"): [("update", "cards")],
    ("daily_notes/runner.py", "requeued"): [("update", "cards")],
    ("daily_notes/runner.py", "run_daily_note_drafts"): [("update", "cards")] * 2,
    ("documents/public_sources.py", "_legacy_law"): [("insert", "card_evidence"), ("update", "cards")],
    ("requests/requests.py", "_expire"): [("update", "cards")],
    ("requests/requests.py", "parent_message"): [("update", "cards")],
}
PURE_IMPORTS = {
    ("consultations/event_checks.py", "app.modules.documents.conflicts.normalize_label"): "행사명 문자열 정리",
    ("consultations/event_checks.py", "app.modules.documents.tools.checked_query"): "질문 형식·길이 검사",
    ("daily_notes/note_toolbox.py", "app.modules.documents.tools._check_keys"): "도구의 인자 키 집합 검사",
    ("daily_notes/ports.py", "agents.graphs.answer.note_chunk"): "전달받은 알림장 본문을 인용 조각으로 변환",
    ("daily_notes/ports.py", "agents.graphs.answer.record_chunk"): "전달받은 관찰 원문을 가리고 인용 조각으로 변환",
    ("daily_notes/ports.py", "app.modules.documents.tools.DAYS_BEFORE"): "개인 근거 조회 기간 상수",
    ("daily_notes/ports.py", "app.modules.documents.answer.CARE_TITLES"): "돌봄 종류별 제목 상수",
    ("daily_notes/review.py", "app.modules.documents.tools.MAX_QUERY"): "검색어 길이 상수",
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
            yield name, path.read_text()


def writes(sql):
    # shortcut: 정적 SQL 리터럴 대상. 표 이름을 동적으로 조립하는 명령이 생기면 생성기에서도 검사한다.
    words = sql.lower().replace('"', '').replace("public.", "").replace("(", " ").replace(";", " ").split()
    for i, word in enumerate(words):
        if word in TABLE and i and words[i-1] == "update":
            yield "update", word
        elif word in TABLE and i >= 2 and words[i-2:i] in (["insert", "into"], ["delete", "from"]):
            yield words[i-2], word


def scoped_nodes(node, scope="", parent=None):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        scope = ".".join(filter(None, (scope, getattr(node, "name", "<lambda>"))))
    yield scope, node, parent
    for child in ast.iter_child_nodes(node):
        yield from scoped_nodes(child, scope, node)


def sql_violations(name, source):
    remaining = Counter((func, verb, table) for (path, func), commands in SQL_WRITES.items()
                        if path == name for verb, table in commands)
    for func, node, _ in scoped_nodes(ast.parse(source)):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        for verb, table in writes(node.value):
            if name.split("/")[0] == TABLE[table] and name != "orchestration/review_actions.py":
                continue
            key = func, verb, table
            if (name, func) in SQL_EXCEPTIONS and remaining[key]:
                remaining[key] -= 1
            else:
                yield name, func, node.lineno, verb, table


def test_sql_owners():
    assert list(writes('INSERT INTO "public"."cards"(id) UPDATE requests SET x=1; DELETE FROM agent_reviews')) == [
        ("insert", "cards"), ("update", "requests"), ("delete", "agent_reviews")]
    assert SQL_EXCEPTIONS.keys() == SQL_WRITES.keys()
    violations = [v for name, source in sources() for v in sql_violations(name, source)]
    assert not violations, "\n".join(map(str, violations))


def test_unlisted_write():
    path = "daily_notes/notes.py"
    source = """def draft():
    execute("INSERT INTO cards(id) VALUES (1)")
    execute("INSERT INTO cards(id) VALUES (2)")
    def other():
        execute("INSERT INTO cards(id) VALUES (3)")

async def new_job():
    execute("INSERT INTO cards(id) VALUES (4)")
"""
    assert list(sql_violations(path, source)) == [
        (path, "draft", 3, "insert", "cards"),
        (path, "draft.other", 5, "insert", "cards"),
        (path, "new_job", 8, "insert", "cards"),
    ]


def role_violations(name, source):
    package = name.removesuffix(".py").replace("/", ".").replace("apps.api.", "")
    package = package if package.startswith(("app.", "agents.", "tools.")) else "app.modules." + package
    role = FILES.get(name, ROLES.get(name.split("/")[0], EXTERNAL.get(package)))
    if not role:
        return
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package.rpartition(".")[0]) + "."
        elif isinstance(node, ast.Import):
            base = ""
        else:
            continue
        for alias in node.names:
            target = base + alias.name
            other = next((r for prefix, r in EXTERNAL.items() if target == prefix or target.startswith(prefix + ".")), None)
            if target.startswith("app.modules.") and "ports" not in target.split(".")[3:4]:
                module, _, rest = target.removeprefix("app.modules.").partition(".")
                other = FILES.get(f"{module}/{rest.split('.')[0]}.py", ROLES.get(module))
            if other and role != other and (name, target) not in PURE_IMPORTS:
                local = alias.asname or alias.name.split(".")[0]
                uses = tuple((func, getattr(parent, "attr", local)) for func, ref, parent in scoped_nodes(tree)
                             if isinstance(ref, ast.Name) and ref.id == local)
                yield name, target, uses


def test_role_imports():
    # shortcut: 같은 기능의 포트가 생기면 해당 호출을 이관하고 아래 위반 기록도 함께 지운다.
    # DB 참조는 계속 위반으로 검출한다. 모듈 하나에 호출을 더해도 목록이 달라진다.
    violations = [v for name, source in sources() for v in role_violations(name, source)]
    assert sorted(violations) == [
        ("daily_notes/notes.py", "app.modules.documents.ingest", (("_check_sources", "in_scope"),)),
        ("daily_notes/notes.py", "app.modules.photos.class_photos", (("suggest_activities", "checked"),)),
        ("daily_notes/ports.py", "app.modules.documents.answer.other_child_names", (("_masked", "other_child_names"),)),
        ("daily_notes/review.py", "app.modules.documents.ingest", (("menu", "_row"), ("supplies_check", "_row"))),
        ("meetups/meetups.py", "app.modules.documents.calendar", (("create", "listing"),)),
    ]
    if violations:
        warnings.warn("[TEST] 대체 포트가 없는 담당 간 직접 DB 참조\n" + "\n".join(map(str, violations)), stacklevel=1)
