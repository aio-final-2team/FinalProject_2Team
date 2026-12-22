"""[TEST] 받은함·요청 목록·원장 현황은 카드가 늘어도 DB에 묻는 횟수가 그대로예요."""

from sqlalchemy import event, text

from app.core.db import get_engine
from app.mock import seed
from app.modules.cards import card_views
from tests.integration.db.test_cards import BASE, auth, create


def _queries(client, path):
    seen = []
    count = lambda *args: seen.append(args[2])  # noqa: E731
    event.listen(get_engine(), "before_cursor_execute", count)
    try:
        response = client.get(BASE + path, headers=auth(seed.DIRECTOR))
    finally:
        event.remove(get_engine(), "before_cursor_execute", count)
    assert response.status_code == 200
    return len(seen), response.json()


def test_inbox_query_count_does_not_grow_with_cards(db_client, seeded_db):
    create(db_client)
    few, before = _queries(db_client, "/cards?size=100")
    few_requests, _ = _queries(db_client, "/requests?size=100")
    few_overview, _ = _queries(db_client, "/overview")
    for _ in range(4):
        create(db_client)
    many, after = _queries(db_client, "/cards?size=100")
    many_requests, _ = _queries(db_client, "/requests?size=100")
    many_overview, _ = _queries(db_client, "/overview")
    assert after["total"] == before["total"] + 4
    assert (many, many_requests, many_overview) == (few, few_requests, few_overview)


def test_inbox_expires_only_due_requests(db_client, seeded_db, monkeypatch):
    rid, _ = create(db_client)
    create(db_client)
    calls, original = [], card_views._expire
    monkeypatch.setattr(card_views, "_expire", lambda connection, req: calls.append(str(req["id"])) or original(connection, req))
    assert db_client.get(BASE + "/cards?size=100", headers=auth(seed.TEACHER)).status_code == 200
    assert calls == []
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE-1 WHERE request_id=:id"), {"id": rid})
    items = db_client.get(BASE + "/cards?size=100", headers=auth(seed.TEACHER)).json()["items"]
    assert calls == [rid]
    # 처리한 뒤의 상태가 같은 응답에 바로 보여요
    assert next(card["status"] for card in items if card["request_id"] == rid) == "pending"
