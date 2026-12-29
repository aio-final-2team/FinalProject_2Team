"""그날 음식의 번호와 확인된 품목을 코드로 맞춘다. 번호로 못 가리면 식단을 올린 사람의 답을 보고, 답이 없으면 담임이 확인한다."""

import logging
from typing import NamedTuple
from uuid import uuid4

from sqlalchemy import text

from app.core.config import settings
from app.core.schedule import school_day
from app.modules.documents import ports as documents
from app.modules.memories.memories import load_allergy_items

log = logging.getLogger(__name__)
LOOKUP_ERROR = "식단과 알레르기 품목을 직접 확인해 주세요."


class Pair(NamedTuple):
    """아이의 주의 품목 하나와 그날 음식 하나. labels는 (번호, 풀이 이름), listed는 이 끼니의 번호가 말해 줄 수 있는 식품이다."""
    meal: str
    item: str
    dish: str
    labels: tuple
    listed: tuple
    answer: str | None  # 식단을 올린 사람의 답


def snapshot(conn, entry, children):
    """메모 원문은 읽지 않는다. 선점 후와 저장 직전의 입력이 같아야 AI 결과를 쓴다."""
    org, day = entry["org_id"], entry["note_date"]
    try:
        with conn.begin_nested():
            notes = {c: rows for c in children if (rows := load_allergy_items(conn, org, c, entry["author_id"]))}
            if not notes:
                return {}
            meals, missing = documents.day_meals(conn, org, entry["classroom_id"], day)
            # 방학 돌봄처럼 쉬는 날에도 알림장에 식단이 들어가면 확인한다. 식단이 없는 것은 쉬는 날이라 묻지 않는다.
            if not school_day(day, documents.closed_spans(conn, org)):
                missing = []
                if not meals:
                    return {}
            names = conn.scalars(text("""
                SELECT display_name FROM children WHERE org_id=:org UNION SELECT name FROM classrooms WHERE org_id=:org
            """), dict(org=org)).all()
            told = documents.allergy_answers(conn, org, day, meals)
    except Exception as error:
        log.warning("식단 알레르기 확인 실패 input_id=%s error_type=%s", entry["id"], type(error).__name__)
        return {c: ((), LOOKUP_ERROR) for c in children}
    checks = {}
    for child, records in notes.items():
        issues, pairs = [], []
        if missing:
            issues.append("식단을 읽지 못했어요. " + "·".join(missing) + "에 먹은 음식을 직접 확인해 주세요.")
        for record in records:
            items = record.get("items")
            if not isinstance(items, list) or not items or not all(documents.safe(v, names) for v in items):
                issues.append("품목 확인 필요 · 알레르기 메모를 직접 확인해 주세요.")
                continue
            for meal in meals:
                for dish in meal["dishes"]:
                    labels = tuple((int(n), name) for n, name in dish["names"].items())
                    if not all(documents.safe(v, names) for v in (dish["name"], *(n for _, n in labels if n))):
                        issues.append(f"{meal['meal']} 음식과 번호 풀이를 직접 확인해 주세요.")
                        continue
                    pairs.extend(Pair(meal["meal"], item, dish["name"], labels, documents.listed(meal),
                                      told(meal, dish["name"], item)) for item in items)
        checks[child] = tuple(dict.fromkeys(pairs)), " ".join(dict.fromkeys(issues))
    return checks


def compare(inputs, *, model=None):
    """연결을 반납한 뒤 AI가 답해 둔 것을 찾고 없는 것만 묻는다. 실패하면 번호로 못 가리는 것으로 본다."""
    pairs = {(p.item, p.dish, tuple(name for _, name in p.labels), p.listed) for group, _ in inputs.values() for p in group}
    try:
        return documents.learn_allergies(pairs, model=model, ai=bool(model) or settings.daily_note_writer == "graph")
    except Exception as error:
        log.warning("알레르기 품목·음식 읽기 실패 error_type=%s", type(error).__name__)
        return {}


def _problem(pair, known):
    kind, label = documents.allergy_verdict(pair.item, pair.dish, [n for _, n in pair.labels], pair.listed, known)
    if kind == "mark":
        number = next((n for n, name in pair.labels if label and name == label), None)
        if number is None:
            return f"{pair.meal}에 ‘{pair.dish}’ 음식이 있어요. 먹었는지 확인해 주세요."
        return f"{pair.meal} ‘{pair.dish}’에 {documents.circled(number)}{label} 표시가 있어요. 먹었는지 확인해 주세요."
    if kind == "clear" or pair.answer == "no":
        return None
    if pair.answer == "yes":
        return f"{pair.meal} ‘{pair.dish}’에 {pair.item} 재료가 들어가요. 먹었는지 확인해 주세요."
    return LOOKUP_ERROR


def checks(before, answers, current):
    found = {}
    for child, (pairs, issue) in current.items():
        prompts = [issue] if issue else []
        if before.get(child) != current[child]:
            prompts.append("식단이나 메모가 바뀌었어요. 오늘 먹은 음식을 직접 확인해 주세요.")
        else:
            prompts.extend(filter(None, (_problem(pair, answers) for pair in pairs)))
        if prompts:
            found[child] = dict(id=str(uuid4()), item_key="child", kind="sensitive", sentence=None, request_id=None,
                                problem=("알레르기 메모가 있는 아이예요. " if issue != LOOKUP_ERROR else "")
                                + " ".join(dict.fromkeys(prompts)))
    return found
