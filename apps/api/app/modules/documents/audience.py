"""안내문 문장마다 '누구에게 해당하나'를 AI가 제안하고 사람이 확인한다 (장부 Y-430).

한 조각에 여러 반의 말이 섞여 있을 수 있어서(낮잠은 만 3세만 / 만 4·5세는 휴식 / 이불은 금요일에…) 대상은 조각이 아니라
문장에 붙는다. 표 `document_chunk_audiences`: 줄 하나 = 조각 원문을 코드가 나눈 문장 하나 + 대상(원 전체·반 목록·만 나이).
- `proposed`는 AI 제안, `confirmed`는 사람이 확인한 값이다. **답에는 확인된 것만 쓴다**(`annotate`). 확인 전엔 지금과 똑같다.
- 대상을 안 적은 문장은 줄이 없고 '정해지지 않음'이다. 조각은 어떤 경우에도 빼지 않는다.
- 해당 여부는 코드가 아이의 반·나이로 계산해 조각의 `audience_lines`로 붙인다. 조각이 새로 만들어지면(새 판·다시 적재)
  줄은 같이 지워져서 처음부터 다시 확인받는다.
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import text

from agents import audience as ai
from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST


def _rooms(connection, org_id) -> list[dict]:
    return [dict(r) for r in connection.execute(text("""
        SELECT id, name, age_group FROM classrooms WHERE org_id=:org ORDER BY age_group NULLS LAST, name
    """), {"org": org_id}).mappings()]


def label(target, rooms) -> str:
    if target["kind"] == "all":
        return "원 전체"
    if target["kind"] == "age":
        return "·".join(f"만 {a}세 반" for a in target["ages"])
    names = {str(r["id"]): r["name"] for r in rooms}
    return "·".join(names.get(i, "알 수 없는 반") for i in target["classroom_ids"])


def applies(target, room) -> bool | None:
    """이 아이(반 room)가 대상인가. 나이를 몰라 못 가르면 None."""
    if target["kind"] == "all":
        return True
    if target["kind"] == "classrooms":
        return str(room["id"]) in target["classroom_ids"]
    return None if room["age_group"] is None else room["age_group"] in target["ages"]


def fact(line_text, target, room, rooms) -> tuple[str, bool | None]:
    result = applies(target, room)
    if target["kind"] == "all":  # 사람이 원 전체로 고른 문장. 해당 여부를 따로 말하지 않는다
        return f"'{line_text}' → 원 전체 안내예요.", result
    child = f"{room['name']}" + (f", 만 {room['age_group']}세" if room["age_group"] else "")
    verdict = {True: "해당돼요", False: "해당 안 돼요", None: "나이를 몰라 해당 여부를 알 수 없어요"}[result]
    return f"'{line_text}' → 이 안내의 대상: {label(target, rooms)}. 이 아이({child})는 {verdict}.", result


def annotate(connection, org_id, classroom_id, rows):
    """검색된 조각에 확인된 문장별 대상과 해당 여부를 사실로 붙인다. 확인된 줄이 없으면 그대로 돌려준다."""
    if classroom_id is None or not rows:
        return rows
    lines = connection.execute(text("""
        SELECT chunk_id, line_text, confirmed FROM document_chunk_audiences
        WHERE org_id=:org AND chunk_id = ANY(CAST(:ids AS bigint[])) AND confirmed IS NOT NULL ORDER BY id
    """), {"org": org_id, "ids": [r["chunk_id"] for r in rows]}).mappings().all()
    if not lines:
        return rows
    rooms = _rooms(connection, org_id)
    room = next((r for r in rooms if str(r["id"]) == str(classroom_id)), None)
    if room is None:
        return rows
    by_chunk = {}
    for line in lines:
        by_chunk.setdefault(line["chunk_id"], []).append(line)
    out = []
    for row in rows:
        found = []
        for line in by_chunk.get(row["chunk_id"], []):
            if not ai.in_chunk(line["line_text"], row["content"]):
                continue  # 원문이 달라졌으면 옛 확인은 따라오지 않는다
            sentence, result = fact(line["line_text"], line["confirmed"], room, rooms)
            found.append({"text": line["line_text"], "target": label(line["confirmed"], rooms),
                          "applies": result, "fact": sentence})
        out.append(dict(row, audience_lines=found) if found else row)
    return out


# ── 화면·API ─────────────────────────────────────────────

def _allowed(user, document_id):
    """올리기와 같은 줄: 담임은 자기 반 문서만(다른 반은 없는 것처럼 404), 원 전체 문서는 원장만."""
    from .ingest import in_scope

    row = in_scope(user, document_id)
    if user.role == "teacher" and not row["classroom_ids"]:
        raise ApiError(403, "FORBIDDEN_ROLE")
    if row["ingest_status"] != "succeeded":
        raise ApiError(409, "INVALID_TRANSITION")
    return row


def _model():
    from app.modules.documents.answer import graph_enabled

    if not graph_enabled():
        return None
    from agents.ask import NO_PERSON, Door

    return Door("안내문 대상 제안", NO_PERSON)


def view(user, document_id) -> dict:
    row = _allowed(user, document_id)
    with transaction() as connection:
        rooms = _rooms(connection, row["org_id"])
        chunks = connection.execute(text("""
            SELECT id, chunk_index, location, content FROM document_chunks
            WHERE document_id=:doc AND org_id=:org ORDER BY chunk_index
        """), {"doc": document_id, "org": row["org_id"]}).mappings().all()
        lines = connection.execute(text("""
            SELECT id, chunk_id, line_text, proposed, proposed_reason, confirmed, confirmed_at
            FROM document_chunk_audiences WHERE org_id=:org AND chunk_id = ANY(CAST(:ids AS bigint[])) ORDER BY id
        """), {"org": row["org_id"], "ids": [c["id"] for c in chunks]}).mappings().all()
        earlier = 0
        if row["supersedes_id"]:
            earlier = connection.scalar(text("""
                SELECT count(*) FROM document_chunk_audiences a JOIN document_chunks ch ON ch.id=a.chunk_id
                WHERE ch.document_id=:old AND ch.org_id=:org AND a.confirmed IS NOT NULL
            """), {"old": row["supersedes_id"], "org": row["org_id"]})
    by_chunk = {}
    for line in lines:
        by_chunk.setdefault(line["chunk_id"], []).append({
            "text": line["line_text"], "proposed": line["proposed"], "reason": line["proposed_reason"],
            "confirmed": line["confirmed"], "confirmed_at": line["confirmed_at"]})
    confirmed = sum(1 for line in lines if line["confirmed"] is not None)
    return {"document_id": row["id"], "classrooms": rooms,
            "chunks": [{"chunk_index": c["chunk_index"], "location": c["location"], "content": c["content"],
                        "lines": by_chunk.get(c["id"], [])} for c in chunks],
            "confirmed_count": confirmed, "proposed_count": sum(1 for line in lines if line["proposed"] is not None),
            # 새 판은 옛 판의 확인을 물려받지 않는다. 옛 판엔 확인이 있었는데 이 판엔 없으면 다시 확인이 필요하다.
            "reconfirm_needed": bool(earlier) and confirmed == 0}


def suggest(user, document_id, model=None) -> dict:
    """AI가 조각마다 문장별 대상을 제안한다. 확인된 값은 건드리지 않고, 확인 안 된 옛 제안만 새로 바꾼다."""
    row = _allowed(user, document_id)
    model = model or _model()
    if model is not None:
        with transaction() as connection:
            rooms = _rooms(connection, row["org_id"])
            chunks = connection.execute(text("""
                SELECT id, chunk_index AS index, location, content FROM document_chunks
                WHERE document_id=:doc AND org_id=:org ORDER BY chunk_index
            """), {"doc": document_id, "org": row["org_id"]}).mappings().all()
        try:
            # 올릴 때 이미 고른 반이 있으면(문서 전체의 대상) AI에게 같이 알려, 그 안에서 더 좁히는 문장만 적게 한다.
            names = [r["name"] for r in rooms if r["id"] in set(row["classroom_ids"])]
            with ai_run("document_audience", "suggest", org_id=row["org_id"], target_type="document", target_id=document_id):
                found = ai.suggest([dict(c) for c in chunks], rooms, model, {"title": row["title"], "classrooms": names})
        except Exception as error:  # noqa: BLE001 - 모델·전송 오류는 같은 모양으로 알린다
            raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
        ids = {c["index"]: c["id"] for c in chunks}
        with transaction() as connection:
            connection.execute(text("""
                DELETE FROM document_chunk_audiences WHERE org_id=:org AND confirmed IS NULL
                AND chunk_id = ANY(CAST(:ids AS bigint[]))
            """), {"org": row["org_id"], "ids": list(ids.values())})
            for index, items in found.items():
                for item in items:
                    connection.execute(text("""
                        INSERT INTO document_chunk_audiences (chunk_id, org_id, line_text, proposed, proposed_reason, proposed_at)
                        VALUES (:chunk, :org, :line, CAST(:target AS jsonb), :reason, now())
                        ON CONFLICT (chunk_id, line_text) DO UPDATE
                        SET proposed=EXCLUDED.proposed, proposed_reason=EXCLUDED.proposed_reason, proposed_at=now()
                    """), {"chunk": ids[index], "org": row["org_id"], "line": item["text"],
                           "target": json.dumps(item["target"]), "reason": item["reason"]})
    return view(user, document_id)


def confirm(user, document_id, items) -> dict:
    """items: [{chunk_index, text, target|None}]. target이 있으면 확인(제안과 다르면 고침), None이면 확인을 푼다."""
    row = _allowed(user, document_id)
    with transaction() as connection:
        rooms = _rooms(connection, row["org_id"])
        room_ages = {str(r["id"]): r["age_group"] for r in rooms}
        limit = {str(c) for c in row["classroom_ids"]}
        chunks = {c["chunk_index"]: c for c in connection.execute(text("""
            SELECT id, chunk_index, content FROM document_chunks WHERE document_id=:doc AND org_id=:org
        """), {"doc": document_id, "org": row["org_id"]}).mappings()}
        for item in items:
            chunk = chunks.get(item["chunk_index"])
            if chunk is None or not ai.is_sentence(item["text"], chunk["content"]):
                raise ApiError(422, "VALIDATION_FAILED")
            line = ai.clean(item["text"])
            if item["target"] is None:
                # 제안 없이 확인만 있던 줄은 지우고, AI 제안이 있던 줄은 확인만 푼다.
                connection.execute(text("""
                    DELETE FROM document_chunk_audiences
                    WHERE chunk_id=:chunk AND org_id=:org AND line_text=:line AND proposed IS NULL
                """), {"chunk": chunk["id"], "org": row["org_id"], "line": line})
                connection.execute(text("""
                    UPDATE document_chunk_audiences SET confirmed=NULL, confirmed_by=NULL, confirmed_at=NULL
                    WHERE chunk_id=:chunk AND org_id=:org AND line_text=:line
                """), {"chunk": chunk["id"], "org": row["org_id"], "line": line})
                continue
            target = ai.normalize(item["target"], room_ages)
            # 반 한정 문서의 줄은 그 문서가 닿는 반만 대상으로 고를 수 있다.
            if target is None or (limit and target["kind"] == "classrooms" and not set(target["classroom_ids"]) <= limit):
                raise ApiError(422, "VALIDATION_FAILED")
            connection.execute(text("""
                INSERT INTO document_chunk_audiences (chunk_id, org_id, line_text, confirmed, confirmed_by, confirmed_at)
                VALUES (:chunk, :org, :line, CAST(:target AS jsonb), :user, :now)
                ON CONFLICT (chunk_id, line_text) DO UPDATE
                SET confirmed=EXCLUDED.confirmed, confirmed_by=EXCLUDED.confirmed_by, confirmed_at=EXCLUDED.confirmed_at
            """), {"chunk": chunk["id"], "org": row["org_id"], "line": line, "target": json.dumps(target),
                   "user": user.id, "now": datetime.now(KST)})
    return view(user, document_id)
