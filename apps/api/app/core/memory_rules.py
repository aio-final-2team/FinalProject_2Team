"""두 저장소가 같은 규칙 입력과 기억의 이름 가림을 써요."""

import re

from app.core.errors import ApiError
from app.core.constants import CARE_NOTE_CATEGORIES, RULE_TEXT_MAX_LENGTH, TONE_MAX_LENGTH
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive

HHMM = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
CLOCK = r"(?:(오전|오후)\s*)?(\d{1,2})(?::([0-5]\d)|시(?:\s*([0-5]?\d)분)?)"
# 병명과 가정사는 가려서 보내요. 인슐린·흡입기는 병명을 바로 드러내서 함께 가려요.
PRIVATE_DETAILS = re.compile(
    r"증후군|장애|질환|질병|천식|당뇨|뇌전증|아토피|ADHD|자폐|우울|이혼|소득|채무|"
    r"독감|수족구|폐렴|중이염|장염|코로나|인슐린|흡입기", re.I)
# 진료·약에 쓰는 말은 가리지 않고 재확인만 걸어요. "열나면 해열제 먹이지 말고 전화 주세요"처럼 부탁의 조건일 수 있어요.
MEDICAL = re.compile(
    r"진단|치료|병원|확진|처방|복용|수술|입원|진료|소아과|피부과|복약|투여|항생제|해열제|"
    r"외래|통원|의원|주사|투약|물약|(?<![가-힣])약|시럽|의사|감기|연고")
CARE_WORDS = r"알레르기|낮잠|잠들|등원|안아|낯가림|분리불안"
# 대역: 기억 모델이 없거나 실패했을 때만 일회성·종류·반복을 이 낱말로 가려요. 모델이 있으면 AI 판단을 따라요.
FALLBACK_ONE_OFF = r"오늘|내일|이번|하루만|일찍|다른\s*아이|친구|동생|형제"
FALLBACK_CONTACT = r"상담|연락|안내|알림|전화|메시지|문자"
FALLBACK_REPEAT = r"선호|항상|보통|평소|매번|평일|매주"
RULE_KEYS = ("after", "before", "weekdays")


def tone_contents(candidates, names, *, review=None):
    """말투인지는 기억 AI가 정해요. 이름을 가리고, 건강·가정사 단서가 있는 후보만 한 번 더 물어요."""
    for candidate in candidates:
        if not isinstance(candidate, dict) or candidate.get("kind") != "tone":
            continue
        content = candidate.get("content")
        if not isinstance(content, str):
            continue
        content = mask_child_names(content.strip(), names)
        if not content or len(content) > TONE_MAX_LENGTH or SENSITIVE.search(content):
            continue
        if has_private_words(content) and (review is None or not review("tone", content)):
            continue
        yield content


def validate_rule_json(rule_json):
    """규칙 계약: 객체이고, 상담 시간 조건 after·before는 HH:MM, weekdays는 적용할 요일(월=0~일=6) 목록이에요."""
    def invalid(field, problem):
        return ApiError(422, "VALIDATION_FAILED", fields=[{"field": field, "problem": problem}])
    if not isinstance(rule_json, dict):
        raise invalid("rule_json", "객체여야 해요")
    for key in ("after", "before"):
        if key in rule_json and (not isinstance(rule_json[key], str) or not re.fullmatch(HHMM, rule_json[key])):
            raise invalid(f"rule_json.{key}", "HH:MM이어야 해요")
    if "after" in rule_json and "before" in rule_json and rule_json["after"] >= rule_json["before"]:
        raise invalid("rule_json.before", "after보다 늦어야 해요")
    days = rule_json.get("weekdays")
    if "weekdays" in rule_json and (not isinstance(days, list) or not days
                                    or any(type(day) is not int or not 0 <= day <= 6 for day in days)):
        raise invalid("rule_json.weekdays", "0(월)~6(일) 정수 목록이어야 해요")


def clock_times(content):
    """'오후 4시'·'16:00' 같은 시각을 HH:MM으로 읽어요."""
    times = []
    for meridiem, hour, minute, korean_minute in re.findall(CLOCK, content):
        hour, minute = int(hour), int(minute or korean_minute or 0)
        if meridiem and 1 <= hour <= 12:
            hour = hour % 12 + (12 if meridiem == "오후" else 0)
        if hour < 24:
            times.append(f"{hour:02d}:{minute:02d}")
    return times


def has_private_words(content):
    """재확인할 단서예요. 사실인지, 일반 절차인지는 AI가 구분해요."""
    return any(words.search(content) for words in (PRIVATE_DETAILS, MEDICAL))


def masked_parent(content, names):
    """병명과 가정사는 가린 채 넘기고 저장할 때도 되돌리지 않아요."""
    return PRIVATE_DETAILS.sub("[비공개]", mask_sensitive(mask_child_names(content, names)))


def needs_review(content, body):
    """원문의 해당 문장에 단서가 있으면, 따로 떼어 낸 후보만 확인해요."""
    return has_private_words(content) or any(
        has_private_words(line) and content.rstrip(".!?。！？") in line
        for line in re.split(r"[.!?。！？\r\n]", body))


ALLERGY_ITEM_RE = re.compile(r"[가-힣a-zA-Z][가-힣a-zA-Z0-9 ·-]{0,15}")
ALLERGY_MAX_ITEMS = 12


def valid_allergy_item(value, *, names=()):
    """알레르기 품목 한 개의 모양·개인정보·아이 이름만 확인해요."""
    return (isinstance(value, str) and value.strip() == value
            and bool(ALLERGY_ITEM_RE.fullmatch(value))
            and not SENSITIVE.search(value) and "[비공개]" not in value
            and (not names or mask_child_names(value, names) == value))


def format_allergy_content(items):
    """알레르기 품목 전체를 담임·보호자·식단 대조가 함께 읽을 수 있는 한 줄로 만들어요."""
    if not items:
        return None
    joined = ", ".join(items)
    full = f"{joined} 알레르기가 있어요."
    if len(full) <= TONE_MAX_LENGTH:
        return full
    short = f"{joined} 알레르기"
    return short if len(short) <= TONE_MAX_LENGTH else None


def format_clear_allergy_content(removed):
    joined = ", ".join(removed)
    full = f"등록된 알레르기({joined})를 모두 지워요."
    return full if len(full) <= TONE_MAX_LENGTH else "등록된 알레르기를 모두 지워요."


def clean_allergy_items(values, *, names=()):
    """보호자 직접 알레르기 편집 입력의 모양과 길이를 확인해요."""
    def invalid(problem):
        return ApiError(422, "VALIDATION_FAILED", fields=[{"field": "items", "problem": problem}])
    if not isinstance(values, list) or len(values) > ALLERGY_MAX_ITEMS:
        raise invalid(f"최대 {ALLERGY_MAX_ITEMS}개까지 적을 수 있어요")
    cleaned = []
    for raw in values:
        if not isinstance(raw, str):
            raise invalid("음식 이름을 글자로 적어 주세요")
        item = " ".join(raw.split())
        if not valid_allergy_item(item, names=names):
            raise invalid("음식 이름만 1~16자로 적어 주세요")
        if item not in cleaned:
            cleaned.append(item)
    if cleaned and format_allergy_content(cleaned) is None:
        raise invalid("항목이 너무 길어요. 줄여서 적어 주세요")
    return cleaned


def allergy_check_message(reason, dropped=(), ambiguous=()):
    """조용한 누락·애매한 말·형제 이름 혼입 시 보호자에게 보여 줄 확인 문구예요."""
    if reason == "other_child":
        return "다른 아이 이름이 함께 적혀 있어 바로 저장하지 않았어요. 아이별로 알레르기 목록에서 확인해 주세요."
    if reason == "ambiguous":
        if ambiguous:
            return f"{', '.join(ambiguous)} 내용이 분명하지 않아 알레르기를 바꾸지 않았어요. 알레르기 목록에서 직접 확인해 주세요."
        return "알레르기 변경 내용이 분명하지 않아 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요."
    if dropped:
        return f"기존 알레르기({', '.join(dropped)})가 빠질 수 있어 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요."
    return "기존 알레르기 정보가 바뀔 수 있어 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요."


def allergy_items(values, content):
    """메모에 적힌 품목 전체를 확인해요. 일부만 확인되면 나머지를 놓칠 수 있어 미정이에요."""
    if not isinstance(values, list) or not 1 <= len(values) <= ALLERGY_MAX_ITEMS:
        return None
    if any(not valid_allergy_item(v) or v not in content for v in values):
        return None
    return list(dict.fromkeys(values))


def care_fields(data, content):
    """일반 돌봄도 판단을 마친 경우만 구분해요. 과거의 빈 분류는 미정이에요."""
    category = data.get("category")
    if category == "일반":
        return {"category": None, "category_checked": True}
    if category is None:
        return {}
    if category not in CARE_NOTE_CATEGORIES:
        raise ValueError("돌봄 분류 오류")
    if category == "알레르기":
        return {"category": category, "items": allergy_items(data.get("items"), content)}
    return {"category": category}


def time_fields(raw):
    """AI가 적은 칸에서 모양이 맞는 시각과 요일만 남겨요."""
    data = {key: raw[key] for key in ("after", "before") if isinstance(raw.get(key), str) and re.fullmatch(HHMM, raw[key])}
    if len(data) == 2 and data["after"] >= data["before"]:
        data = {}
    if type(raw.get("weekday")) is int and 0 <= raw["weekday"] <= 6:
        data["weekday"] = raw["weekday"]
    return data


def existing_allergy_snapshot(existing=(), existing_allergies=None):
    """지금 등록된 알레르기 기억의 (품목 목록, 품목 확인된 id 목록, 전체 알레르기 id 집합)을 뽑아요."""
    sources = list(existing_allergies) if existing_allergies is not None else [
        row for row in existing if isinstance(row, dict) and row.get("kind") == "care_note"
        and ((row.get("structured") or {}).get("category") == "알레르기" or row.get("category") == "알레르기")
    ]
    items, known_ids, all_ids = [], [], set()
    for row in sources:
        mid = row.get("id")
        if type(mid) is int:
            all_ids.add(mid)
        raw_items = row.get("items") if "items" in row else (row.get("structured") or {}).get("items")
        content = row.get("content") if isinstance(row.get("content"), str) else ""
        parsed = allergy_items(raw_items, content) if content else (
            list(dict.fromkeys(raw_items)) if isinstance(raw_items, list) and raw_items
            and all(valid_allergy_item(v) for v in raw_items) else None
        )
        if parsed:
            if type(mid) is int and mid not in known_ids:
                known_ids.append(mid)
            for food in parsed:
                if food not in items:
                    items.append(food)
    return items, known_ids, all_ids


def _strip_masked_prefix(text):
    return re.sub(r"^(?:우리 )?○○\S* ", "", " ".join(text.split())) if isinstance(text, str) else ""


def _needs_item_review(new_items, existing_items, body):
    added = [food for food in new_items if food not in existing_items]
    return any(needs_review(food, body) for food in added)


def _allergy_candidate(item, raw, body, flat, names, existing_items, known_ids, all_ids, *, review=None, alerts=None):
    """알레르기 후보는 기존 품목과 대조해 말없이 빠진 항목이 있으면 저장하지 않고 보호자 확인 안내를 남겨요."""
    def warn(reason, **extra):
        if alerts is not None:
            alerts.append({"reason": reason, "existing_items": list(existing_items), **extra})

    old = item.get("replaces")
    if raw.get("category") != "알레르기":
        # 기존 알레르기 행을 알레르기가 아닌 메모로 덮어쓰려 하면 조용한 누락으로 막아요.
        warn("silent_drop", dropped_items=list(existing_items), proposed_items=[])
        return None

    raw_ambiguous = raw.get("ambiguous")
    if raw.get("needs_check") is True or (isinstance(raw_ambiguous, list) and raw_ambiguous):
        amb = [v for v in (raw_ambiguous if isinstance(raw_ambiguous, list) else [])
               if valid_allergy_item(v, names=names) and (v in existing_items or v in flat)]
        warn("ambiguous", ambiguous_items=list(dict.fromkeys(amb)))
        return None

    raw_items = raw.get("items")
    if not isinstance(raw_items, list):
        # 품목 미정으로 기존 알레르기를 대체하면 기존 품목이 사라지므로 차단해요.
        if existing_items and type(old) is int and old in all_ids:
            warn("silent_drop", dropped_items=list(existing_items), proposed_items=[])
            return None
        return "verbatim"

    # 새 품목은 기존 등록 품목이거나 보호자 원문에 글자 그대로 있는 음식만 받아요.
    if len(raw_items) > ALLERGY_MAX_ITEMS or any(
        not valid_allergy_item(v, names=names) or (v not in existing_items and v not in flat) for v in raw_items
    ):
        if existing_items:
            warn("invalid_items", dropped_items=list(existing_items), proposed_items=[])
            return None
        return "verbatim"

    # 순서를 기존 항목 우선 + 새 항목 등장 순으로 고정해 중복 비교가 흔들리지 않게 해요.
    raw_set = list(dict.fromkeys(raw_items))
    new_items = [x for x in existing_items if x in raw_set] + [x for x in raw_set if x not in existing_items]
    missing = [x for x in existing_items if x not in new_items]

    raw_removed = raw.get("removed")
    declared_removed = [x for x in (raw_removed if isinstance(raw_removed, list) else [])
                        if isinstance(x, str) and x in existing_items]
    removed_quote = _strip_masked_prefix(raw.get("removed_quote"))
    quote_valid = (bool(removed_quote) and removed_quote in flat
                   and not SENSITIVE.search(removed_quote) and "[비공개]" not in removed_quote
                   and mask_child_names(removed_quote, names) == removed_quote)

    if missing:
        silent_dropped = [x for x in missing if x not in declared_removed]
        if silent_dropped or not quote_valid:
            warn("silent_drop", dropped_items=silent_dropped or missing, proposed_items=new_items)
            return None

    if not new_items:
        if not existing_items:
            return None
        content = format_clear_allergy_content(existing_items)
        data = {
            "category": "알레르기", "items": [], "removed": list(missing),
            "removed_quote": removed_quote, "existing_items": list(existing_items), "clear_allergy": True,
        }
        candidate = {"kind": "care_note", "content": content, "structured": data}
        if known_ids:
            candidate["replaces"] = known_ids[0]
            if len(known_ids) > 1:
                data["replaces_ids"] = list(known_ids)
        return candidate

    raw_content = _strip_masked_prefix(item.get("content"))
    verbatim_ok = (bool(raw_content) and len(raw_content) <= TONE_MAX_LENGTH and raw_content in flat
                   and not SENSITIVE.search(raw_content) and "[비공개]" not in raw_content
                   and mask_child_names(raw_content, names) == raw_content
                   and all(food in raw_content for food in new_items)
                   and not missing)
    if verbatim_ok:
        content = raw_content
        joined = re.search(r"[.!?。！？].*\S", content)
        if joined or needs_review(content, body):
            if review is None or not review("care_note", content):
                return None
    else:
        content = format_allergy_content(new_items)
        if not content:
            if existing_items:
                warn("invalid_items", dropped_items=list(existing_items), proposed_items=new_items)
            return None
        if _needs_item_review(new_items, existing_items, body):
            if review is None or not review("care_note", content):
                return None

    data = {"category": "알레르기", "items": new_items}
    if existing_items:
        data["existing_items"] = list(existing_items)
    if missing:
        data["removed"] = list(missing)
        data["removed_quote"] = removed_quote
    candidate = {"kind": "care_note", "content": content, "structured": data}
    if known_ids:
        candidate["replaces"] = known_ids[0]
        if len(known_ids) > 1:
            data["replaces_ids"] = list(known_ids)
    return candidate


def parent_candidates(candidates, body, names, existing=(), *, review=None, existing_allergies=None, alerts=None):
    """기억 AI가 고른 후보에서 선만 지켜요. 반복인지·어떤 종류인지는 AI 판단을 따라요.

    원문 구절인지 확인하고, 돌봄을 선호로 저장할 우려가 있거나 이어진 두 문장을 함께 고른 후보는 한 번 더 물어요.
    알레르기는 기존 등록 품목과 견줘 말없이 빠진 항목이 있으면 저장하지 않고 alerts에 확인 안내를 남겨요.
    덧붙인 칸이나 모양이 틀린 칸은 그 칸만 빼요. 칸 때문에 보호자의 부탁을 버리지 않아요.
    """
    if not isinstance(candidates, list) or len(candidates) > 2:
        raise ValueError("보호자 기억 후보 형식 오류")
    flat = " ".join(body.split())
    existing_items, known_ids, allergy_ids = existing_allergy_snapshot(existing, existing_allergies)
    for item in candidates:
        if not isinstance(item, dict) or item.get("kind") not in ("preference", "care_note"):
            continue
        raw = item.get("structured") if isinstance(item.get("structured"), dict) else {}
        old = item.get("replaces")
        if item["kind"] == "care_note" and (raw.get("category") == "알레르기" or (type(old) is int and old in allergy_ids)):
            checked = _allergy_candidate(
                item, raw, body, flat, names, existing_items, known_ids, allergy_ids, review=review, alerts=alerts)
            if checked is None:
                continue
            if checked != "verbatim":
                if "replaces" not in checked and type(old) is int and any(
                        m["id"] == old and m["kind"] == "care_note" for m in existing):
                    checked["replaces"] = old
                yield checked
                continue
        content = _strip_masked_prefix(item.get("content"))
        if (not content or len(content) > TONE_MAX_LENGTH
                or content not in flat or SENSITIVE.search(content) or "[비공개]" in content
                or mask_child_names(content, names) != content):
            continue
        data = time_fields(raw)
        if item["kind"] == "care_note":
            try:
                data |= care_fields(raw, content)
            except ValueError:
                pass  # 모르는 종류는 미정으로 두고 따로 물어요
        care_risk = item["kind"] == "preference" and (
            raw.get("category") not in (None, "", "일반") or re.search(CARE_WORDS, content))
        joined = re.search(r"[.!?。！？].*\S", content)  # "먹으면 빨개져요. 빼 주세요"처럼 이어진 말은 버리지 않고 물어요
        if care_risk or joined or needs_review(content, body):
            if review is None or not review(item["kind"], content):
                continue
        candidate = {"kind": item["kind"], "content": content, "structured": data}
        if type(old) is int and any(m["id"] == old and m["kind"] == item["kind"] for m in existing):
            candidate["replaces"] = old
        yield candidate


def fallback_parent_candidates(body):
    """기억 모델이 없거나 실패했을 때만 쓰는 낱말 대역이에요. 결과는 parent_candidates의 선을 그대로 거쳐요.

    AI의 반복 판단을 대신하니 반복 낱말이 있는 평서문만 고르고, 일회성·다른 아이 낱말이 있으면 아무것도 고르지 않아요.
    """
    if re.search(FALLBACK_ONE_OFF, body):
        return []
    found = []
    for sentence in re.findall(r"[^.!?。！？\r\n]+[.!?。！？]*", body):
        content = sentence.strip()
        if re.search(r"[?？]$", content) or not re.search(FALLBACK_REPEAT, content):
            continue
        if re.search(CARE_WORDS, content):
            found.append({"kind": "care_note", "content": content, "structured": {}})
        elif re.search(FALLBACK_CONTACT, content):
            times, data = clock_times(content), {}
            if len(times) == 1:
                data = ({"after": times[0]} if re.search(r"이후|부터", content)
                        else {"before": times[0]} if re.search(r"이전|까지", content) else {})
            days = [n for n, word in enumerate("월화수목금토일") if word+"요일" in content]
            found.append({"kind": "preference", "content": content,
                          "structured": {**data, **({"weekday": days[0]} if len(days) == 1 else {})}})
    return found[:2]


def rejection_content(reason_code, reason_text, names, *, review=None):
    """거절 이유에서 남길 글이에요. 건강·가정사 단서가 있는 문장만 물어 통과한 문장을 남기고, 못 물으면 빼요."""
    content = mask_sensitive(mask_child_names(reason_text or "거절 이유: " + reason_code, names))
    if not has_private_words(content):
        return content
    return "".join(line for line in re.findall(r"[^.!?。！？\r\n]+[.!?。！？\r\n]*", content)
                   if not has_private_words(line) or (review is not None and review("rejection_reason", line.strip()))).strip()


def checked_rule(reply, reason_code, names, *, review=None):
    """기억 AI의 규칙 제안에서 선만 지켜요. 공통 규칙이 없거나 개인 사실이 남았으면 None, 모양이 틀리면 ValueError예요."""
    if not isinstance(reply, dict) or "rule" not in reply:
        raise ValueError("규칙 제안 형식 오류")
    rule = reply["rule"]
    if rule is None:
        return None
    rule_text = rule.get("rule_text") if isinstance(rule, dict) else None
    data = rule.get("rule_json") if isinstance(rule, dict) else None
    data = {} if data is None else data
    if (not isinstance(rule_text, str) or not rule_text.strip() or len(rule_text.strip()) > RULE_TEXT_MAX_LENGTH
            or re.search(r"[\r\n]", rule_text) or SENSITIVE.search(rule_text)
            or mask_child_names(rule_text, names) != rule_text or not isinstance(data, dict)):
        raise ValueError("규칙 제안 형식 오류")
    data = {key: data[key] for key in RULE_KEYS if data.get(key) is not None}
    validate_rule_json(data)
    rule_text = rule_text.strip()
    if has_private_words(rule_text) and (review is None or not review("rule", rule_text)):
        return None
    return rule_text, {"reason_code": reason_code, **data}


def mask_child_names(content, names, *, replacement="○○", protected=(), spaced=False, anywhere=False):
    """이름 앞의 한글과 뒤의 낱말을 구분하고, 조사·호칭은 원문에 남겨요.

    anywhere는 가린 말을 나중에 되돌리는 자리에서만 써요. "단비네", "박단비", 띄어 쓰지 않은 글처럼 이름 앞뒤에 오는 말은
    끝이 없어서 글자가 같으면 모두 가려요. "새로운"의 '로운'도 가려지지만 되돌아와요. 한 글자 이름은 낱말 첫머리만 봐요("돌봄"의 '봄').
    """
    names = sorted({name for name in (*names, *protected) if name}, key=lambda name: (-len(name), name))
    if not names:
        return content
    suffix = r"(?:이?(?:가|은|는|을|를|의|에게|한테|랑|와|과|도|만|아|야|님)|이네|이)?서?[은는도만]?"
    words = [r"\s*".join(map(re.escape, name)) if spaced else re.escape(name) for name in names]
    if anywhere:
        pattern = "|".join(word if len(name) > 1 else rf"(?<![가-힣]){word}" for name, word in zip(names, words, strict=True))
    else:
        pattern = r"(?<![가-힣])(?:" + "|".join(words) + r")(?=" + suffix + r"(?:\W|$))"
    return re.sub(pattern, lambda m: m[0] if m[0] in protected else
                  replacement(m) if callable(replacement) else replacement, content)


def memory_page(items, saved, rules, kind, page, size, sort):
    """두 저장소가 같은 한 목록과 기존 종류별 칸을 돌려줘요."""
    items = [dict(row, title=(row.get("child_name") or "아이")+" 돌봄 메모" if row["kind"] == "care_note"
                  else {"tone": "말투", "preference": "선호", "rejection_reason": "거절 이유"}[row["kind"]],
                  source="memory") for row in items]
    for row in saved:
        items.append(dict(id=row["id"], kind="saved_answer", title=row["question"], content=row["answer"],
                          reason_code=None, structured={"status": row["status"]}, created_at=row["approved_at"], source="saved_answer"))
    for row in rules:
        items.append(dict(id=row["id"], kind="rule", title="상담·답변 규칙", title_generated=True, content=row["rule_text"],
                          reason_code=row["reason_code"], structured={"status": row["status"], **row["rule_json"]},
                          created_at=row["created_at"], source="rule"))
    items = [row for row in items if kind is None or row["kind"] == kind]
    items.sort(key=lambda row: (row["created_at"], (0, row["id"]) if isinstance(row["id"], int) else (1, str(row["id"]))), reverse=sort.startswith("-"))
    return {"items": items[(page-1)*size:page*size], "total": len(items), "page": page, "size": size,
            "saved_answers": saved if kind in (None, "saved_answer") else [], "rules": rules if kind in (None, "rule") else []}
