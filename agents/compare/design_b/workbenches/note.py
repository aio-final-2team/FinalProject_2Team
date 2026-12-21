"""알림장 마감과 돌봄 확인을 사건·회차·업무별로 기록해요."""

import json

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_b import ledger
from app.core.care import care_view
from app.core.constants import CARE_REQUEST_TYPES

MEDICATION_LABELS = {"medication_name": "약 이름", "medication_dose": "투약 용량", "medication_time": "투약 시간"}


def _params(box):
    return dict(event=box.event.id, version=box.event.version, job=box.job,
                classroom=box.s.classroom_id, day=box.s.today)


def _record(box, status, summary):
    """원문 대신 입력 건수와 근거 식별자만 남겨요. 재조회로 이미 끝난 상태를 되돌리지 않아요."""
    with box.engine.begin() as conn:
        return conn.scalar(text("""
            INSERT INTO design_b.note_cases(event_id,version,job,classroom_id,note_date,status,dossier)
            VALUES (:event,:version,:job,:classroom,:day,:status,CAST(:summary AS jsonb))
            ON CONFLICT DO NOTHING RETURNING job
        """), _params(box) | dict(status=status, summary=json.dumps(summary, default=str))) is not None


def check_close(box, dossier):
    stop = holds.empty_close(**dossier["counts"])
    summary = dict(counts=dossier["counts"], photos=dossier["photos"],
                   calendar_ids=[row["id"] for row in dossier["calendar"]])
    first = _record(box, "held" if stop else "pending", summary)
    if stop and first:
        ledger.hold(box.engine, box.event, box.trace, box.job, stop.reason, stop.evidence)
        ledger.save_card(box, "needs_info", {"text": stop.needs_info})
    return stop


def finish_close(box, count):
    with box.engine.begin() as conn:
        conn.execute(text("""
            UPDATE design_b.note_cases SET status='done', dossier=dossier || jsonb_build_object('drafts',CAST(:n AS int))
            WHERE event_id=:event AND version=:version AND job=:job AND classroom_id=:classroom
              AND note_date=:day AND status='pending'
        """), _params(box) | {"n": count})


def care_job(box, day):
    if box.trace.actor == "note" and box.job in CARE_REQUEST_TYPES and day == box.s.today:
        return box.job
    return None


def review_care(box, rows):
    """접수·확인 상태인 요청만 교사에게 남겨요. 확인이나 완료를 대신 실행하지 않아요."""
    pending = [row for row in rows if row["status"] in ("received", "assigned")]
    ids = [str(row["id"]) for row in pending]
    summary = {"requests": len(rows), "pending_ids": ids}
    if not pending:
        _record(box, "done", summary)
        return {}
    label = "투약" if box.job == "medication" else "귀가"
    lines, missing = [], {}
    for row in pending:
        fields = care_view([], row["type"], row["care_detail"] or {})["missing_fields"]
        if fields:
            missing[row["id"]] = fields
            names = "·".join(MEDICATION_LABELS[key] for key in fields)
            lines.append(f"투약 요청에 {names} 정보가 빠져 있어요. 보호자에게 확인할 때까지 투약을 보류해 주세요.")
        if row["body"]:
            lines.append(row["body"])
    if len(missing) < len(pending):
        lines.insert(0, f"{label} 요청 확인 대기 중이에요. 처리 여부를 확인해 주세요.")
    card = ledger.save_card(box, "needs_info", {"purpose": box.job, "text": "\n".join(lines), "evidence_ids": ids})
    _record(box, "pending" if missing else "done", summary)
    if missing:
        box.care_reviews[box.job] = card
    return missing
