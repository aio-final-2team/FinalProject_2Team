"""열린 확인 카드에 이번 글이 말한 칸만 바꿔 넣어요. 무엇을 바꾸는지는 AI가 읽고, 코드는 그 값이 이번 글에 있는지와 날짜만 봐요."""

from copy import deepcopy

from app.core import parent_ask
from app.core.constants import MEDICATION_FIELDS
from app.modules.parent_ask.clock import to_hhmm

PERSON = ("pickup_name", "pickup_relation")


class Unread(ValueError):
    """AI가 낸 값을 이번 글에서 찾지 못했어요. 그 카드는 하나도 바꾸지 않아요."""


def _said(text, raw, old, fields):
    """이번 글에 글자 그대로 있는 값. 앞 카드의 값을 그대로 되풀이한 것은 빼요."""
    from app.modules.requests.care_read import quoted_values

    values = quoted_values(text, raw, fields)
    for field in fields:
        value = raw.get(field) if isinstance(raw, dict) else None
        if value and field not in values and "".join(str(value).split()) != "".join(str(old.get(field) or "").split()):
            raise Unread(field)
    return values


def _patched(card, patch, text, today, closed):
    """바뀐 카드와 이번 글에서 옮긴 구절들"""
    card, kind, said = deepcopy(card), card["type"], []
    replace = patch.get("action") == "replace"
    if kind == "medication":
        meds = card.get("meds") or [card.get("care") or {}]
        rows = [dict(row) for row in patch.get("meds") or []]
        if patch.get("care"):
            if len(meds) > 1:  # 어느 약인지 모르면 짐작하지 않아요
                raise Unread("medication")
            rows.insert(0, dict(id="0", care=patch["care"], action=patch.get("action")))
        for row in rows:
            new = row.get("id") is None
            if not new and (not str(row["id"]).isdigit() or int(row["id"]) >= len(meds)):
                raise Unread("medication")
            fresh = new or row.get("action") == "replace"
            old = {} if fresh else meds[int(row["id"])]
            values = _said(text, row.get("care"), old, MEDICATION_FIELDS)
            if fresh and not values.get("medication_name"):
                raise Unread("medication_name")
            said += values.values()
            if new:
                meds.append(values)
            else:
                meds[int(row["id"])] = {**old, **values}
        card.pop("meds", None)
        card["care"] = meds[0] if len(meds) == 1 else {}
        if len(meds) > 1:
            card["meds"] = meds
    elif kind == "pickup" and patch.get("care"):
        old = dict(card.get("care") or {})
        raw_care = patch["care"]
        method = raw_care.get("pickup_method") if isinstance(raw_care, dict) else None
        if method == "bus":
            old = {field: value for field, value in old.items() if field not in PERSON}
            card.pop("registered_person_chosen", None)
            values = _said(text, raw_care, old, ("pickup_time",))
            values["pickup_method"] = "bus"
            said += [v for k, v in values.items() if k != "pickup_method"]
            if isinstance(patch.get("note"), str) and patch["note"].strip() and patch["note"] in text:
                said.append(patch["note"].strip())
            elif not said:
                said.append(text.strip())
        else:
            values = _said(text, raw_care, old, (*PERSON, "pickup_time"))
            said += values.values()
            if method == "person" or any(values.get(field) for field in PERSON):
                old.pop("pickup_method", None)
                if method == "person":
                    values["pickup_method"] = "person"
            if replace and any(values.get(field) for field in PERSON):
                old = {field: value for field, value in old.items() if field not in PERSON}
                card.pop("registered_person_chosen", None)
        if "pickup_time" in values:
            values["pickup_time"] = to_hhmm(values["pickup_time"]) or values["pickup_time"]
        card["care"] = {**old, **values}
    if any(patch.get(field) for field in ("date", "days", "date_unclear")):
        quote = patch.get("date_quote")
        if not isinstance(quote, str) or not quote.strip() or quote not in text:
            raise Unread("date")
        day, days, off, more = parent_ask._day(patch.get("date")), [], [], False
        if isinstance(patch.get("days"), dict):
            days, off, more = parent_ask.care_days(patch["days"], today, closed)
        elif day and 0 <= (day - today).days <= parent_ask.SEND_AHEAD_DAYS:
            days = [day]
        days = [str(day) for day in days]
        card.update(date=days[0] if len(days) == 1 else None, dates=days if len(days) > 1 else [],
                    closed=[str(day) for day in off], more=more, date_unclear=not days)
        said.append(quote.strip())
    note = patch.get("note")
    if isinstance(note, str) and note.strip() and note in text:
        said.append(note.strip())
    return card, said


def plan(proposal, pending, today, *, text, closed=(), **options):
    """열린 카드 전체와 새 부탁을 차례대로 돌려줘요. changed_cards는 바뀌었거나 새로 생긴 카드 번호예요."""
    cards, changed = deepcopy(pending["sends"]), set()
    result = parent_ask.validate_many(proposal, today, text=text, closed=closed, **options)
    patches, added = proposal.get("patches") or [], result["sends"]
    shown = [index for index, card in enumerate(cards) if card["type"] in ("medication", "pickup")]  # AI가 본 카드와 같은 차례
    if added and not shown:  # 문의·상담 카드만 열려 있었으면 새로 읽은 부탁이 그 자리를 대신해요
        cards = []
    for patch in patches:
        if int(patch["id"]) >= len(shown):
            continue
        index = shown[int(patch["id"])]
        try:
            card, said = _patched(cards[index], patch, text, today, closed)
        except Unread:
            continue
        if said:
            # 한 글이 여러 부탁을 말했으면 그 카드의 구절만 붙여요. 글을 통째로 붙이면 보낸 뒤 다른 부탁이 또 접수돼요
            part = text.strip() if len(patches) == 1 and not added else " · ".join(dict.fromkeys(said))
            body = card.get("body") or ""
            cards[index] = dict(card, body=body if part in body else f"{body}\n{part}".strip())
            changed.add(index)
    changed.update(range(len(cards), len(cards) + len(added)))
    result["sends"] = [*cards, *added]
    result["changed_cards"] = sorted(changed)
    if changed:
        result["send"] = {field: value for field, value in result["sends"][min(changed)].items() if field != "body"}
    return result
