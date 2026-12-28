"""장부 음식과 확인된 품목만 대조한다. 아이와 결과는 서버 안에서만 연결한다."""

import logging
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

import agents
from agents.ask import MASKED, ask
from agents.guardrails.sensitive import mask_sensitive
from app.core.config import settings
from app.core.memory_rules import mask_child_names
from app.core.schedule import school_day
from app.modules.documents import menu_book
from app.modules.documents.calendar import closed_spans

log = logging.getLogger(__name__)
LOOKUP_ERROR = "식단과 알레르기 품목을 직접 확인해 주세요."
PROMPT = Path(agents.__file__).with_name("prompts") / "menu_allergy.md"


def _items(conn, org, child, reader):
    from app.modules.memories.memories import load_allergy_items
    return load_allergy_items(conn, org, child, reader)


def _safe(value, names):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 100 and "○○" not in value
            and mask_sensitive(mask_child_names(value, names)) == value)


def snapshot(conn, entry, children):
    """메모 원문은 읽지 않는다. 선점 후와 저장 직전의 입력이 같아야 AI 결과를 쓴다."""
    org, day = entry["org_id"], entry["note_date"]
    try:
        with conn.begin_nested():
            if not school_day(day, closed_spans(conn, org)):
                return {}
            notes = {c: rows for c in children if (rows := _items(conn, org, c, entry["author_id"]))}
            if not notes:
                return {}
            meals, missing = menu_book.select_day(menu_book.fetch(conn, org, entry["classroom_id"], day, day), day)
            names = conn.scalars(text("""
                SELECT display_name FROM children WHERE org_id=:org UNION SELECT name FROM classrooms WHERE org_id=:org
            """), dict(org=org)).all()
    except Exception as error:
        log.warning("식단 알레르기 확인 실패 input_id=%s error_type=%s", entry["id"], type(error).__name__)
        return {c: ((), LOOKUP_ERROR) for c in children}
    dishes = [(m["meal"], dish) for m in meals for dish in m["dishes"]]
    checks = {}
    for child, records in notes.items():
        issues, pairs = [], []
        if missing:
            issues.append("식단을 읽지 못했어요. " + "·".join(missing) + "에 먹은 음식을 직접 확인해 주세요.")
        for record in records:
            items = record.get("items")
            if not isinstance(items, list) or not items or not all(_safe(v, names) for v in items):
                issues.append("품목 확인 필요 · 알레르기 메모를 직접 확인해 주세요.")
                continue
            for meal, dish in dishes:
                labels = tuple(dish["names"].values())
                if dish["uncertain"] or not all(_safe(v, names) for v in (dish["name"], *labels)):
                    issues.append(f"{meal} 음식과 번호 풀이를 직접 확인해 주세요.")
                    continue
                pairs.extend((meal, item, dish["name"], labels) for item in items)
        checks[child] = tuple(dict.fromkeys(pairs)), " ".join(dict.fromkeys(issues))
    return checks


def judge(pairs, *, model=None):
    """호출 하나의 입력은 아이를 식별할 수 없는 품목·음식·풀이 조합뿐이다."""
    if not pairs:
        return []
    if len(pairs) > 120:
        raise ValueError("대조할 음식이 많아요")
    response = ask("음식 확인", PROMPT.read_text(), {"pairs": pairs}, MASKED, model=model)
    if response is None:
        raise RuntimeError("음식 확인 응답 없음")
    answers = response.get("answers") if isinstance(response, dict) else None
    if not isinstance(answers, list) or len(answers) != len(pairs) or any(type(v) is not bool for v in answers):
        raise ValueError("음식 확인 결과 모양")
    return answers


def compare(inputs, *, model=None):
    """연결을 반납한 뒤 같은 조합은 한 번만 물어본다. 실패한 묶음만 담임에게 남긴다."""
    pairs = list(dict.fromkeys(p[1:] for group, _ in inputs.values() for p in group))
    result = {}
    if not model and settings.daily_note_writer != "graph":
        return result
    for start in range(0, min(len(pairs), 480), 120):
        batch = pairs[start:start + 120]
        try:
            result.update(zip(batch, judge(batch, model=model), strict=True))
        except Exception as error:
            log.warning("식단 알레르기 확인 실패 error_type=%s", type(error).__name__)
    return result


def checks(before, answers, current):
    found = {}
    for child, (pairs, issue) in current.items():
        prompts = [issue] if issue else []
        if before.get(child) != current[child]:
            prompts.append("식단이나 메모가 바뀌었어요. 오늘 먹은 음식을 직접 확인해 주세요.")
        else:
            for meal, item, dish, labels in pairs:
                answer = answers.get((item, dish, labels))
                if answer is None:
                    prompts.append("알레르기 대조를 마치지 못했어요. 오늘 먹은 음식을 직접 확인해 주세요.")
                elif answer:
                    prompts.append(f"{meal} ‘{dish}’에 {item} 성분이 있는지, 실제로 먹었는지 확인해 주세요.")
        if prompts:
            found[child] = dict(id=str(uuid4()), item_key="child", kind="sensitive", sentence=None, request_id=None,
                                problem=("알레르기 메모가 있는 아이예요. " if issue != LOOKUP_ERROR else "")
                                + " ".join(dict.fromkeys(prompts)))
    return found
