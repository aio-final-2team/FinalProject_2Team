"""알림장 준비물 줄. 원문은 여기서 모으고 뜻은 agents/supplies.py의 AI가 정해요.

자료 읽기(material)와 저장 직전 대조(settle)는 트랜잭션 안에서, AI에게 묻기(decide)는 연결을 돌려준 뒤에 해요.
선생님이 쓴 글은 어떤 경우에도 지우지 않아요. 어긋나거나 확인하지 못했으면 글과 확인을 함께 남겨요.
"""

import logging
from uuid import uuid4

from agents import supplies as ai
from agents.ask import About
from agents.graphs.daily_note import NO_SUPPLIES
from app.core.schedule import next_school_day
from app.modules.documents import ports as documents
from app.modules.orchestration.interfaces import Hold, HoldCode

log = logging.getLogger(__name__)
EMPTY = {"lines": [], "checks": [], "hold": None}


class Undecided(Exception):
    """연결을 쥔 채로는 AI에게 물을 수 없어요. 되돌린 뒤 밖에서 정해 다시 들어와요."""

    def __init__(self, material, payload):
        super().__init__("준비물 판단이 필요해요")
        self.material, self.payload = material, payload


def material(conn, scope, day, supplies, *, lock=False):
    """선생님이 쓴 글과, 다음 등원일에 이 반에 적용되는 학부모 공개 통신문·일정표 전체예요. '없음'이면 None이에요."""
    closed = documents.closed_spans(conn, scope.org_id)
    following = next_school_day(day, closed)
    if supplies.strip() and supplies.strip() in NO_SUPPLIES:
        return None
    return build(day, following, closed, supplies, documents.note_materials(conn, scope.org_id, scope, following, lock=lock))


def build(day, following, closed, supplies, rows):
    found = {}
    for row in rows:
        doc = found.setdefault(str(row["document_id"]), dict(
            document_id=str(row["document_id"]), title=row["document_title"], source=row["source"],
            effective_from=str(row["effective_from"]) if row.get("effective_from") else None, content="", audience=[]))
        doc["content"] += row["content"] + "\n"
        doc["audience"] += [line["fact"] for line in row.get("audience_lines", ())]
    return dict(day=str(day), following=str(following), closed_spans=[[str(a), b and str(b)] for a, b in closed],
                teacher=supplies.strip(), documents=list(found.values()))


def decide(material, payload, *, live, strict=False):
    """반마다 한 번 정해요. 대역(live=False)은 바깥을 부르지 않아요."""
    if material is None or not live:
        return stand_in(material)
    if not material["teacher"] and not material["documents"]:
        return EMPTY
    names, room = payload.get("mask_names") or (), (payload.get("classroom") or {}).get("name")
    try:
        return _decided(material, ai.read(material, About(names, (room,))))
    except Exception as error:  # noqa: BLE001 - 호출·답 모양·원문 대조 실패는 모두 선생님 확인으로 넘겨요
        log.warning("준비물 확인 실패 error_type=%s", type(error).__name__)
        kept = stand_in(material)
        if not material["documents"] and not strict:
            return kept
        source = _source(*(doc.get("title") for doc in material["documents"]))
        problem, action = ((f"준비물을 {source}와 견줘 보지 못했어요.", f"{source}와 맞는지 직접 확인해 주세요.") if material["teacher"] else
                           (f"{source}에서 준비물을 확인하지 못했어요.", f"{source}를 보고 챙길 것이 있으면 직접 적어 주세요."))
        return dict(kept, checks=[_check("check_failed", problem, action)], hold=Hold(HoldCode.ANSWER_GAP, problem))


def stand_in(material):
    """AI 없이도 선생님 글은 그대로 남겨요. 통신문은 읽지 못해 줄을 만들지 않아요."""
    return dict(EMPTY, lines=[_line(material["teacher"])]) if material and material["teacher"] else EMPTY


def settle(decided, before, now):
    """저장 직전 자료가 AI가 읽은 자료와 같을 때만 그 판단을 써요. 다르면 다시 묻지 않고 선생님께 넘겨요."""
    if before == now:
        return decided
    problem = "준비물을 확인하는 사이 올린 자료나 원 일정이 바뀌었어요."
    return dict(lines=decided["lines"] if now and now["teacher"] else [],
                checks=decided["checks"] + [_check("check_failed", problem, "올린 자료를 보고 준비물이 맞는지 확인해 주세요.")],
                hold=decided["hold"] or Hold(HoldCode.ANSWER_GAP, problem))


def _decided(material, rows):
    teacher = material["teacher"]
    checks = [check for row in rows if (check := _conflict(row, bool(teacher)))]
    if teacher:
        lines = [_line("\n".join(row["value"] for row in rows))]
    else:
        lines = [_line(row["value"], type="document", document_id=row["document_id"], document_title=row["document_title"])
                 for row in rows]
    return dict(lines=lines, checks=checks, hold=Hold(HoldCode.DATE_CONFLICT, checks[0]["problem"]) if checks else None)


def _source(*titles):
    """제목 끝 글자에 따라 조사가 바뀌지 않게 '자료'로 끝낸다."""
    names = " · ".join(f"‘{title}’" for title in titles if title)
    return f"{names} 자료" if names else "올린 자료"


def _conflict(row, teacher):
    if row["conflict"] is False:
        return None
    source = _source(row.get("document_title"))
    quote = " / ".join(row["quotes"])
    quote = quote[:120] + "…" if len(quote) > 120 else quote
    if row["conflict"] is None:
        problem = f"준비물이 {source}와 맞는지 확인해 주세요." if teacher else f"{source}의 준비물이 다음 등원일 것인지 확인해 주세요."
    elif teacher:
        problem = f"준비물이 {source}와 달라 보여요." if quote else "준비물에 적은 날짜가 맞는지 확인해 주세요."
    else:
        problem = f"{source}의 준비물 날짜가 서로 맞지 않아 보여요."
    action = f"{source}에 ‘{quote}’ 줄이 있어요. 보고 맞게 고쳐 주세요." if quote else "원이 여는 날인지 보고 맞게 고쳐 주세요."
    return _check("date_check", problem, action, row["value"])


def _line(value, **source):
    return dict(key="supplies", label="준비물", value=value, source=source or dict(type="teacher_input"))


def _check(kind, problem, action, sentence=None):
    return dict(id=str(uuid4()), item_key="supplies", kind=kind, problem=problem, action=action, sentence=sentence, request_id=None)
