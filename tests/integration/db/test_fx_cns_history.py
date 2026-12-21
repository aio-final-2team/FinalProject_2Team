"""[TEST] 동결한 30건의 비교 관찰을 같은 날짜·순위로 다시 읽어요."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from app.core.pii_fields import pii_text, pii_json

from app.core.schedule import KST
from app.core.errors import ApiError
from app.core import users
from app.modules.consultations import preparation as prep
from app.mock import seed
from app.modules.documents import answer
from app.modules.orchestration.interfaces import Scope
from app.modules.requests import ports as requests
from app.modules.requests import commands as intake


def test_same_thirty_comparison_records_have_no_omissions(db_engine, monkeypatch):
    org, room, teacher, booking, prior = [UUID(int=i) for i in range(1, 6)]
    actor = SimpleNamespace(id=teacher, role="teacher", org_id=org, is_active=True)
    start = datetime(2026, 12, 14, 16, tzinfo=KST)
    history = [dict(id=key, request_id=key, start=start, end=start + timedelta(minutes=30),
                    status="confirmed", expected_end_at=None) for key in (booking, prior)]
    monkeypatch.setattr(prep.records.users, "get_member", lambda _: actor)
    # 임시 표의 가상 주체는 public.users에 없으므로 감사 저장 경계도 대역으로 받아요.
    accesses = []
    monkeypatch.setattr(prep.access_log, "record_access", lambda **fields: accesses.append(fields))
    monkeypatch.setattr(prep.records, "build_scope", lambda *a, **kw: None)
    monkeypatch.setattr(prep.ports, "consult_history", lambda *a: history)
    monkeypatch.setattr(prep.records, "care", lambda *a: [])
    monkeypatch.setattr(requests, "consult_messages", lambda *a: [])
    cases = []
    with db_engine.connect() as conn:
        conn.exec_driver_sql("SET LOCAL search_path TO pg_temp")
        conn.exec_driver_sql("CREATE TEMP TABLE children(org_id uuid,id uuid,display_name text)")
        conn.exec_driver_sql("""CREATE TEMP TABLE daily_records(org_id uuid,classroom_id uuid,child_id uuid,
            note_date date,id int,body text,created_at int,deleted_at int)""")
        conn.exec_driver_sql("""CREATE TEMP TABLE consultation_notes(org_id uuid,booking_id uuid,confirmed_by uuid,
            status text,confirmed_at int,content jsonb)""")
        for key, who, state in [(prior, teacher, "confirmed"), (prior, room, "confirmed"),
                                (booking, teacher, "confirmed"), (prior, teacher, "draft")]:
            conn.execute(pii_json("""INSERT INTO consultation_notes VALUES(:org,:key,:who,:state,1,
                CAST(:content AS jsonb))""", writes={"content": "consultation_notes.content"}),
                dict(org=org, key=key, who=who, state=state,
                     content={"summary": "식사" if (key, who, state) == (prior, teacher, "confirmed") else "제외"}))
        for i in range(30):
            lag = (0, 1, 3, 6, 7, 2)[i % 6]
            day = date(2026, 12, 14) + timedelta(days=i // 6)
            child = UUID(int=i + 10)
            scope = Scope(org, room, teacher, day, teacher, child)
            target = f"채소를 {i + 1}번 맛보았어요."
            fixtures = [(child, lag, target, None), (child, 0, "그림을 그렸어요.", None),
                        (child, 0, "지운 기록", 1), (room, 0, "다른 아이 기록", None)]
            if i % 6 == 5:
                fixtures.extend((child, lag, line, None) for line in
                                ["책을 읽었어요.", "블록을 쌓았어요.", "공을 던졌어요."])
            for j, (kid, age, body, deleted) in enumerate(fixtures):
                conn.execute(pii_text("INSERT INTO daily_records VALUES(:o,:r,:k,:d,:j,:b,:j,:deleted)", writes={'b': 'daily_records.body'}),
                             dict(o=org, r=room, k=kid, d=day - timedelta(days=age),
                                  j=i * 10 + j, b=body, deleted=deleted))
            monkeypatch.setattr(prep, "_scope", lambda *a: scope)
            memo = prep.private_memo(conn, org, actor, booking)
            with pytest.raises(PermissionError):
                prep.private_memo(conn, org, SimpleNamespace(id=room), booking)
            assert memo["summaries"] == ["식사"]
            assert not set(memo["observations"]).intersection({"지운 기록", "다른 아이 기록"})
            cases.append(dict(case=i + 1, day=str(day), age_days=lag,
                              rank=4 if i % 6 == 5 else 1 + (lag == 0),
                              returned=len(memo["observations"]), missing=int(target not in memo["observations"])))
        conn.rollback()
    result = dict(cases=cases, returned=sum(r["returned"] for r in cases),
                  missing=sum(r["missing"] for r in cases), other_denied=30)
    print("[TEST] comparison_sample=" + json.dumps(result, ensure_ascii=False))
    assert result["missing"] == 0, f"comparison omissions={result['missing']}/30"
    assert [(entry["user"].id, entry.get("result", "ok")) for entry in accesses] == [
        pair for _ in range(30) for pair in ((teacher, "ok"), (room, "denied"))
    ]


def test_range_keeps_date_boundaries_and_legacy_daily_limit(seeded_db, monkeypatch):
    day = datetime.now(KST).date()
    scope = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, day, seed.TEACHER, seed.CHILD)
    with seeded_db.begin() as conn:
        for lag in (0, 0, 0, 0, 2, 14, 15, -1):
            conn.execute(pii_text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
                VALUES (:org,:room,:child,:day,:body,:teacher)""", writes={'body': 'daily_records.body'}),
                dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD,
                     day=day - timedelta(days=lag), body=f"[TEST] {lag}일 전 관찰", teacher=seed.TEACHER))
        chunks = prep.records.record_history(conn, seed.ORG, scope)
        assert len(chunks) == 6
        assert {c["record_date"] for c in chunks} == {str(day - timedelta(days=n)) for n in (0, 2, 14)}
        assert len(prep.records.child_records(conn, seed.ORG, scope, day)) == 3
        req, _ = intake.intake(conn, users.get_user(seed.PARENT), design="legacy", type="inquiry",
                               child_id=seed.CHILD, body="[TEST] 관찰 문의", client_request_id=str(uuid4()),
                               trace_id="[TEST]")
        legacy_day = prep.records.legacy_records(conn, req, [day])
        assert len(legacy_day) == 3
        for other in (replace(scope, org_id=UUID(int=999)), replace(scope, child_id=seed.CHILD_OTHER)):
            with pytest.raises((PermissionError, ApiError)):
                prep.records.record_history(conn, seed.ORG, other)
    monkeypatch.setattr(answer.config, "settings", replace(answer.config.settings, agent_design="a"))
    assert answer.record_chunks(req, [day]) == legacy_day
