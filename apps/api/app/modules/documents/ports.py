"""서버가 확정한 원·반·기준일 안에서만 자료를 읽는다. 외부 조회와 자료 저장은 분리한다."""

from datetime import date
from uuid import UUID

from sqlalchemy import exc
from sqlalchemy.engine import Connection

from agents.graphs.work_types import WorkType
from app.core.request_rules import RECLASSIFY_TYPES
from app.modules.orchestration.interfaces import Scope

from . import day_sources, menu_questions, public_sources, search, tools
from .documents import store_public
from .menu_questions import circled, learn as learn_allergies, listed, safe, verdict as allergy_verdict  # noqa: F401


def _chunks(conn, org_id, scope, types, **options):
    if org_id != scope.org_id or not scope.classroom_id:
        raise PermissionError("원 또는 적용 반을 확인해 주세요")
    try:
        if scope.guardian_id is None:
            from sqlalchemy import text
            from app.core.scope import classroom_in_scope

            actor = conn.execute(text("""
                SELECT id,org_id,role FROM users WHERE org_id=:org AND id=:actor AND is_active
            """), dict(org=org_id, actor=scope.actor_id)).one_or_none()
            if actor is None:
                raise PermissionError("현재 교직원을 확인할 수 없어요")
            classroom_in_scope(actor, scope.classroom_id, connection=conn)
        return search.active_chunks(conn, org_id, types, scope.classroom_id, scope.today,
                                    guardian=scope.guardian_id, **options)
    except exc.TimeoutError:
        raise TimeoutError("문서 조회 시간 초과") from None
    except exc.DBAPIError as error:
        if isinstance(error.orig, TimeoutError):
            raise TimeoutError("문서 조회 시간 초과") from None
        if error.connection_invalidated or isinstance(error.orig, ConnectionError):
            raise ConnectionError("문서 조회 연결 끊김") from None
        raise


def documents(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType,
              doc_type: str, query: str) -> list[dict]:
    doc_type, query = tools._doc_args({"doc_type": doc_type, "query": query}, tools.allowed_doc_types(work_type))
    rows = _chunks(conn, org_id, scope, [doc_type], vector=search.query_vector(query, strict=True),
                   for_reply=work_type in RECLASSIFY_TYPES)
    return search.rank(rows, query, scope.today, 8)


def event_lines(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, query: str) -> list[dict]:
    """행사 대조는 검색 상한 없이 일정표·통신문 원문을 사용한다. 민원도 현재 반에 공개된 원문만 읽는다."""
    allowed = tools.allowed_doc_types(work_type)
    types = [kind for kind in ("notice", "schedule") if kind in allowed]
    words = tools.checked_query(query).split()
    return [dict(id=row["chunk_id"], document_id=row["document_id"], source=row["source"], content=row["content"],
                 **({"open_lines": row["open_lines"]} if row.get("open_lines") else {}))
            for row in _chunks(conn, org_id, scope, types, for_reply=work_type in RECLASSIFY_TYPES)
            if all(w in row["content"] for w in words)]


def _reader(conn, org_id, scope, work_type):
    """날짜로 찾은 일정과 식단의 원문도 자료 검색과 같은 공개 범위에서만 연다."""
    return lambda ids: {row["chunk_id"]: row for row in _chunks(
        conn, org_id, scope, tools.allowed_doc_types(work_type), ids=ids, for_reply=work_type in RECLASSIFY_TYPES)}


def calendar(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, first: date, last: date) -> list[dict]:
    """기간에 걸친 원 일정과 그 줄이 적힌 자료 조각."""
    return day_sources.events(conn, org_id, first, last, scope.today, _reader(conn, org_id, scope, work_type))


def meals(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, first: date, last: date) -> list[dict]:
    """기간의 식단과 그 끼니가 적힌 자료 조각."""
    return day_sources.meals(conn, org_id, scope.classroom_id, first, last, _reader(conn, org_id, scope, work_type),
                             staff=scope.guardian_id is None)


def nearby(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, today: date) -> list[dict]:
    """찾을 기간을 정하지 못했을 때 붙이는 가까운 일정과 식단."""
    return day_sources.nearby(conn, org_id, scope.classroom_id, today, _reader(conn, org_id, scope, work_type),
                              staff=scope.guardian_id is None)


def closed_events(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, first: date, last: date) -> list[dict]:
    """기간 안에서 원이 확인한 쉬는 날과 그 원문만 준다."""
    return day_sources.events(conn, org_id, first, last, scope.today, _reader(conn, org_id, scope, work_type), closed=True)


def meeting_events(user, start: date, end: date) -> list[dict]:
    """모임 후보가 피할 원 행사. 사용자 달력과 같은 범위에서 그날 모이는 일만 읽는다."""
    from app.modules.documents.calendar import meeting_events as events

    return events(user, start, end)


def closed_spans(conn: Connection, org_id: UUID, *, unconfirmed: bool = False) -> list[tuple]:
    """상담 후보·다음 등원일이 원 일정과 같은 쉬는 날을 보게 해요."""
    from app.modules.documents.calendar import closed_spans as spans

    return spans(conn, org_id, unconfirmed=unconfirmed)


def closure_info(conn: Connection, org_id: UUID) -> dict:
    """확정된 쉬는 날 일정과 아직 확인 중(미확정·엇갈림)인 쉬는 날 구간을 돌려줘요."""
    if not hasattr(conn, "execute"):
        return dict(confirmed_events=[], checking_spans=[], disputed_confirmed_spans=[])
    from app.core.calendar import disputed
    from app.modules.documents.calendar import ledger

    rows, checks = ledger(conn, org_id)
    open_checks = disputed(rows, checks)
    return dict(
        confirmed_events=[e for e in rows if e["closed"] and e["status"] == "confirmed" and e["id"] not in open_checks],
        checking_spans=[
            (e["date"], e["end_date"])
            for e in rows
            if e["closed"] and (e["status"] == "pending" or e["id"] in open_checks)
        ],
        disputed_confirmed_spans=[
            (e["date"], e["end_date"])
            for e in rows
            if e["closed"] and e["status"] == "confirmed" and e["id"] in open_checks
        ],
    )


def day_meals(conn: Connection, org_id: UUID, classroom_id: UUID, day: date) -> tuple[list[dict], list[str]]:
    """반 한 곳의 그날 식단 장부. 끼니마다 음식과 번호 풀이를 주고, 못 읽었거나 엇갈린 끼니는 이름만 따로 준다."""
    from app.modules.documents.menu_book import fetch, select_day

    return select_day(fetch(conn, org_id, classroom_id, day, day), day)


def allergy_answers(conn: Connection, org_id: UUID, day: date, meals: list[dict]):
    """그날 음식에 식단을 올린 사람이 단 답을 찾는 함수. (끼니, 음식, 품목)을 주면 yes·no·unknown이고, 답이 없으면 None이다."""
    saved = menu_questions.answers(conn, org_id, {m["document_id"] for m in meals})

    def told(meal, dish, item):
        row = saved.get((meal["document_id"], item))
        return row and row.foods.get(menu_questions.food_key(day, meal["meal"], dish))
    return told


def note_menu(conn: Connection, org_id: UUID, classroom_id: UUID, day: date) -> dict | None:
    """알림장 식사 줄에 쓸 그날 식단과 출처."""
    from app.modules.documents.menu_book import note_menu as menu

    return menu(conn, org_id, classroom_id, day)


def note_materials(conn: Connection, org_id: UUID, scope: Scope, day: date, *, lock=False) -> list[dict]:
    """마감 안내와 일정 대조는 적용 반·기간에 맞는 학부모 공개 확정 원문만 읽는다."""
    from dataclasses import replace

    rows = _chunks(conn, org_id, replace(scope, today=day), ["notice", "schedule"], lock=lock)
    docs = {r["document_id"]: document_row(conn, org_id, r["document_id"]) for r in rows}
    return [r for r in rows if (doc := docs[r["document_id"]]) and doc["visibility"] in ("parents", "all")
            and (doc["effective_from"] or day) <= day]


def forecast(scope: Scope, day: date) -> dict | None:
    if not 0 <= (day - scope.today).days <= public_sources.FORECAST_DAYS:
        raise ValueError("예보 범위 밖")
    data = public_sources.fetch_forecast(day)
    if data is None:
        return None
    return dict(doc_type="public_data", document_title=f"기상청 단기예보 {day}", location=str(day),
                content=public_sources.forecast_line(day, data), score=1.0, forecast_date=str(day),
                source_url=data["source_url"], fetched_at=data["fetched_at"], effective_to=day)


def law_article(scope: Scope, key: str) -> dict | None:
    if not isinstance(key, str) or key not in public_sources.law_topics():
        raise ValueError("법령표에 없는 키")
    fetched = public_sources.fetch_law(key)
    if fetched is None:
        return None
    topic, data = fetched["topic"], fetched["data"]
    return dict(doc_type="law", document_title=f"{topic['law_name']} {topic['article']}", location=topic["article"],
                content=data["text"], score=1.0, source_url=data["source_url"], fetched_at=data["fetched_at"])


def save_public_source(conn: Connection, org_id: UUID, source: dict) -> int:
    return store_public(conn, org_id, source["doc_type"], source["document_title"], source["source_url"],
                        source["fetched_at"], source["location"], source["content"], source.get("effective_to"))


def verified_evidence(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType,
                      evidence: list[dict]) -> list[dict]:
    """초안 저장·교체 직전에 문서 인용 전체를 현재 원문과 대조한다."""
    from agents.graphs.answer import _verified_evidence

    if not isinstance(evidence, list) or not all(isinstance(entry, dict) for entry in evidence):
        raise ValueError("문서 근거 목록이 필요해요")
    ids = [entry.get("chunk_id") for entry in evidence]
    if any(type(i) is not int or not 0 < i < 2**63 for i in ids):
        raise ValueError("문서 조각 번호가 필요해요")
    types = (*tools.allowed_doc_types(work_type), "law")
    if work_type != "complaint":
        types += ("public_data",)
    rows = _chunks(conn, org_id, scope, types, ids=ids, lock=True, for_reply=work_type in RECLASSIFY_TYPES)
    scores = {}
    for entry in evidence:
        scores.setdefault(entry["chunk_id"], entry.get("score"))
    candidates = {("document", str(r["chunk_id"])): dict(r, score=scores[r["chunk_id"]]) for r in rows}
    verified, valid = _verified_evidence(evidence, candidates, strict=True)
    if not valid:
        raise ValueError("원문과 맞지 않거나 사용할 수 없는 근거예요")
    return verified


def replace_evidence(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType,
                     card_id: UUID, evidence: list[dict]) -> None:
    verified = verified_evidence(conn, org_id, scope, work_type, evidence)
    from app.modules.cards.commands import replace_evidence as replace

    replace(conn, org_id, card_id, verified, scope=scope)


# 알림장 담당이 문서 담당 안쪽을 직접 부르지 않게 여는 읽기 창구들이에요.
def document_in_scope(user, document_id):
    from .ingest import in_scope
    return in_scope(user, document_id)


def document_row(conn: Connection, org_id: UUID, document_id):
    from .ingest import _row
    return _row(conn, org_id, document_id)


def other_child_names(conn: Connection, req: dict):
    from .answer import other_child_names as names
    return names(conn, req)


def rank_chunks(rows, query, day, limit):
    """호출자가 범위를 확인한 조각의 검색 순위를 반환한다."""
    return search.rank(rows, query, day, limit)


def query_terms(query):
    """행사 대조에서도 문서 검색과 같은 낱말 분리를 사용한다."""
    return search.terms(query)


def has_written_date(text: str, day: date, reference: date) -> bool:
    """일정 제안이 원문의 날짜·요일 의심을 확인하는 창구. 원문 공백은 그대로 전달한다."""
    from .event_extract import has_written_date as written

    return written(text, day, reference)
