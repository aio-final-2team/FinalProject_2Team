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


def allergy_check_message(reason, ambiguous=()):
    """애매한 말·이름 불일치 제거·형제 이름 혼입 시 보호자에게 보여 줄 확인 문구예요."""
    if reason == "other_child":
        return "다른 아이 이름이 함께 적혀 있어 바로 저장하지 않았어요. 아이별로 알레르기 목록에서 확인해 주세요."
    if reason == "unmatched_remove":
        if ambiguous:
            return f"{', '.join(ambiguous)} 항목이 지금 등록된 알레르기 목록에 없어 바로 빼지 않았어요. 이름이 다를 수 있으니 알레르기 목록에서 직접 고쳐 주세요."
        return "기존 알레르기 메모가 있어 바로 모두 지우지 않았어요. 알레르기 목록에서 직접 확인하고 지워 주세요."
    if reason == "ambiguous":
        if ambiguous:
            return f"{', '.join(ambiguous)} 내용이 분명하지 않아 알레르기를 바꾸지 않았어요. 알레르기 목록에서 직접 확인해 주세요."
        return "알레르기 변경 내용이 분명하지 않아 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요."
    return "알레르기 내용을 확인하지 못해 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요."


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


def allergy_snapshot(rows):
    """확인된 알레르기 행에서 (관리 품목, 관리 행 id 목록, 옛 메모 행 목록, 전체 읽힌 품목)을 나눠요.
    본문이 format_allergy_content(items)와 정확히 같은 행만 자동 합치기 대상이고,
    품목 미정 행과 본문에만 음식이 더 적힌 옛 메모는 그대로 옆에 둬요.
    """
    managed_items, managed_ids, legacy_rows, all_items = [], [], [], []
    for row in rows:
        mid = row.get("id")
        raw_items = row.get("items") if "items" in row else (row.get("structured") or {}).get("items")
        content = row.get("content") if isinstance(row.get("content"), str) else ""
        parsed = allergy_items(raw_items, content)
        for food in parsed or ():
            if food not in all_items:
                all_items.append(food)
        if parsed and content == format_allergy_content(parsed):
            if type(mid) is int and mid not in managed_ids:
                managed_ids.append(mid)
            for food in parsed:
                if food not in managed_items:
                    managed_items.append(food)
        else:
            legacy_rows.append(row)
    return managed_items, managed_ids, legacy_rows, all_items


def allergy_delta(data):
    """알레르기 후보에서 (added, removed, clear_all) 델타를 꺼내요. 품목 미정 메모면 None이에요."""
    if not isinstance(data, dict) or data.get("category") != "알레르기":
        return None
    clear_all = data.get("clear_all") is True or data.get("clear_allergy") is True
    if clear_all or "added" in data or "removed" in data:
        added = list(dict.fromkeys(v for v in (data.get("added") or ()) if isinstance(v, str)))
        removed = list(dict.fromkeys(v for v in (data.get("removed") or ()) if isinstance(v, str)))
        return (added, removed, clear_all) if (clear_all or added or removed) else None
    items = data.get("items")
    if isinstance(items, list) and items and all(isinstance(v, str) for v in items):
        return list(dict.fromkeys(items)), [], False
    return None


def apply_allergy_delta(current_items, *, added=(), removed=(), clear_all=False):
    """지금 확인된 관리 품목에 더하기·빼기·전체 해제를 적용해 (새 목록, 실제 더한 것, 실제 뺀 것, 목록에 없는 뺄 것)을 돌려줘요."""
    current = list(dict.fromkeys(current_items))
    if clear_all:
        return [], [], list(current), []
    added_clean = list(dict.fromkeys(added))
    removed_clean = list(dict.fromkeys(removed))
    unmatched = [x for x in removed_clean if x not in current]
    actual_removed = [x for x in removed_clean if x in current]
    kept = [x for x in current if x not in actual_removed]
    actual_added = [x for x in added_clean if x not in kept]
    return kept + actual_added, actual_added, actual_removed, unmatched


def project_allergy_candidate(content, data, current_items):
    """대기 알레르기 후보를 지금 확인된 관리 목록에 합쳐 확인 카드에 보일 값을 만들어요."""
    delta = allergy_delta(data)
    if delta is None:
        return {"content": content, "items": data.get("items") if isinstance(data.get("items"), list) else None,
                "existing_items": None, "removed_items": None, "clear_allergy": False}
    added, removed, clear_all = delta
    new_items, _, actual_removed, _ = apply_allergy_delta(current_items, added=added, removed=removed, clear_all=clear_all)
    clearing = clear_all or (not new_items and bool(actual_removed))
    shown = format_clear_allergy_content(actual_removed or list(current_items)) if clearing else (format_allergy_content(new_items) or content)
    return {"content": shown, "items": [] if clearing else new_items, "existing_items": list(current_items) if current_items else None,
            "removed_items": actual_removed or None, "clear_allergy": clearing}


def candidate_view(mid, cid, child_name, content, data, managed_items):
    return {"id": mid, "child_id": cid, "child_name": child_name, "category": data.get("category"),
            **project_allergy_candidate(content, data, managed_items)}


def allergy_check_view(child_id, child_name, detail, current_items):
    reason, ambiguous = detail.get("reason", "ambiguous"), list(detail.get("ambiguous_items") or [])
    return {"child_id": child_id, "child_name": child_name, "reason": reason,
            "message": detail.get("message") or allergy_check_message(reason, ambiguous),
            "existing_items": current_items or list(detail.get("existing_items") or []),
            "dropped_items": list(detail.get("dropped_items") or []), "ambiguous_items": ambiguous}


def project_pending_allergy_rows(items):
    """목록의 대기 알레르기 후보를 지금 확인된 관리 품목 기준으로 다시 계산해 보여 줘요."""
    by_child = {}
    for row in items:
        data = row.get("structured") or {}
        if (row["kind"] == "care_note" and row["confirm_status"] == "confirmed"
                and data.get("category") == "알레르기" and "superseded_by" not in data):
            by_child.setdefault(row["child_id"], []).append(row)
    managed = {cid: allergy_snapshot(rows)[0] for cid, rows in by_child.items()}
    for row in items:
        data = row.get("structured") or {}
        if row["kind"] == "care_note" and row["confirm_status"] == "pending" and "superseded_by" not in data and allergy_delta(data):
            proj = project_allergy_candidate(row["content"], data, managed.get(row["child_id"], []))
            row["content"] = proj["content"]
            row["structured"] = {**data, "items": proj["items"],
                                 **({"existing_items": proj["existing_items"]} if proj["existing_items"] else {}),
                                 **({"removed": proj["removed_items"]} if proj["removed_items"] else {}),
                                 **({"clear_allergy": True} if proj["clear_allergy"] else {})}
    return items


def plan_allergy_store(content, data, managed_items, managed_ids, legacy_rows, all_items, own_pending):
    """알레르기 델타 후보의 저장 여부·확인 안내·표시 본문을 정해요."""
    added, removed, clear_all = allergy_delta(data)
    _, actual_added, actual_removed, unmatched = apply_allergy_delta(
        managed_items, added=added, removed=removed, clear_all=clear_all)
    if unmatched:
        return False, {"reason": "unmatched_remove", "existing_items": all_items or managed_items, "ambiguous_items": unmatched}, content
    if clear_all and not managed_items:
        return False, ({"reason": "unmatched_remove", "existing_items": all_items} if legacy_rows else None), content
    if not clear_all and not actual_added and not actual_removed and len(managed_ids) == 1:
        return False, None, content
    key = (frozenset(added), frozenset(removed), clear_all)
    if any((d := allergy_delta(p)) and (frozenset(d[0]), frozenset(d[1]), d[2]) == key for p in own_pending):
        return False, None, content
    if clear_all:
        data["existing_items"] = list(managed_items)
    return True, None, project_allergy_candidate(content, data, managed_items)["content"]


def resolve_allergy_confirm(data, managed_items):
    """확정 시점의 관리 품목에 델타를 합쳐 (새 본문, 새 structured, 전체 해제 여부)를 돌려줘요."""
    added, removed, clear_all = allergy_delta(data)
    if clear_all:
        known_before = set(data.get("existing_items") or [])
        if known_before and any(item not in known_before for item in managed_items):
            raise ApiError(409, "INVALID_TRANSITION")
    new_items, _, actual_removed, _ = apply_allergy_delta(managed_items, added=added, removed=removed, clear_all=clear_all)
    if clear_all or (not new_items and bool(actual_removed)):
        return format_clear_allergy_content(actual_removed or managed_items), {**data, "category": "알레르기", "items": [], "clear_allergy": True}, True
    merged = format_allergy_content(new_items)
    if len(new_items) > ALLERGY_MAX_ITEMS or not merged:
        raise ApiError(409, "INVALID_TRANSITION")
    cleaned = {k: v for k, v in data.items() if k not in ("clear_all", "clear_allergy")}
    return merged, {**cleaned, "category": "알레르기", "items": new_items}, False


def _strip_masked_prefix(text):
    return re.sub(r"^(?:우리 )?○○\S* ", "", " ".join(text.split())) if isinstance(text, str) else ""


def _allergy_delta_candidate(raw, body, flat, names, *, review=None, alerts=None):
    """알레르기는 이번 말의 더하기·빼기·전체 해제·애매함만 원문과 대조해요. 기존 목록 합치기는 코드가 확정 때 해요."""
    def warn(reason, **extra):
        if alerts is not None:
            alerts.append({"reason": reason, **extra})

    raw_ambiguous = raw.get("ambiguous")
    if raw.get("needs_check") is True or (isinstance(raw_ambiguous, list) and raw_ambiguous):
        amb = [v for v in (raw_ambiguous if isinstance(raw_ambiguous, list) else [])
               if valid_allergy_item(v, names=names) and v in flat]
        warn("ambiguous", ambiguous_items=list(dict.fromkeys(amb)))
        return None

    raw_added = raw.get("added") if "added" in raw else (raw.get("items") if isinstance(raw.get("items"), list) else [])
    raw_added = [] if raw_added is None else raw_added
    raw_removed = [] if raw.get("removed") is None else raw.get("removed")
    clear_all = raw.get("clear_all") is True

    if not raw_added and not raw_removed and not clear_all:
        return "verbatim"

    if (not isinstance(raw_added, list) or not isinstance(raw_removed, list)
            or len(raw_added) > ALLERGY_MAX_ITEMS or len(raw_removed) > ALLERGY_MAX_ITEMS
            or any(not valid_allergy_item(v, names=names) or v not in flat for v in (*raw_added, *raw_removed))):
        warn("invalid_items")
        return None

    added = list(dict.fromkeys(raw_added))
    removed = list(dict.fromkeys(raw_removed))
    overlap = [x for x in added if x in removed]
    if overlap or (clear_all and added):
        warn("ambiguous", ambiguous_items=overlap or added)
        return None

    removed_quote = _strip_masked_prefix(raw.get("removed_quote"))
    quote_valid = (bool(removed_quote) and removed_quote in flat
                   and not SENSITIVE.search(removed_quote) and "[비공개]" not in removed_quote
                   and mask_child_names(removed_quote, names) == removed_quote)
    if removed and (not quote_valid or not all(x in removed_quote for x in removed)):
        warn("ambiguous", ambiguous_items=removed)
        return None
    if clear_all and not quote_valid:
        warn("ambiguous")
        return None

    if clear_all:
        return {
            "kind": "care_note",
            "content": "등록된 알레르기를 모두 지워요.",
            "structured": {"category": "알레르기", "clear_all": True, "clear_allergy": True, "removed_quote": removed_quote},
        }

    content = format_allergy_content(added) if added else f"알레르기에서 {', '.join(removed)} 빼기"
    if not content:
        warn("invalid_items")
        return None
    if added and any(needs_review(food, body) for food in added):
        if review is None or not review("care_note", content):
            warn("ambiguous", ambiguous_items=added)
            return None
    data = {"category": "알레르기"}
    if added:
        data["added"] = added
        data["items"] = added
    if removed:
        data["removed"] = removed
        data["removed_quote"] = removed_quote
    return {"kind": "care_note", "content": content, "structured": data}


def parent_candidates(candidates, body, names, existing=(), *, review=None, alerts=None):
    """기억 AI가 고른 후보에서 선만 지켜요. 반복인지·어떤 종류인지는 AI 판단을 따라요.

    원문 구절인지 확인하고, 돌봄을 선호로 저장할 우려가 있거나 이어진 두 문장을 함께 고른 후보는 한 번 더 물어요.
    알레르기는 이번 말의 더하기·빼기·전체 해제·애매함만 원문과 대조하고, 목록 합치기는 확정 시 코드가 해요.
    덧붙인 칸이나 모양이 틀린 칸은 그 칸만 빼요. 칸 때문에 보호자의 부탁을 버리지 않아요.
    """
    if not isinstance(candidates, list) or len(candidates) > 2:
        raise ValueError("보호자 기억 후보 형식 오류")
    flat = " ".join(body.split())
    for item in candidates:
        if not isinstance(item, dict) or item.get("kind") not in ("preference", "care_note"):
            continue
        raw = item.get("structured") if isinstance(item.get("structured"), dict) else {}
        old = item.get("replaces")
        if item["kind"] == "care_note" and raw.get("category") == "알레르기":
            checked = _allergy_delta_candidate(raw, body, flat, names, review=review, alerts=alerts)
            if checked is None:
                continue
            if checked != "verbatim":
                yield checked
                continue
            old = None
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
        if type(old) is int and any(
            m["id"] == old and m["kind"] == item["kind"]
            and not (item["kind"] == "care_note" and (m.get("structured") or {}).get("category") == "알레르기")
            for m in existing
        ):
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
