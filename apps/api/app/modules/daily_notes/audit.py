"""교사 편집과 발송 이력. 원문은 이미 가정에 나간 판에만 보관한다."""

import json
import logging
import os
from collections import Counter, defaultdict
from datetime import UTC, datetime
from time import monotonic
from typing import get_args
from uuid import uuid4

from sqlalchemy import text

from agents.graphs import note_audit
from agents.graphs.daily_note import care_lines, source_request_ids
from app.api.schemas.views import OpenCheck
from app.core import ai_runs, note_activities, scope
from app.core.request_id import active_trace_id
from app.core.access_log import record_access
from app.core.care import care_view, result_line
from app.core.constants import CARE_REQUEST_TYPES
from app.core.errors import ApiError
from app.core.log_policy import best_effort, edit_metrics, fingerprint
from app.core.memory_rules import clock_times
from app.modules.daily_notes.events import record
from app.modules.documents import ports


def drafted_at(conn, note):
    return conn.scalar(text("""SELECT created_at FROM events WHERE daily_note_id=:id
        AND action='daily_note_drafted' ORDER BY id DESC LIMIT 1"""), {"id": note["id"]}) or note["created_at"]


def record_edit(conn, old, new, actor):
    since = datetime.now(UTC) - drafted_at(conn, old)
    edit = edit_metrics(old["content"], new["content"])
    record(conn, new, "daily_note_edited", actor_id=actor, from_status=old["status"],
           edit=edit, chars_before=edit["ai_chars"], chars_after=edit["final_chars"],
           version_from=old["version"], version_to=new["version"], seconds_since_draft=max(0, since.total_seconds()))


def regenerated(conn, old, saved, original, trigger):
    if old:
        record(conn, saved, "daily_note_regenerated", from_status=old["status"], trigger=trigger,
               prev_ai_sha=fingerprint(old["ai_original"])["sha"], new_ai_sha=fingerprint(json.loads(original))["sha"])


def resolution(check, old, new):
    def values(note):
        rid = check.get("request_id")
        return [i["value"] for i in note["content"]["items"] if i["key"] == check["item_key"]
                and (not rid or str(rid) in source_request_ids(i["source"]))]

    before, after = values(old), values(new)
    if before == after:
        return "keep"
    sentence = check.get("sentence")
    if sentence:
        # 초안에서 빼 둔 준비물을 교사가 확인하면 원문 그대로 다시 넣어요. 교사가 고친 게 아니에요.
        if not before and any(sentence in v for v in after):
            return "keep"
        if any(sentence in v and v in after for v in before):
            return "keep"
        removed = [v.replace(sentence, "", 1) for v in before]
        if [" ".join(v.split()) for v in removed if v.strip()] == [" ".join(v.split()) for v in after]:
            return "remove"
    return "remove" if len(after) < len(before) else "edit"


def resolved(conn, old, new, actor, ids):
    for check in old["open_checks"]:
        if check["id"] in ids:
            kind = check["kind"]
            record(conn, new, "daily_note_check_resolved", actor_id=actor, from_status=old["status"],
                   check_kind=kind if kind in get_args(OpenCheck.model_fields["kind"].annotation) else "unknown",
                   action=resolution(check, old, new))


@best_effort
def record_sent_version(conn, note, sent_at, reason=None, previous=None):
    with conn.begin_nested():
        # 기록 도입 전 발송되었거나 기록만 실패한 경우에도 정정 직전 판을 보존한다.
        versions = [(note, sent_at, fingerprint(reason)["sha"] if reason else None)]
        if previous and previous["sent_at"]:
            versions.append((previous, previous["corrected_at"] or previous["sent_at"], None))
        conn.execute(text("""INSERT INTO daily_note_sent_versions(org_id,note_id,version,content,sent_at,corrected_reason)
            VALUES (:org,:note,:version,CAST(:content AS jsonb),:at,:reason) ON CONFLICT (note_id,version) DO NOTHING
        """), [dict(org=n["org_id"], note=n["id"], version=n["version"], content=json.dumps(n["content"]),
                   at=at, reason=sha) for n, at, sha in versions])


@best_effort
def care_snapshot(conn, entry, user):
    from app.modules.daily_notes import review, runner

    by_child = defaultdict(dict)
    with conn.begin_nested():
        target = review.user_scope(conn, user, entry["classroom_id"])
        for r in runner.care_requests(conn, target, entry["note_date"]):
            rid, kind = str(r["id"]), r["type"]
            care = care_view(r["care_history"], kind, r["care_detail"])
            lines = care_lines([dict(request_id=rid, type=kind, text=r["body"], care=care)])
            by_child[r["child_id"]][rid] = (kind, [line["value"] for line in lines])
    return by_child


def care_counts(note, snapshot):
    if snapshot is None:
        return {}
    expected = snapshot[note["child_id"]]
    actual = defaultdict(list)
    for line in note["content"]["items"]:
        if line["key"] in CARE_REQUEST_TYPES:
            for rid in source_request_ids(line["source"]):
                actual[rid].append((line["key"], line["value"]))
    mismatch = Counter()
    for rid in actual.keys() | expected.keys():
        if rid in expected:
            kind, values = expected[rid]
            mismatch[kind] += actual[rid] != [(kind, v) for v in values]
        else:
            mismatch[actual[rid][0][0]] += 1
    return dict(care_checked=len(actual.keys() | expected.keys()), medication_mismatch=mismatch["medication"],
                pickup_mismatch=mismatch["pickup"])


def edit_pair(note, supplies):
    """시스템이 빼고 되살리거나 통신문에서 채운 준비물 줄은 문구가 그대로면 교사 수정에서 뺀다."""
    original, content = note["ai_original"], note["content"]
    before, after = ([i for i in n.get("items", []) if i["key"] == "supplies"] for n in (original, content))
    words = "\n\n".join(i["value"] for i in after)
    if not after or words not in (supplies, "\n\n".join(i["value"] for i in before)):
        return original, content
    return tuple({**n, "items": [*(i for i in n.get("items", []) if i["key"] != "supplies"), *after]}
                 for n in (original, content))


def sent(conn, note, actor, now, snapshot, supplies):
    record_sent_version(conn, note, now)
    record(conn, dict(note, status="sent"), "daily_note_sent", actor_id=actor, from_status="ready", feature="daily_note",
           edit=edit_metrics(*edit_pair(note, supplies), drafted_at(conn, note), note["confirmed_at"], now),
           **care_counts(note, snapshot))


def completion(req, current, body, *, actual_at=None):
    if body.decision != "complete":
        return {}
    kind = req["type"]
    care = dict(current, completed_at=True, result_line=result_line(kind, body.result_line, actual_time=body.actual_time, actual_at=actual_at))
    lines = care_lines([dict(request_id=str(req["id"]), type=kind, text=req["body"], care=care)])
    source = [req["body"], body.result_line, body.actual_time, *req["care_detail"].values()]
    known = Counter(t for v in source if isinstance(v, str) for t in clock_times(v))
    displayed = Counter(t for line in lines for t in clock_times(line["value"]))
    return dict(missing_requested_time=not care.get(f"{kind}_time"), empty_result=not (body.result_line or "").strip(),
                unexpected_time_count=(displayed - known).total())


@best_effort
def _denied(conn, user, document_id, child_id):
    with conn.begin_nested():
        row = ports.document_row(conn, user.org_id, document_id)
        if row and row["classroom_ids"]:
            child = scope.child_in_scope(user, child_id, connection=conn)
            if child["classroom_id"] not in row["classroom_ids"]:
                record_access(user=user, action="attach", resource_type="document", resource_id=document_id,
                              result="class_mismatch")


def document(conn, user, document_id, child_id):
    try:
        return ports.document_in_scope(user, document_id)
    except ApiError as error:
        if error.status == 404:
            _denied(conn, user, document_id, child_id)
        raise


def _uses_photo_model(provider):
    """사진 전송과 AI 제안 시간은 모델을 쓰는 공급자에서만 측정한다."""
    return provider == "openai"


@best_effort
def transfer(rows, allowed):
    if not _uses_photo_model(os.getenv("PHOTO_ACTIVITY_PROVIDER")):
        return
    for row in rows:
        state = ("undetected" if not row["face_count"] else "unconfirmed" if
                 row["ambiguous_face_count"] or row["unknown_face_count"] else "tagged")
        ok = row["id"] in allowed
        consent = row["ai_allowed"] and not row["consent_missing"]
        logging.getLogger(__name__).info("photo_activity consent_state=%s detection_state=%s allowed=%s blocked=%s",
                                        "complete" if consent else "missing", state, ok, not ok)


class Batch(note_audit.Batch):
    """호출 시점에는 첫 알림장 ID가 없다. 같은 실행에서 저장된 아이만 실제 판에 연결한다."""

    issues = staticmethod(ai_runs.note_issues)

    def __init__(self, payload, org_id):
        super().__init__(payload)
        self.org_id = org_id
        self.trace_id = active_trace_id.get() or str(uuid4())
        self.pending = f"draft:{self['input_id']}:{uuid4()}"
        self.called = set()

    def scope(self, child, role):
        child_id = child and child["child_id"]  # 반 공통 글을 읽는 호출은 아이가 없다
        self.called.add(child_id)
        return ai_runs.ai_run("daily_note", role, org_id=self.org_id, child_id=child_id, trace_id=self.trace_id,
                              target_type="note", target_id=self.pending)

    @best_effort
    def link(self, conn, child, note):
        if child in self.called:
            with conn.begin_nested():
                conn.execute(text("""UPDATE ai_runs SET target_id=:note WHERE org_id=:org AND child_id=:child
                    AND feature='daily_note' AND target_type='note' AND target_id=:pending"""),
                    dict(org=self.org_id, child=child, note=str(note), pending=self.pending))


def suggest(user, classroom_id, body, photos, names, skipped=()):
    start = monotonic()
    with ai_runs.ai_run("photo_activity", "suggest", org_id=user.org_id, target_type="classroom", target_id=classroom_id):
        result, provider = note_activities.suggest(body, photos, names, skipped)
    if not _uses_photo_model(provider):
        return result, provider, {}
    # shortcut: 직접 작성(manual_switch)은 웹의 선택 신호를 받기 전까지 미관측이라 키를 넣지 않는다.
    return result, provider, dict(elapsed_ms=round((monotonic() - start) * 1000))
