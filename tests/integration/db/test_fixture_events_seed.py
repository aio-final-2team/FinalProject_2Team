"""[TEST] 시드 원 일정(1/29 생일잔치 등)이 달력·보호자 AI·반 분리·기존 QA 원 보충에서 제대로 동작하는지 검증해요."""

from dataclasses import replace
from datetime import date

from sqlalchemy import text

from app.core import calendar as core_calendar
from app.core import users
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from app.modules.documents import calendar, withdraw
from db.seeds import qa_orgs
from db.seeds.documents import seed_documents
from db.seeds.fill import fill_existing

BASE = "/api/v1"


def _auth(client, login_id, password="demo1234"):
    response = client.post(f"{BASE}/auth/login", json={"login_id": login_id, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _events(client, headers, start, end):
    response = client.get(f"{BASE}/calendar", headers=headers, params={"from": start, "to": end})
    assert response.status_code == 200, response.text
    return response.json()


def test_seed_documents_loads_birthday_and_all_missing_events_with_evidence(db_client, seeded_db):
    for _ in range(2):
        with seeded_db.begin() as conn:
            seed_documents(conn)

    parent = _auth(db_client, "parent01")
    director = _auth(db_client, "director01")

    jan = _events(db_client, parent, "2027-01-01", "2027-01-31")["items"]
    jan_pairs = [(r["date"], r["title"]) for r in jan]
    assert jan_pairs == [
        ("2026-12-24", "겨울방학"),
        ("2027-01-01", "신정 휴원"),
        ("2027-01-04", "개학"),
        ("2027-01-15", "겨울 놀이 한마당"),
        ("2027-01-15", "교육비 납입증명서 신청 시작"),
        ("2027-01-29", "생일잔치"),
    ]
    bday = next(r for r in jan if r["date"] == "2027-01-29")
    assert bday["confirmed"] is True and bday["closed"] is False and bday["kind"] == "event"
    assert bday["location"] == "1월 겨울 놀이·생일잔치·교육비 납입증명서"
    with seeded_db.connect() as conn:
        quote = conn.scalar(text("""
            SELECT evidence->>'quote' FROM org_events WHERE org_id=:org AND date='2027-01-29' AND title='생일잔치'
        """), {"org": seed.ORG})
    assert "1/29(금) 10:00" in quote

    # 원장 1월 달력에도 동일하게 보여야 해요.
    dir_jan = _events(db_client, director, "2027-01-01", "2027-01-31")["items"]
    assert any(r["date"] == "2027-01-29" and r["title"] == "생일잔치" for r in dir_jan)

    # 9~11월, 12월, 2~3월 누락됐던 주요 일정도 같이 들어와야 해요.
    dec = _events(db_client, parent, "2026-12-01", "2026-12-31")["items"]
    dec_titles = {(r["date"], r["title"], r["kind"]) for r in dec}
    assert ("2026-12-05", "신입 입학 설명회", "event") in dec_titles
    assert ("2026-12-07", "재원 신청", "period") in dec_titles
    assert ("2026-12-10", "별빛반 현장체험학습", "event") in dec_titles
    assert ("2026-12-18", "크리스마스 선물 제출 마감", "period") in dec_titles
    assert ("2026-12-22", "12월 생일잔치", "event") in dec_titles

    nov = _events(db_client, parent, "2026-11-01", "2026-11-30")["items"]
    nov_titles = {(r["date"], r["title"]) for r in nov}
    assert ("2026-11-16", "2학기 학부모 상담 주간") in nov_titles
    assert ("2026-11-27", "김장 체험") in nov_titles
    assert ("2026-11-27", "11월 생일잔치") in nov_titles
    assert ("2026-11-30", "건강검진 결과 통보서 제출 마감") in nov_titles

    feb_mar = _events(db_client, parent, "2027-02-01", "2027-03-31")["items"]
    assert [(r["date"], r["title"]) for r in feb_mar] == [
        ("2027-02-19", "반 편성 발표"),
        ("2027-02-26", "수료식·졸업식"),
        ("2027-03-02", "입학식"),
    ]


def test_class_scoped_events_and_c3_exclusion(db_client, seeded_db):
    with seeded_db.begin() as conn:
        seed_documents(conn)

    c4_parent = _auth(db_client, "parent01")
    c5_parent = _auth(db_client, "parent-c5-01")

    c4_nov_dec = {(r["date"], r["title"]) for r in _events(db_client, c4_parent, "2026-11-01", "2026-12-31")["items"]}
    c5_nov_dec = {(r["date"], r["title"]) for r in _events(db_client, c5_parent, "2026-11-01", "2026-12-31")["items"]}

    assert ("2026-12-10", "별빛반 현장체험학습") in c4_nov_dec
    assert ("2026-11-26", "만 5세반 현장체험학습") not in c4_nov_dec

    assert ("2026-11-26", "만 5세반 현장체험학습") in c5_nov_dec
    assert ("2026-12-10", "별빛반 현장체험학습") not in c5_nov_dec

    # 시드에 없는 C3(새싹반) 11/24 숲 체험은 어느 반에도 안 나와요.
    assert not any("숲 체험" in title for _, title in c4_nov_dec | c5_nov_dec)


def test_parent_ask_days_around_includes_jan_29_birthday(seeded_db):
    with seeded_db.begin() as conn:
        seed_documents(conn)
    user = users.get_user(seed.PARENT)
    events, _ = core_calendar.days_around(user, date(2026, 12, 30))
    assert {"name": "생일잔치", "from": "2027-01-29(금)", "to": "2027-01-29(금)", "closed": False} in events


def test_fill_existing_qa_org_backfills_missing_events_without_reverting_edits_or_withdrawals(seeded_db, monkeypatch, tmp_path):
    from app.core import media

    org = QA_ORGS[0]
    pw = "[TEST] qa-password"
    settings = replace(qa_orgs.settings, qa_tools=True, qa_password=pw, media_dir=str(tmp_path))
    monkeypatch.setattr(qa_orgs, "settings", settings)
    monkeypatch.setattr(media, "settings", settings)
    org_id = qa_id(org["tag"], seed.ORG)
    director_id = qa_id(org["tag"], seed.DIRECTOR)

    with seeded_db.begin() as conn:
        seed_documents(conn)
        source = qa_orgs.template(conn)
        qa_orgs.populate(conn, org, source)
        # 옛 QA 원처럼 1/29 생일잔치와 교육비 납입증명서 신청 시작이 빠진 상태를 만들어요.
        conn.execute(text("""
            DELETE FROM org_events WHERE org_id=:org AND date >= '2027-01-15' AND title IN ('생일잔치', '교육비 납입증명서 신청 시작')
        """), {"org": org_id})

    with seeded_db.begin() as conn:
        fill_existing(conn, org, qa_password=pw)
        fill_existing(conn, org, qa_password=pw)
        rows = conn.execute(text("""
            SELECT title, date FROM org_events WHERE org_id=:org AND status='confirmed'
              AND date IN ('2027-01-15', '2027-01-29')
        """), {"org": org_id}).all()
    assert set(rows) == {
        ("겨울 놀이 한마당", date(2027, 1, 15)),
        ("교육비 납입증명서 신청 시작", date(2027, 1, 15)),
        ("생일잔치", date(2027, 1, 29)),
    }

    # 바꾸기: 원장이 1/29 생일잔치를 1/28로 옮긴 뒤 fill_existing을 다시 돌려도 1/29가 되살아나면 안 돼요.
    director = users.get_user(director_id)
    with seeded_db.begin() as conn:
        bday = conn.execute(text("""
            SELECT id, document_id, date, end_date, closed FROM org_events
            WHERE org_id=:org AND title='생일잔치' AND date='2027-01-29' AND status='confirmed'
        """), {"org": org_id}).mappings().one()
    calendar.confirm(director, {
        "document_id": bday["document_id"],
        "title": "생일잔치",
        "date": date(2027, 1, 28),
        "end_date": None,
        "closed": False,
        "replaces": {
            "event_id": bday["id"],
            "date": bday["date"],
            "end_date": bday["end_date"],
            "closed": bday["closed"],
        },
    })
    with seeded_db.begin() as conn:
        fill_existing(conn, org, qa_password=pw)
        bday_dates = conn.scalars(text("""
            SELECT date FROM org_events WHERE org_id=:org AND title='생일잔치' AND status='confirmed'
              AND date >= '2027-01-01' ORDER BY date
        """), {"org": org_id}).all()
    assert bday_dates == [date(2027, 1, 28)]

    # 취소(자료 내리기): NT-2027-01을 내린 뒤 fill_existing을 다시 돌려도 되살아나면 안 돼요.
    with seeded_db.begin() as conn:
        nt_id = conn.scalar(text("""
            SELECT id FROM documents WHERE org_id=:org AND title='1월 가정통신문 — 개학·행사·연말정산 서류' AND status='active'
        """), {"org": org_id})
    withdraw.withdraw(director, nt_id)
    with seeded_db.begin() as conn:
        fill_existing(conn, org, qa_password=pw)
        active_jan = conn.scalars(text("""
            SELECT e.title FROM org_events e JOIN documents d ON (d.id, d.org_id)=(e.document_id, e.org_id)
            WHERE e.org_id=:org AND d.id=:doc AND d.status='active'
        """), {"org": org_id, "doc": nt_id}).all()
    assert active_jan == []
