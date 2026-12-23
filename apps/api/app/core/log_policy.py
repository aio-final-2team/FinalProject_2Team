"""업무 본문과 분리한 기록의 수준·수정량·보관 규칙."""

import json
import logging
from functools import lru_cache, wraps
from hashlib import sha256

from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql.psycopg import dialect

from app.core import config


def is_debug():
    return config.settings.log_detail == "debug"


def _text(value):
    if isinstance(value, str):
        return value
    return "" if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# 기록만 하려고 남기는 events 행의 detail 표지. 카드 처리 이력·알림·돌봄 이력처럼 사람이 보는 곳은
# visible_events()로 이 행을 거른다. 새 기록 행은 이 표지를 detail에 달면 된다.
RECORD_ONLY = {"record_only": True}


def visible_events(alias="events"):
    return f"({alias}.detail->>'record_only') IS DISTINCT FROM 'true'"


def fingerprint(text):
    value = _text(text)
    return {"chars": len(value), "sha": sha256(value.encode()).hexdigest()}


def _distance(a, b):
    """Myers의 비트 병렬 레벤시테인. 긴 상담 글도 글자 수의 곱만큼 파이썬 반복을 하지 않는다."""
    if len(a) > len(b):
        a, b = b, a
    if not a or a == b:
        return len(b) - len(a)
    matches = {}
    for i, char in enumerate(a):
        matches[char] = matches.get(char, 0) | (1 << i)
    # 편집 거리 표에서 이웃 칸과의 차이(+1, -1)를 비트로 묶어 한 열씩 갱신한다.
    positive, negative = ~0, 0
    score, last = len(a), 1 << (len(a) - 1)
    for char in b:
        equal = matches.get(char, 0)
        vertical = equal | negative
        horizontal = (((equal & positive) + positive) ^ positive) | equal
        plus = negative | ~(horizontal | positive)
        minus = positive & horizontal
        score += bool(plus & last) - bool(minus & last)
        plus, minus = (plus << 1) | 1, minus << 1
        positive, negative = minus | ~(vertical | plus), plus & vertical
    return score


def edit_metrics(ai_text, final_text, drafted_at=None, confirmed_at=None, sent_at=None):
    def seconds(start, end):
        return (end - start).total_seconds() if start and end and start <= end else None

    a, b = _text(ai_text), _text(final_text)
    distance = _distance(a, b)
    return {"ai_chars": len(a), "final_chars": len(b), "edit_distance": distance,
            "edit_ratio": distance / max(1, len(a), len(b)), "unchanged": a == b,
            "seconds_draft_to_confirm": seconds(drafted_at, confirmed_at),
            "seconds_confirm_to_send": seconds(confirmed_at, sent_at)}


def best_effort(fn):
    @wraps(fn)
    def guarded(*args, **kwargs):
        if config.settings.data_backend == "db":
            try:
                return fn(*args, **kwargs)
            except Exception as error:
                logging.getLogger(fn.__module__).warning("기록 실패 step=%s error_type=%s", fn.__name__, type(error).__name__)
    return guarded


@lru_cache(maxsize=32)
def _driver_sql(statement):
    return str(sql(statement).compile(dialect=dialect()))


def write(statement, params):
    """업무 트랜잭션과 분리하고 호출자가 잡은 잠금을 기다리다 멈추지 않게 한다.

    기록은 요청마다 남아서, 시작·잠금 제한·저장·확정을 DB에 한 번에 보내요. 확정됐다는 답을 받은 뒤에 돌아가요."""
    from app.core.db import get_engine

    with get_engine().connect() as conn:
        driver = conn.connection.driver_connection
        with driver.pipeline():
            driver.execute("SET LOCAL lock_timeout = '250ms'")
            saved = driver.execute(_driver_sql(statement), params)
            driver.commit()
        row = saved.fetchone()
        return row[0] if row else None


def identifier(value):
    """외부 요청 헤더 등에 자유 문장이 섞이면 해시만 사용한다."""
    if value is None:
        return None
    key = str(value)
    if len(key) <= 128 and key.isascii() and all(c.isalnum() or c in "-_.:" for c in key):
        return key
    return fingerprint(key)["sha"]


@best_effort
def row_counts(conn, sources, params):
    """정리 대상 조회가 실패해도 원래 업무는 계속한다. 표와 조건은 내부 상수만 받는다."""
    with conn.begin_nested():
        parts = [f"(SELECT count(*) FROM {source}) AS {name}" for name, source in sources.items()]
        return dict(conn.execute(sql("SELECT " + ",".join(parts)), params).mappings().one())


def expire_rows(conn, kind, table, condition, params, command):
    source = {"n": f"{table} WHERE {condition}"}
    due = row_counts(conn, source, params)
    deleted = conn.execute(sql(f"{command} WHERE {condition}"), params).rowcount
    after = row_counts(conn, source, params)
    if due and after:
        logging.getLogger(__name__).info("target=%s due=%d deleted=%d remaining=%d", kind, due["n"], deleted, after["n"])
    return deleted


def purge_expired():
    from app.core.db import transaction

    settings = config.settings
    age = "created_at <= now()-make_interval(days=>:days)"
    with transaction() as conn:
        # 사람이 붙인 검수 라벨은 품질 비교의 기준이라 AI 호출 기록보다 오래, 접근 기록 기간만큼 둔다.
        for kind, table, days, where in (
                ("ai_eval_scores", "ai_eval_scores", settings.ai_run_retention_days, f"human_label IS NULL AND {age}"),
                ("ai_eval_labels", "ai_eval_scores", settings.access_log_retention_days, f"human_label IS NOT NULL AND {age}"),
                ("ai_runs", "ai_runs", settings.ai_run_retention_days, age),
                ("access_logs", "access_logs", settings.access_log_retention_days, age)):
            expire_rows(conn, kind, table, where, {"days": days}, f"DELETE FROM {table}")
