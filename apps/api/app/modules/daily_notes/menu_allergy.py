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
from app.modules.documents import ports as documents
from app.modules.memories.memories import load_allergy_items

log = logging.getLogger(__name__)
LOOKUP_ERROR = "식단과 알레르기 품목을 직접 확인해 주세요."
PROMPT = Path(agents.__file__).with_name("prompts") / "menu_allergy.md"


def _safe(value, names):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 100 and "○○" not in value
            and mask_sensitive(mask_child_names(value, names)) == value)


def to_pair(item, dish, labels, listed):
    """마지막 칸은 이 음식의 표시를 믿어도 되는지다. 번호가 하나도 없는 음식은 빠뜨린 것일 수 있어 '없음'이다.

    풀이와는 글자 그대로 같을 때만 '있음'이다. '달걀'과 '난류'처럼 이름이 다르면 AI가 재료로 본다.
    """
    return item, dish, labels, "있음" if labels and item in listed else "없음"


def snapshot(conn, entry, children):
    """메모 원문은 읽지 않는다. 선점 후와 저장 직전의 입력이 같아야 AI 결과를 쓴다."""
    org, day = entry["org_id"], entry["note_date"]
    try:
        with conn.begin_nested():
            if not school_day(day, documents.closed_spans(conn, org)):
                return {}
            notes = {c: rows for c in children if (rows := load_allergy_items(conn, org, c, entry["author_id"]))}
            if not notes:
                return {}
            meals, missing = documents.day_meals(conn, org, entry["classroom_id"], day)
            names = conn.scalars(text("""
                SELECT display_name FROM children WHERE org_id=:org UNION SELECT name FROM classrooms WHERE org_id=:org
            """), dict(org=org)).all()
    except Exception as error:
        log.warning("식단 알레르기 확인 실패 input_id=%s error_type=%s", entry["id"], type(error).__name__)
        return {c: ((), LOOKUP_ERROR) for c in children}
    dishes = [(m["meal"], dish, m["listed"]) for m in meals for dish in m["dishes"]]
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
            for meal, dish, listed in dishes:
                labels = tuple(dish["names"].values())
                if dish["uncertain"] or not all(_safe(v, names) for v in (dish["name"], *labels)):
                    issues.append(f"{meal} 음식과 번호 풀이를 직접 확인해 주세요.")
                    continue
                pairs.extend((meal, *to_pair(item, dish["name"], labels, listed)) for item in items)
        checks[child] = tuple(dict.fromkeys(pairs)), " ".join(dict.fromkeys(issues))
    return checks


def _letters(pair):
    """품목, 그리고 음식 이름과 번호 풀이의 목록. 띄어쓰기는 뺀다."""
    item, *words = ("".join(str(v).split()) for v in (pair[0], pair[1], *pair[2]))
    return item, words


def judge(pairs, *, model=None, **extra):
    """호출 하나의 입력은 아이를 식별할 수 없는 품목·음식·풀이 조합과, 번호 풀이에 그 품목이 있는지뿐이다."""
    if not pairs:
        return []
    if len(pairs) > 120:
        raise ValueError("대조할 음식이 많아요")
    response = ask("음식 확인", PROMPT.read_text(), {"pairs": pairs, **extra}, MASKED, model=model)
    if response is None:
        raise RuntimeError("음식 확인 응답 없음")
    answers = response.get("answers") if isinstance(response, dict) else None
    if not isinstance(answers, list) or len(answers) != len(pairs) or any(type(v) is not bool for v in answers):
        raise ValueError("음식 확인 결과 모양")
    return answers


def compare(inputs, *, model=None, stats=None):
    """연결을 반납한 뒤 같은 조합은 한 번만 물어본다. 답을 못 받은 짝만 담임에게 남긴다."""
    pairs = list(dict.fromkeys(p[1:] for group, _ in inputs.values() for p in group))
    stats = {} if stats is None else stats
    stats.update(rechecked=[], errors=[])
    result = {}
    if not model and settings.daily_note_writer != "graph":
        return result

    def look(batch, **extra):
        try:
            return dict(zip(batch, judge(batch, model=model, **extra), strict=True))
        except Exception as error:
            log.warning("식단 알레르기 확인 실패 error_type=%s", type(error).__name__)
            stats["errors"].append(error)
            return {}

    # 번호 풀이나 음식 이름이 품목과 통째로 같으면 원 자료가 알려 준 것이라 묻지 않고 담임에게 알린다.
    for pair in pairs:
        item, words = _letters(pair)
        if item in words:
            result[pair] = True
    asked = [p for p in pairs if p not in result][:480]
    for start in range(0, len(asked), 120):
        result.update(look(asked[start:start + 120]))

    def again(batch, **why):
        """아니라고 한 짝을 다시 묻는다. 이번에 답을 못 받으면 아니라고 한 것도 지워 담임에게 남긴다."""
        answers = look(batch, **why)
        for pair in batch:
            result[pair] = answers.get(pair)
            stats["rechecked"].append([pair, result[pair], *why])

    # 표시가 근거가 못 되는 짝은 재료를 짐작한 답이라 한 번의 '아니다'로 끝내지 않는다.
    unsure = [p for p in asked if p[-1] == "없음" and result.get(p) is False]
    for start in range(0, len(unsure), 120):
        again(unsure[start:start + 120], no_number=True)
    # 품목 글자가 들어 있는데 아니라고 하면 그 짝만 한 번 더 묻는다. '무지개떡'의 '무'인지는 글자로 가릴 수 없다.
    for pair in asked:
        item, words = _letters(pair)
        if result.get(pair) is False and any(item in word for word in words):
            again([pair], same_letters=True)
    return result


def checks(before, answers, current):
    found = {}
    for child, (pairs, issue) in current.items():
        prompts = [issue] if issue else []
        if before.get(child) != current[child]:
            prompts.append("식단이나 메모가 바뀌었어요. 오늘 먹은 음식을 직접 확인해 주세요.")
        else:
            for meal, *pair in pairs:
                answer, (item, dish, *_) = answers.get(tuple(pair)), pair
                if answer is None:
                    prompts.append("알레르기 대조를 마치지 못했어요. 오늘 먹은 음식을 직접 확인해 주세요.")
                elif answer:
                    prompts.append(f"{meal} ‘{dish}’에 {item} 성분이 있는지, 실제로 먹었는지 확인해 주세요.")
        if prompts:
            found[child] = dict(id=str(uuid4()), item_key="child", kind="sensitive", sentence=None, request_id=None,
                                problem=("알레르기 메모가 있는 아이예요. " if issue != LOOKUP_ERROR else "")
                                + " ".join(dict.fromkeys(prompts)))
    return found
