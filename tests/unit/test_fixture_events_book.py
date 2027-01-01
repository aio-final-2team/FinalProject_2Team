"""[TEST] 시연 원 일정표(schedule/book.json)가 65개 가상 원 자료의 원문·달력·DEMO_EVENTS와 맞는지 확인해요."""

import json
from datetime import date, timedelta
from pathlib import Path

from agents.event_book import Event
from app.mock import seed
from app.modules.documents import event_extract, menu_check
from app.modules.documents.parsing import parse_document

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "data" / "fixtures" / "kg-demo-01"
BOOK_PATH = FIXTURES / "schedule" / "book.json"
EVENT_FOLDERS = ("notice", "schedule", "policy", "consult_timetable")


def _load_docs():
    docs = {}
    for folder in EVENT_FOLDERS:
        for path in sorted((FIXTURES / folder).glob("*.md")):
            parsed = parse_document(path.read_text(encoding="utf-8"))
            if parsed.meta.id == "NT-2026-31":  # C3(새싹반)은 시드에 없어 적재하지 않아요.
                continue
            data, positions, _ = menu_check.source(
                parsed.meta.title, parsed.meta.effective_from,
                [(c.index, c.content) for c in parsed.chunks],
            )
            docs[parsed.meta.id] = (path, parsed, data, positions)
    return docs


def _line_tokens(doc_id, line_no, docs):
    _, parsed, data, _ = docs[doc_id]
    line = dict(data["lines"])[line_no]
    return [m[0].strip() for m in event_extract.TOKEN.finditer(line)
            if event_extract._possible(m[0].strip(), parsed.meta.effective_from)]


def _months(data, start):
    return {
        start.month, (start + timedelta(days=31)).month,
        *(int(m[1]) for _, line in data["lines"] for m in event_extract.MONTH.finditer(line)),
        *(int(m[2]) for _, line in data["lines"] for m in event_extract.DATE.finditer(line) if m[2]),
    }


def test_schedule_book_validates_every_event_against_source():
    assert BOOK_PATH.is_file(), "data/fixtures/kg-demo-01/schedule/book.json 이 있어야 해요."
    book = json.loads(BOOK_PATH.read_text(encoding="utf-8"))
    docs = _load_docs()
    assert len(docs) == 52  # 65개 중 menu 13개를 뺀 notice·schedule·policy·consult_timetable

    events = book["events"]
    assert len(events) == 28
    seen = set()
    for i, item in enumerate(events, 1):
        doc_id = item["doc_id"]
        assert doc_id in docs, f"없는 문서: {doc_id}"
        _, parsed, data, _ = docs[doc_id]
        ev = Event(
            id=i,
            name=item["title"],
            name_line=item["name_line"],
            kind="closed" if item["closed"] else item["kind"],
            first=item["date"],
            when=item["when"],
            when_line=item["when_line"],
            last=item["end_date"],
            last_text=item["last_text"],
        )
        lines = dict(data["lines"])
        prob, why = event_extract._problem(
            ev, lines, parsed.meta.effective_from,
            _months(data, parsed.meta.effective_from),
            bool(parsed.meta.classroom_keys), None,
        )
        assert (prob, why) == (None, None), (item, prob, why)
        key = (doc_id, item["date"], item["title"])
        assert key not in seen, f"중복 일정: {key}"
        seen.add(key)

    # 1/29 생일잔치가 포함되어 있어야 해요.
    birthday = [e for e in events if e["date"] == "2027-01-29" and e["title"] == "생일잔치"]
    assert len(birthday) == 1 and birthday[0]["doc_id"] == "NT-2027-01"


def test_every_dated_token_in_fixtures_is_accounted_for():
    book = json.loads(BOOK_PATH.read_text(encoding="utf-8"))
    docs = _load_docs()

    covered = {}
    for item in book["events"]:
        key = (item["doc_id"], item["when_line"])
        covered.setdefault(key, []).append(item["when"])
        if item["last_text"]:
            covered[key].append(item["last_text"])
    for item in book["duplicates"]:
        assert item["doc_id"] in docs
        covered.setdefault((item["doc_id"], item["line"]), []).extend(item["tokens"])
    for item in book["non_events"]:
        assert item["doc_id"] in docs
        covered.setdefault((item["doc_id"], item["line"]), []).extend(item["tokens"])

    missing = []
    for doc_id, (_, _, data, _) in docs.items():
        for n, _ in data["lines"]:
            tokens = _line_tokens(doc_id, n, docs)
            if not tokens:
                continue
            explained = covered.get((doc_id, n), [])
            for token in tokens:
                if not any(token in text for text in explained):
                    missing.append((doc_id, n, token))
    assert missing == [], f"book.json에 설명되지 않은 날짜 토큰: {missing}"


def test_winter_vacation_conflict_sources_stay_untouched_and_single_seed_chosen():
    book = json.loads(BOOK_PATH.read_text(encoding="utf-8"))
    nt25 = (FIXTURES / "notice/NT-2026-25.md").read_text(encoding="utf-8")
    sc2h = (FIXTURES / "schedule/SC-2026-2H.md").read_text(encoding="utf-8")
    assert "2026년 12월 24일(목) ~ 2027년 1월 3일(일)" in nt25
    assert "2026-12-26(토) ~ 2027-01-03(일)" in sc2h

    vacations = [e for e in book["events"] if e["title"] == "겨울방학"]
    assert [(e["doc_id"], e["date"], e["end_date"], e["closed"]) for e in vacations] == [
        ("NT-2026-25", "2026-12-24", "2027-01-03", True)
    ]
    assert any(
        d["doc_id"] == "SC-2026-2H" and "2026-12-26" in d["tokens"] and "충돌" in d["reason"]
        for d in book["non_events"]
    )


def test_demo_events_match_c4_dec_to_feb_slice_of_schedule_book():
    book = json.loads(BOOK_PATH.read_text(encoding="utf-8"))
    docs = _load_docs()
    start, end = date(2026, 12, 1), date(2027, 2, 28)

    expected = []
    for item in book["events"]:
        _, parsed, _, _ = docs[item["doc_id"]]
        rooms = parsed.meta.classroom_keys
        if rooms and "C4" not in rooms:
            continue
        day = date.fromisoformat(item["date"])
        last = date.fromisoformat(item["end_date"]) if item["end_date"] else day
        if day <= end and last >= start:
            expected.append((
                parsed.meta.title,
                item["title"],
                day,
                date.fromisoformat(item["end_date"]) if item["end_date"] else None,
                item["closed"],
            ))
    expected.sort(key=lambda row: (row[2], row[1]))

    assert list(seed.DEMO_EVENTS) == expected
    assert any(title == "생일잔치" and day == date(2027, 1, 29) for _, title, day, _, _ in seed.DEMO_EVENTS)
