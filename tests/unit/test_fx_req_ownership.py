"""[TEST] 표 주인 검사는 SQL 표기와 데이터에 흔들리지 않아야 한다."""
import pytest

from tests.unit.test_a_ownership import sql_violations, writes


# 구조-22 측정의 허용 10건·금지 10건을 같은 순서로 고정한다.
CASES = [
    ("cards/card.py", "save", "UPDATE cards SET version=2"),
    ("requests/main.py", "save", "INSERT INTO requests(id) VALUES (1)"),
    ("photos/main.py", "remove", "DELETE FROM class_photos"),
    ("orchestration/store.py", "save", "UPDATE agent_dispatch SET attempt=2"),
    ("daily_notes/main.py", "save", "UPDATE daily_notes SET status='draft'"),
    ("meetups/main.py", "remove", "DELETE FROM class_meetups"),
    ("consultations/main.py", "save", "UPDATE rooms SET name='A'"),
    ("requests/agent_stub.py", "new_card", "INSERT INTO cards(id) VALUES(1)"),
    ("documents/answer.py", "save_legacy_metadata", "UPDATE cards SET version=2"),
    ("daily_notes/notes.py", "send", "UPDATE cards SET version=2"),
    ("requests/main.py", "save", "UPDATE cards SET version=2"),
    ("cards/main.py", "save", "INSERT INTO requests(id) VALUES(1)"),
    ("documents/main.py", "remove", "DELETE FROM class_photos"),
    ("orchestration/review_actions.py", "save", "UPDATE agent_dispatch SET attempt=2"),
    ("requests/agent_stub.py", "new_card", "UPDATE cards SET version=2"),
    ("documents/answer.py", "other", "UPDATE cards SET version=2"),
    ("daily_notes/notes.py", "send", "UPDATE cards SET version=2; UPDATE cards SET version=3"),
    ("requests/main.py", "save", 'UPDATE "public"."cards" SET version=2'),
    ("requests/main.py", "save", "UPDATE /* batch */ cards SET version=2"),
    ("requests/main.py", "save", "UPDATE ONLY cards SET version=2"),
]


@pytest.mark.parametrize("index,case", list(enumerate(CASES)), ids=[f"ledger-{i+1:02}" for i in range(20)])
def test_ledger_samples(index, case):
    path, func, sql = case
    source = f"def {func}():\n    execute({sql!r})"
    flags = list(sql_violations(path, source))
    assert bool(flags) == (index >= 10), (sql, flags)
    if flags:
        assert len(flags) == 1


@pytest.mark.parametrize("sql,expected", [
    ('uPdAtE /* outer /* nested */ end */ ONLY ("public" . "cards") SET version=2', [("update", "cards")]),
    ("UPDATE-- comment\nONLY public.cards SET version=2", [("update", "cards")]),
    ("INSERT/* comment */INTO/* comment */public./* comment */cards(id) VALUES(1)", [("insert", "cards")]),
    ('DELETE/* comment */FROM ONLY "public" . "cards"', [("delete", "cards")]),
    ("DELETE FROM /* comment */ ONLY (public.cards)", [("delete", "cards")]),
    ("WITH x AS (UPDATE ONLY cards SET version=2 RETURNING id) SELECT * FROM x", [("update", "cards")]),
    ("UPDATE cards SET title='-- /* text */'; DELETE FROM ONLY cards", [("update", "cards"), ("delete", "cards")]),
    ("UPDATE cards SET title='teacher''s /* text */'; UPDATE ONLY cards SET version=2", [("update", "cards")] * 2),
    (r"SELECT 'backslash\'; UPDATE ONLY cards SET version=2", [("update", "cards")]),
    (r"SELECT E'backslash\\'; UPDATE ONLY cards SET version=2", [("update", "cards")]),
])
def test_sql_write_variants(sql, expected):
    assert list(writes(sql)) == expected
    source = f"def other():\n    execute({sql!r})"
    assert [(verb, table) for *_, verb, table in sql_violations("documents/main.py", source)] == expected
    assert not list(sql_violations("cards/commands.py", source))


@pytest.mark.parametrize("sql", [
    "SELECT 1 /* UPDATE cards SET version=2 */",
    "SELECT 1 -- UPDATE cards SET version=2\n",
    "SELECT 'UPDATE cards SET version=2'",
    "SELECT 'teacher''s UPDATE cards SET version=2'",
    r"SELECT E'teacher\'s UPDATE cards SET version=2'",
    "SELECT $$UPDATE cards SET version=2$$",
    "SELECT $body$DELETE FROM cards$body$",
    'SELECT "UPDATE cards" FROM documents',
    'SELECT "update", cards FROM documents',
    "SELECT '-- /* data */ UPDATE cards'",
    "SELECT 'update', cards FROM documents",
    "UPDATE private.cards SET version=2",
    'UPDATE "CARDS" SET version=2',
    'UPDATE "public"""."cards" SET version=2',
    'UPDATE "public"."cards""" SET version=2',
    "UPDATE",
    "UPDATE ONLY",
    "DELETE FROM ONLY",
    "UPDATE ONLY (public.",
])
def test_sql_data_and_other_schemas_are_not_writes(sql):
    assert not list(writes(sql))


def test_normalized_writes_still_exhaust_the_legacy_exception():
    source = """def send():
    execute('UPDATE /* first */ ONLY public.cards SET version=2')
    execute('UPDATE -- second\\nONLY ("public"."cards") SET version=3')
"""
    assert list(sql_violations("daily_notes/notes.py", source)) == [
        ("daily_notes/notes.py", "send", 3, "update", "cards"),
    ]
