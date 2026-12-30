"""현재 카드 전체에 새 글에서 명시한 칸만 적용해요. 기존 값은 재인용하지 않아요."""

from copy import deepcopy

from app.core.constants import MEDICATION_FIELDS
from app.modules.parent_ask import state
from app.modules.parent_ask.clock import to_hhmm


def _unquoted_change(raw, values, old, fields):
    return isinstance(raw, dict) and any(
        value is not None and value != "" and field not in values
        and "".join(str(value).split()) != "".join(str(old.get(field) or "").split())
        for field, value in raw.items() if field in fields
    )


def current(reading, choices):
    result = state.freeze(reading)
    sends = result.setdefault("sends", [])
    if not sends and reading.get("source") == "rule":
        sends.append(dict(type="inquiry", date_unclear=True, care={}))
    for choice in choices:
        index = int(choice["id"])
        if index >= len(sends):
            continue
        send = sends[index]
        if reading.get("source") == "rule" and choice.get("type"):
            send["type"] = choice["type"]
        if "dates" in choice:
            send.update(date=None, dates=list(choice["dates"]), date_unclear=not bool(choice["dates"]))
        if choice.get("dropped") and "dates" not in choice:
            days = send.get("dates") or ([send["date"]] if send.get("date") else [])
            send.update(date=None, dates=[day for day in days if day not in choice["dropped"]])
        if send["type"] == "medication":
            state.write_medications(send, state.medications(send, choice))
        elif "care" in choice:
            send["care"] = {**(send.get("care") or {}), **choice["care"]}
    result["choices"] = deepcopy(choices)
    result["state"] = "pending"
    return result


def plan(proposal, pending, today, *, text, opened=None, previous=(), closed=(), just_sent=None, chosen=None):
    """뜻은 patches의 작업/ID가 나타내요. 코드는 원문 인용·달력·형식과 유효한 ID만 봐요."""
    from app.core import parent_ask
    from app.modules.requests.care_read import READABLE, quoted_values

    sends = state.freeze(pending)["sends"]
    choices = deepcopy(pending.get("choices") or [])
    raw = proposal.get("send")
    rows = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    updates, new = list(proposal.get("patches") or []), []
    for row in rows:
        if row.get("draft_id") is not None and row.get("draft_action") in ("update", "replace", "add"):
            # 앞 계약의 응답도 같은 delta 적용기로 받아요. 새 지시문은 patches를 직접 내요.
            update = dict(id=str(row["draft_id"]), action=row["draft_action"], care=row.get("care") or {})
            if isinstance(row.get("meds"), list):
                update["meds"] = [dict(id=str(i), care=med) for i, med in enumerate(row["meds"])]
            for field in ("date", "days", "date_quote", "quote"):
                if row.get(field) is not None:
                    update[field] = row[field]
            updates.append(update)
        else:
            new.append(row)
    result = parent_ask.validate_many(dict(proposal, send=new), today, opened, text, previous,
                                      closed=closed, just_sent=just_sent, chosen=chosen)
    changed = []
    for update in updates:
        key = str(update.get("id", ""))
        if not key.isdigit() or int(key) >= len(sends):
            for send in sends:
                send["patch_error"] = "고칠 카드를 찾지 못했어요. 어느 부탁인지 다시 적어 주세요."
            continue
        send, index = sends[int(key)], int(key)
        send.pop("patch_error", None)
        choice = next((item for item in choices if item["id"] == key), None)
        kind, action = send["type"], update.get("action", "update")
        meds = state.medications(send) if kind == "medication" else []
        care = dict(meds[0] if len(meds) == 1 else send.get("care") or {})
        fields = READABLE.get(kind, ()) + (("pickup_time",) if kind == "pickup" else ())
        values = quoted_values(text, update.get("care"), fields)
        if _unquoted_change(update.get("care"), values, care, fields):
            send["patch_error"] = "고친 값을 이번 글에서 확인하지 못했어요. 바꿀 내용을 다시 적어 주세요."
        if "pickup_time" in values:
            values["pickup_time"] = to_hhmm(values["pickup_time"]) or values["pickup_time"]
        if action == "replace" and kind == "medication" and values.get("medication_name"):
            care, meds = {}, [{}]
        if kind == "pickup" and action == "replace" and (values.get("pickup_name") or values.get("pickup_relation")):
            care = {field: value for field, value in care.items()
                    if field not in ("pickup_name", "pickup_relation", "pickup_guardian_id")}
            if choice:
                for field in ("pickup_name", "pickup_relation", "pickup_guardian_id"):
                    (choice.get("care") or {}).pop(field, None)
        if kind == "medication" and len(meds) > 1 and values:
            send["patch_error"] = "고칠 약을 목록에서 골라 다시 말씀해 주세요."
            values = {}
        care.update(values)
        if kind == "medication" and len(meds) == 1:
            meds[0] = care
        elif kind != "medication":
            send["care"] = care
        if choice and "care" in choice and kind != "medication":
            choice["care"].update(values)
        if kind == "medication" and isinstance(update.get("meds"), list):
            for patch in update["meds"]:
                med_id = patch.get("id")
                med_values = quoted_values(text, patch.get("care"), MEDICATION_FIELDS)
                if med_id is None:
                    if med_values:
                        meds.append(med_values)
                    else:
                        send["patch_error"] = "추가할 약의 이름과 양을 다시 적어 주세요."
                elif str(med_id).isdigit() and int(med_id) < len(meds):
                    n = int(med_id)
                    if _unquoted_change(patch.get("care"), med_values, meds[n], MEDICATION_FIELDS):
                        send["patch_error"] = "약의 고친 값을 이번 글에서 확인하지 못했어요. 다시 적어 주세요."
                    if patch.get("action") == "replace" and not med_values.get("medication_name"):
                        send["patch_error"] = "바꿀 약 이름을 다시 적어 주세요. 앞 약은 남겨 두었어요."
                        continue
                    meds[n] = {**({} if patch.get("action") == "replace" else meds[n]), **med_values}
                else:
                    send["patch_error"] = "고칠 약을 찾지 못했어요. 어느 약인지 다시 적어 주세요."
        if kind == "medication":
            state.write_medications(send, meds, choice)
        if update.get("date") is not None or update.get("days") is not None or update.get("date_unclear"):
            quote = update.get("date_quote")
            if not isinstance(quote, str) or not quote.strip() or quote not in text:
                send["patch_error"] = "날짜를 바꿀 말이 분명하지 않아요. 할 날을 다시 골라 주세요."
            else:
                dates, off, more = [], [], False
                day = parent_ask._day(update.get("date"))
                if isinstance(update.get("days"), dict):
                    dates, off, more = parent_ask.care_days(update["days"], today, closed)
                elif day and 0 <= (day - today).days <= parent_ask.SEND_AHEAD_DAYS:
                    dates = [day]
                send.update(date=None, dates=[str(day) for day in dates], closed=[str(day) for day in off],
                            more=more, date_unclear=not dates)
                if choice:
                    choice["dates"] = list(send["dates"])
                    choice.pop("dropped", None)
        note = update.get("note")
        accepted_note = isinstance(note, str) and bool(note.strip()) and note in text
        quote = update.get("quote")
        part = (quote.strip() if isinstance(quote, str) and quote.strip() and quote in text
                else note.strip() if accepted_note and not (values or update.get("meds") or update.get("date_quote"))
                else text.strip())
        if values or update.get("meds") or update.get("date_quote") or accepted_note:
            body = send.get("body") or pending["text"]
            send["body"] = body if not part or part in body else (f"{body}\n{part}" if body else part)
            changed.append(index)
        else:
            send["patch_error"] = send.get("patch_error") or "고친 칸을 읽지 못했어요. 바꿀 내용을 다시 적어 주세요."
    added = state.freeze(dict(text=text, sends=result.get("sends") or []))["sends"]
    changed.extend(range(len(sends), len(sends) + len(added)))
    result["sends"] = [*sends, *added]
    result["_choices"] = choices
    result["changed_cards"] = sorted(set(changed))
    if changed:
        result["send"] = {field: value for field, value in result["sends"][changed[0]].items()
                          if field in ("type", "date", "dates", "closed", "more", "date_unclear",
                                       "care", "meds", "question")}
    return result
