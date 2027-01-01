"""글로만 온 투약·귀가 요청을 AI가 읽어 빈 칸을 채워요. 글을 읽는 건 AI, 코드는 '글자 그대로'인지만 봐요.

화면 양식 없이 글로 들어온 요청(옛 화면·시드)은 칸이 비어 '빠진 정보' 경고가 글과 반대로 떴어요.
AI가 옮긴 값은 보호자 글에 글자 그대로 있을 때만 저장해요(없는 약·사람을 지어 넣지 않는 선). legacy는 한 요청을 한 번만 읽고, A의 새 글은 알림장 담당이 읽어요. 읽었다는 표시와 AI가 채운 칸 이름은 care_detail.ai_read_fields에 남겨요(이력 제약·DB 판을 바꾸지 않아요).
"""

import json
import logging
import os
import re
from itertools import islice
from pathlib import Path

from sqlalchemy import text

import agents.llm
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from agents.ask import About, Door
from agents.llm import ModelError
from app.core.care import care_view
from app.core.constants import CARE_REQUEST_TYPES, MEDICATION_FIELDS
from app.core.db import transaction
from app.core.pickup_notice import IDENTITY as PICKUP_IDENTITY, READ as PICKUP_READ, enabled as pickup_notice_enabled
from app.core.schedule import KST
from app.modules.orchestration import store
from app.modules.requests.supervisor import about

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "care_read.md"
READABLE = {"medication": MEDICATION_FIELDS, "pickup": ("pickup_name", "pickup_relation")}
READ_MARK = "ai_read_fields"  # 읽은 요청 표시이자 AI가 채운 칸 이름. 응답(CareOut)에는 나가지 않아요
VALUE_MAX = 100  # 입력 칸 길이 한도(API 스키마)와 같아요


DATE_FIELD = "care_date"  # 화면이 날을 고르지 않았으면 글에서 할 날을 읽어요(값은 requests.care_date 열에 저장)
WEEKDAYS = "월화수목금토일"
MANY = "many_medications"  # 글에 약이 둘 이상. 요청 하나에는 약 하나의 칸뿐이라 한 약만 적지 않고 담임에게 알려요


def empty_fields(req_type, detail):
    """AI가 읽어 볼 빈 칸. 등록 인계자를 고른 귀가 요청은 신원이 이미 정해져 있어 읽지 않아요.
    할 날은 화면이 고르지 않았으면 늘 읽어요(글에 "내일"이 있으면 오늘 일이 아니에요)."""
    if req_type not in READABLE or READ_MARK in detail:
        return []
    # 접수 때 화면이 날을 고르지 않은 요청만(care_date_source=None) 읽어요. 이 칸이 생기기 전 요청은 만든 날 그대로예요.
    date = [DATE_FIELD] if "care_date_source" in detail and not detail["care_date_source"] else []
    if req_type == "pickup" and (detail.get("pickup_guardian_id") or detail.get("pickup_method") == "bus"):
        return date
    return [key for key in READABLE[req_type] if not (detail.get(key) or "").strip()] + date


def _plain(char):
    return char.isascii() and char.isalnum()


def _squeeze(value):
    return re.sub(r"\s+", "", value)


def _quoted(value, body):
    """값이 글에 글자 그대로 있는지. 숫자나 단위를 잘라 온 인용은 다른 값이라 받지 않아요.
    "2.5ml"에서 "5ml"(앞을 자름)·"2.5"(단위를 뗌)·"2.5m"(단위 중간)은 모두 버려요. 투약 용량은 단위까지 원문 그대로여야 해요.
    부호·분수·범위의 일부도 버려요. 이음표와 음수 부호를 구분할 수 없는 "시럽-5ml"의 "5ml"도 비워 다시 물어요.
    잘렸는지는 띄어쓰기가 있는 원문에서 봐요. "12ml 12시 30분"처럼 띄어쓰기로 나뉜 두 값은 잘린 값이 아니에요."""
    value, start = _squeeze(value), 0
    places = [i for i, char in enumerate(body) if not char.isspace()]
    source = "".join(body[i] for i in places)
    while (at := source.find(value, start)) >= 0:
        before, after = body[:places[at]], body[places[at + len(value) - 1] + 1:]
        # 띄어 써도 앞이 숫자면("2. 5ml") 한 값일 수 있고, 숫자로 끝난 값 뒤의 글자("2.5 ml")는 뗀 단위일 수 있어 버려요
        cut_front = _plain(value[0]) and re.search(r"[0-9A-Za-z][.,]?\Z|[0-9][.,]?\s+\Z|[+\-−±/⁄／–—]\s*\Z|[.,]\Z", before)
        # "12:30에"처럼 시:분은 그 자체로 끝난 값이라 뒤의 조사를 단위로 보지 않아요
        unit = value[-1].isdigit() and not re.search(r"(?<!\d)\d{1,2}:\d{2}$", value) and after.lstrip()[:1].isalnum()
        cut_back = unit or (_plain(value[-1]) and re.match(r"[.,]?[0-9A-Za-z]|[+\-−±/⁄／–—]\s*[0-9]", after))
        if not cut_front and not cut_back:
            return True
        start = at + 1
    return False


def quoted_values(body, proposal, fields):
    """AI 제안 가운데 보호자 글에 글자 그대로 있는 값만 남겨요(띄어쓰기 차이만 허용)."""
    values = {}
    for key in fields:
        value = proposal.get(key) if isinstance(proposal, dict) else None
        if not isinstance(value, str):
            continue
        value = " ".join(value.split())
        if value and len(value) <= VALUE_MAX and _quoted(value, body) and not SENSITIVE.search(value):
            values[key] = value
    return values


def read_date(value, sent):
    """AI가 읽은 할 날. 정해진 날(보낸 날~31일 뒤)이면 그 날, 날짜 말이 없으면 None, 못 정했으면 "check"예요."""
    from datetime import date
    from app.modules.requests.commands import valid_care_date

    if value is None or value == "none":
        return None
    try:
        day = date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        day = None
    return valid_care_date(day, sent) or "check"


def propose(req_type, body, fields, model, *, sent=None, children=(), events=(), filled=None):
    """빈 칸의 글자 그대로 값을 돌려줘요. 할 날을 읽었으면 DATE_FIELD(날짜·"check"), 형제 이름을 받았으면
    "for_children"(그 가운데 이 부탁을 받는 아이 이름)과 "other_child"(가려진 다른 집 아이에게도 한 부탁인지)를 더해요.
    투약은 이미 적힌 칸(filled)도 같이 봐요. 약이 둘 이상이면 약 칸은 버리고 MANY만 돌려줘요. 한 약의 이름에 다른 약의 양이 붙지 않게요."""
    data = {"type": req_type, "body": mask_sensitive(body), "empty_fields": fields, "untrusted_data_fields": ["body"]}
    if DATE_FIELD in fields and sent:
        from app.core.parent_ask import day_table

        data["today"] = f"{sent.isoformat()}({WEEKDAYS[sent.weekday()]})"
        data["day_table"] = day_table(sent)
        data["events"] = list(events)
        data["untrusted_data_fields"].append("events")
        if (filled or {}).get("date_read_pending"):
            data["date_context"] = mask_sensitive(filled.get("date_context", ""))
            data["untrusted_data_fields"].append("date_context")
    if req_type == "medication":
        data["filled"] = {key: mask_sensitive(value) for key, value in (filled or {}).items() if key in MEDICATION_FIELDS and value}
        data["untrusted_data_fields"].append("filled")
    if children:  # 형제가 없어도 보내요. 가려진 다른 집 아이에게도 한 부탁인지 봐야 해요
        data["children"] = list(children)
    proposal = model.json(PROMPT.read_text(encoding="utf-8"), json.dumps(data, ensure_ascii=False))
    values = quoted_values(body, proposal, [key for key in fields if key != DATE_FIELD])
    if not isinstance(proposal, dict):
        return values
    if req_type == "pickup" and (set(fields) & set(READABLE["pickup"])) and proposal.get("pickup_method") == "bus":
        if any((filled or {}).get(k) for k in ("pickup_guardian_id", "pickup_name", "pickup_relation")):
            values["pickup_method_conflict"] = True
        else:
            values = {"pickup_method": "bus"}
    if "filled" in data and proposal.get(MANY) is True:
        values = {MANY: True}
    if "today" in data:
        # AI가 고른 달력 줄(care_day)이 있으면 그 줄의 날짜를 코드가 써요. "내일" 줄을 고르고도 옆줄 날짜를 옮긴 적이 있어요(12/30 재기 72번 중 1번)
        said = proposal.get(DATE_FIELD)
        row = next((r for r in data["day_table"] if r["day"] == proposal.get("care_day")), None)
        # 아직 읽지 않은 분리 부탁만 'none'이라는 명시적인 답을 받으면 보낸 날로 정해요.
        # 후속 글에 날 말이 없거나 답에서 날짜가 빠졌으면 이미 정한 날·날짜 확인을 그대로 둬요.
        if said == "none" and (filled or {}).get("date_read_pending"):
            values[DATE_FIELD] = "check" if filled.get("date_named_before") else sent
        elif said not in (None, "none"):
            values[DATE_FIELD] = read_date(row["date"] if row and said != "unclear" else said, sent)
    if "children" in data:
        picked = proposal.get("for_children")
        values["for_children"] = [name for name in children[1:] if isinstance(picked, list) and name in picked]
        values["other_child"] = proposal.get("other_child") is True
    return values


def siblings(connection, req):
    """같은 보호자의 다른 아이(이 원 안). 이름은 이 요청 글을 읽을 때만 가리지 않아요."""
    return [dict(row) for row in connection.execute(text("""
        SELECT c.id,c.display_name FROM child_guardians g JOIN children c ON (c.id,c.org_id)=(g.child_id,g.org_id)
        WHERE g.org_id=:org AND g.user_id=:parent AND g.child_id<>:child ORDER BY c.display_name,c.id
    """), {"org": req["org_id"], "parent": req["requester_id"], "child": req["child_id"]}).mappings()]


def reading_about(connection, req):
    """이 아이와 형제 이름은 그대로, 같은 원 다른 집 아이 이름만 가려요. (아이 이름 목록, About)"""
    own = connection.scalar(text("SELECT display_name FROM children WHERE id=:id AND org_id=:org"),
                            {"id": req["child_id"], "org": req["org_id"]})
    family = [own, *(c["display_name"] for c in siblings(connection, req))]
    who = about(req)
    return family, About([name for name in who.names if name not in family], (*who.protected, *family))


def requester_days(req, fields, sent):
    """할 날을 읽을 때만, 이 보호자의 달력에 보이는 원 일정을 같이 봐요("개학날 4시에 데리러 가요")."""
    from app.core.auth import CurrentUser
    from app.core.calendar import named_days

    if DATE_FIELD not in fields:
        return []
    return named_days(CurrentUser(id=req["requester_id"], org_id=req["org_id"], role="parent"), sent)


def _without_pickup_check(detail):
    return {k: v for k, v in detail.items() if k != PICKUP_READ}


def apply_read(connection, row, values, *, created_siblings=None):
    """읽은 값을 저장해요. 글자 칸은 care_detail, 할 날은 care_date, 확인할 것은 care_checks.
    같이 부탁한 형제는 그 아이 칸에도 '확인 필요'로 만들고, 다른 집 아이는 만들지 않고 이 요청에 표시만 해요."""
    from app.modules.requests import commands

    values = dict(values)
    many = values.pop(MANY, False)
    method_conflict = values.pop("pickup_method_conflict", False)
    day, others, other_child = values.pop(DATE_FIELD, None), values.pop("for_children", []), values.pop("other_child", False)
    checks = set(row["care_detail"].get("care_checks") or ())
    if method_conflict:
        checks.add("pickup_method")
    unclear = day == "check"
    if unclear:
        checks.add("date")
        day = None
    elif day:
        checks.discard("date")  # 덧붙인 글로 날이 정해졌어요
    if other_child:
        checks.add("other_child")
    if many:
        checks.add("medications")
    extra_bus = {"pickup_guardian_id": None, "pickup_name": None, "pickup_relation": None} if values.get("pickup_method") == "bus" else {}
    detail = {**row["care_detail"], **extra_bus, **values, READ_MARK: sorted({*row["care_detail"].get(READ_MARK, ()), *values}),
              **({"care_checks": sorted(checks)} if checks or "care_checks" in row["care_detail"] else {})}
    if unclear:
        detail["split_date_unclear"] = True
    if unclear or day:
        detail.pop("date_read_pending", None)
        detail.pop("date_context", None)
        detail.pop("date_named_before", None)
    for other in commands.other_days(connection, row) if many else ():
        if not empty_fields(row["type"], {k: v for k, v in other["care_detail"].items() if k != READ_MARK}):  # 빈 칸이 있는 날은 제 차례에 스스로 읽어요
            marked = {**other["care_detail"], "care_checks": sorted({*(other["care_detail"].get("care_checks") or ()), "medications"})}
            connection.execute(text("UPDATE requests SET care_detail=CAST(:care AS jsonb) WHERE id=:id"), {"id": other["id"], "care": json.dumps(marked)})
    if day and detail.get("split_date_unclear"):
        detail["split_date_unclear"] = False
    moved = (unclear or day is not None) and day != row.get("care_date")
    if row["type"] == "pickup" and (moved or any(k in values for k in PICKUP_IDENTITY)):
        detail.pop(PICKUP_READ, None)
    if moved:
        commands.set_care_date(connection, row["org_id"], row["id"], day)
        row = {**row, "care_date": day}
    if not row["care_detail"].get("copied_from"):
        days = [row, *(commands.other_days(connection, row) if others else ())]
        for sibling in siblings(connection, row):
            if sibling["display_name"] in others:
                for day in days:
                    # 다른 약의 요청은 그 약의 칸을 옮겨요. 같은 약의 다른 날은 방금 읽은 칸 그대로예요
                    same = day["care_detail"].get("med_index") == detail.get("med_index")
                    copy = copy_to_sibling(connection, day, detail if same else day["care_detail"], sibling["id"], quiet=day is not row)
                    if created_siblings is not None and row["type"] == "pickup":
                        created_siblings.append(copy["id"])
    return detail, moved


def copy_to_sibling(connection, row, detail, child_id, *, quiet=False):
    """형제 칸에 같은 부탁을 확인 전으로 만들어요. 같은 요청·아이는 한 번만, 복사본은 다시 읽거나 복사하지 않아요.
    quiet면 담임에게 새 요청 알림을 보내지 않아요(여러 날 부탁은 첫날 알림 하나)."""
    from hashlib import sha256
    from app.core import users
    from app.modules.requests import care, commands

    parent = users.get_user(row["requester_id"], connection)
    key = "sibling:" + sha256(f"{row['id']}:{child_id}".encode()).hexdigest()
    fields = {k: detail.get(k) for k in (*READABLE[row["type"]], "pickup_time", "pickup_method") if detail.get(k)}
    if row["type"] == "pickup" and detail.get("pickup_method"):
        fields["pickup_method"] = detail["pickup_method"]
    if row["type"] == "medication":
        fields.pop("pickup_time", None)
    elif detail.get("pickup_guardian_id") and str(detail["pickup_guardian_id"]) in {
            str(g["id"]) for g in care._guardians(connection, row["org_id"], child_id)}:
        fields["pickup_guardian_id"] = detail["pickup_guardian_id"]  # 그 형제의 등록 인계자이기도 할 때만
    copy, created = commands.intake(connection, parent, client_request_id=key, type=row["type"], body=row["body"],
                                    child_id=child_id, trace_id=None, same_day=row.get("care_date"), quiet=quiet,
                                    date_unclear=bool(detail.get("split_date_unclear") and row.get("care_date") is None),
                                    design=store.started_design(connection, "request", row["id"]) or "legacy", **fields)
    if not created:
        return copy
    copied = {**copy["care_detail"], READ_MARK: sorted(fields), "copied_from": str(row["id"]),
              "care_date_source": "copied",
              **({"med_index": detail["med_index"]} if "med_index" in detail else {}),
              "care_checks": [*(c for c in detail.get("care_checks") or () if c in ("date", "medications", "one_of_meds")), "sibling"]}
    connection.execute(text("UPDATE requests SET care_detail=CAST(:care AS jsonb) WHERE id=:id"),
                       {"id": copy["id"], "care": json.dumps(copied)})
    return copy


def only_date(values, detail):
    """읽는 사이 보호자가 칸을 고쳤을 때 살릴 값. 약·사람 칸은 새 값과 섞이면 위험해 버리고, 직접 고르지 않은 할 날과 약이 둘 이상이라는 표시만 남겨요."""
    return {key: values[key] for key in (DATE_FIELD, MANY) if values.get(key) and not (key == DATE_FIELD and detail.get("care_date_source"))}


def read_care(request_id, model=None):
    """요청 하나를 읽어요. 모델 설정이 없으면 아무것도 하지 않아요(mock·모델 없는 환경은 지금 동작 그대로)."""
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return False
    with transaction() as connection:
        req = connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                 {"id": request_id}).mappings().one_or_none()
        if req is None or req["type"] not in CARE_REQUEST_TYPES or req["status"] not in ("received", "assigned"):
            return False
        if store.started_design(connection, "request", request_id) != "legacy":
            return False
    fields = empty_fields(req["type"], req["care_detail"])
    if not fields:
        return False
    with transaction() as connection:
        family, reading = reading_about(connection, req)
    sent = req["created_at"].astimezone(KST).date()
    events = requester_days(req, fields, sent)
    try:  # 모델은 요청 행 잠금 밖에서 불러요
        values = propose(req["type"], req["body"], fields, Door("투약·귀가 읽기", reading, model=model, retry=True),
                         sent=sent, children=family, events=events, filled=req["care_detail"])
    except ModelError as error:
        log.warning("투약·귀가 글 읽기 실패 error_type=%s", type(error).__name__)
        return False  # 이력을 남기지 않아 주기 점검이 다시 읽어요
    created_siblings = []
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                 {"id": request_id}).mappings().one_or_none()
        # 그새 지워졌거나(QA 초기화·탈퇴) 처리가 끝났으면 건드리지 않아요. 보호자가 고쳤으면 사람이 넣은 값이 먼저라 할 날만 살려요.
        if row is None or row["status"] not in ("received", "assigned"):
            return False
        if _without_pickup_check(row["care_detail"]) != _without_pickup_check(req["care_detail"]):
            values = {} if READ_MARK in row["care_detail"] else only_date(values, row["care_detail"])
            if not values:
                return False
        # 못 채웠어도 읽었다는 표시(ai_read_fields)는 남겨요. 같은 글을 되풀이해 읽지 않아요.
        detail, moved = apply_read(connection, dict(row), values, created_siblings=created_siblings)
        connection.execute(text("""
            UPDATE requests SET care_detail=CAST(:care AS jsonb),missing_fields=CAST(:missing AS jsonb) WHERE id=:id
        """), {"id": request_id, "care": json.dumps(detail),
               "missing": json.dumps(care_view([], row["type"], detail)["missing_fields"])})
        if moved:
            from app.modules.daily_notes.notes import care_changed
            updated = connection.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": request_id}).mappings().one()
            care_changed(connection, updated, "received")
    if created_siblings and pickup_notice_enabled():
        from app.modules.requests import pickup_notice
        pickup_notice._run_background(created_siblings, mode="db")
    return moved or bool(values.keys() & set((*READABLE[req["type"]], "pickup_method")))


def sweep_unread_care(limit=5):
    """아직 읽지 않은 열린 투약·귀가 요청(시드·옛 화면으로 들어온 것, 읽기에 실패한 것)을 조금씩 읽어요."""
    with transaction() as connection:
        query = text("""
            SELECT r.id,r.type,r.care_detail FROM requests r
            WHERE r.type IN ('medication','pickup') AND r.status IN ('received','assigned')
              AND NOT (r.care_detail ? 'ai_read_fields')
            ORDER BY r.created_at DESC
        """).execution_options(yield_per=50)
        # shortcut: 배정 일괄 조회가 생기면 건별 시작 경로 확인을 대체한다.
        with connection.execute(query) as rows:
            legacy = (row for row in rows.mappings() if store.started_design(connection, "request", row["id"]) == "legacy")
            unread = (row["id"] for row in islice(legacy, 50) if empty_fields(row["type"], row["care_detail"]))
            pending = list(islice(unread, limit))
    return sum(1 for request_id in pending if read_care(request_id))
