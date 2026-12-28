"""[TEST] 스케줄 담당의 문서 판독과 서버 원문 대조."""

import json
from datetime import date

from app.modules.documents.menu_check import extract

MON = date(2026, 12, 14)
TABLE = "| 날짜 | 점심 | 오후 간식 |\n|---|---|---|\n| 12/14 | 백김치9 | 우유② |\n⑨ 새우 ② 우유"


def read(body=TABLE, *, rows=None, legend=None, periods=(), kinds=("menu",), closed=(), **changes):
    class Model:
        def json(self, system, user):
            assert "가온" not in user and "010-1234-5678" not in user
            assert json.loads(user)["lines"][0][0] == 0
            return dict(kinds=kinds, rows=rows if rows is not None else [dict(
                day="2026-12-14", when="12/14", label="점심", meal="점심", line=3,
                foods=[["백김치", "9"]]) | changes], periods=periods, other_dates=[], legend=legend or [])

    return extract("[TEST] 소식", MON, [(5, body)], closed, ["가온"], model=Model())


def test_exact_source_and_marks():
    row, guide = read(legend=[[9, "새우", 4], [2, "우유", 4]])
    assert row["status"] == "pending" and row["dishes"][0]["numbers"] == [9]
    assert row["evidence"]["lines"][0]["chunk"] == 5 and guide["legend"]["2"] == "우유"
    assert read(foods=[["백김치", "②"]])[0]["status"] == "unread"
    assert read(foods=[["김밥", ""]])[0]["status"] == "unread"
    assert read(day="2026-12-15")[0]["status"] == "unread"
    assert read(legend=[[9, "우유", 4]])[0]["status"] == "unread"
    assert read(legend=[[9, "계란", 4]])[0]["status"] == "unread"


def test_sideways_header_and_omission():
    body = "|구분|12/14|12/15|\n|점심|우유②|새우죽⑨|"
    first, missing = read(body, line=2, foods=[["우유", "②"]])
    assert first["status"] == "pending" and missing["evidence"]["unused"][0]["token"] == "12/15"
    assert read(body, line=2, foods=[["새우죽", "⑨"]])[0]["status"] == "unread"


def test_weekday_calendar_and_closed_day():
    rows = read("12/14~12/23\n|구분|월|\n|점심|국수|", when="월", foods=[["국수", ""]],
                periods=[["2026-12-14", "2026-12-23", ["점심"]]], closed=[(date(2026, 12, 16), None)])
    assert {r["day"].day for r in rows if r["status"] == "pending"} == {14, 21}
    assert {r["day"].day for r in rows if r["status"] == "unread"} == {15, 17, 18, 22, 23}


def test_no_menu_and_masked():
    assert read("가온 010-1234-5678", rows=[], kinds=[])[0]["status"] == "empty"
    assert read(rows=[])[0]["status"] == "unread"
