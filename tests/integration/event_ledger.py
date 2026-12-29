"""[TEST] 원 일정 장부를 AI 대역으로 채운다. '- 이름: 2026-12-18 ~ 2026-12-19' 줄만 일정이라고 답한다."""

import re
from datetime import date

from app.core.db import transaction

LINE = re.compile(r"^- (?P<name>[^:]+): (?P<first>\d{4}-\d{2}-\d{2})(?: ~ (?P<last>\d{4}-\d{2}-\d{2}))?")


def written(lines):
    return [(n, m) for n, line in lines if (m := LINE.match(line)) and int(m["first"][5:7]) <= 12]


def read(data, *, model=None, problems=()):
    from agents.event_book import Event
    events = [Event(id=n, name=m["name"], name_line=n, kind="closed" if "방학" in m["name"] or "휴원" in m["name"] else "event",
                    first=m["first"], when=m["first"], when_line=n, last=m["last"], last_text=m["last"] or "")
              for n, m in written(data["lines"])]
    known = {e.id for e in events}
    return events, {ref: n if n in known else None for ref, n, _ in data["date_refs"]}, []


def match(data, *, model=None):
    """이름에서 빈칸만 뺀 것이 같고 2주 안이면 같은 행사라고 답한다. 실제로는 AI가 원문을 보고 정한다."""
    name = lambda row: "".join(row["name"].split())  # noqa: E731
    return {(new["id"], old["id"]) for new in data["new"] for old in data["old"] if name(new) == name(old)
            and abs((date.fromisoformat(new["date"]) - date.fromisoformat(old["date"])).days) <= 14}


def use(monkeypatch):
    from agents import doc_compare, event_book, event_match
    from app.modules.documents import answer, menu_check

    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(menu_check, "extract", lambda **data: [menu_check.marker("empty")])
    monkeypatch.setattr(doc_compare, "compare", lambda data, **_: ([], []))
    monkeypatch.setattr(event_book, "read", read)
    monkeypatch.setattr(event_match, "match", match)
    monkeypatch.setattr(event_match, "confirm", lambda data, pairs, **_: set())


def fill(org, document_id):
    """올린 자료처럼 일정을 읽고 이어서 다른 자료와 맞춰 본다."""
    from app.modules.orchestration.entry import run_dispatch
    from app.modules.orchestration.store import enqueue_document

    with transaction() as conn:
        first, _ = [enqueue_document(conn, org, document_id, kind) for kind in ("event_read", "doc_compare")]
    run_dispatch(first)
