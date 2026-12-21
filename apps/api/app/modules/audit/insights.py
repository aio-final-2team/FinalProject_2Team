"""발송·확정 시점의 AI 대비 수정량. 원문과 중간 저장 내역은 읽지 않는다."""

from datetime import date, datetime, time
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel
from collections import defaultdict
from statistics import mean, median
from decimal import Decimal
from app.core.pii_fields import event_query

from app.core import access_log
from app.core.errors import ApiError
from app.core.schedule import KST

Feature = Literal["daily_note", "reply", "consultation_note"]


class EditGroup(BaseModel):
    week: date
    feature: Feature
    classroom_id: UUID | None
    teacher_id: UUID
    count: int
    unchanged_rate: float
    avg_edit_distance: float
    avg_edit_ratio: float
    median_seconds_draft_to_confirm: float | None
    median_seconds_confirm_to_send: float | None


class Reactions(BaseModel):
    views: int
    followups: int
    reinquiries: int


class Insights(BaseModel):
    items: list[EditGroup]
    org_reactions: dict[Feature, Reactions]


def start_of_day(since):
    return datetime.combine(since, time.min, KST) if since else "-infinity"


def edit_insights(user, since=None, classroom_id=None):
    """교사별 통계 옆에 같은 기간 원 전체의 기능별 반응을 한 번씩만 둔다."""
    if user.role != "director":
        raise ApiError(403, "FORBIDDEN_ROLE")
    from app.core import scope
    from app.core.db import transaction
    start = start_of_day(since)
    with transaction() as conn:
        if classroom_id:
            scope.classroom_in_scope(user, classroom_id, connection=conn)
        rows = conn.execute(event_query("""
            SELECT date_trunc('week', e.created_at AT TIME ZONE 'Asia/Seoul')::date AS week,
                   e.actor_id AS teacher_id, jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail,
                   coalesce(i.classroom_id, r.classroom_id, (
                       SELECT (array_agg(s.classroom_id))[1] FROM classroom_staff s
                       WHERE (s.org_id, s.user_id)=(e.org_id, e.actor_id)
                         AND (s.valid_from IS NULL OR s.valid_from <= (e.created_at AT TIME ZONE 'Asia/Seoul')::date)
                         AND (s.valid_to IS NULL OR s.valid_to >= (e.created_at AT TIME ZONE 'Asia/Seoul')::date)
                       HAVING count(*)=1
                   )) AS classroom_id
            FROM events e
            JOIN users u ON (u.org_id,u.id)=(e.org_id,e.actor_id) AND u.role IN ('teacher','director')
            LEFT JOIN requests r ON (r.org_id,r.id)=(e.org_id,e.request_id)
            LEFT JOIN daily_notes n ON (n.org_id,n.id)=(e.org_id,e.daily_note_id)
            LEFT JOIN daily_note_inputs i ON (i.org_id,i.id)=(n.org_id,n.input_id)
            WHERE e.org_id=:org AND e.created_at>=:since AND e.actor_type='user'
              AND e.detail->>'feature'=ANY(:features)
              AND (e.action IN ('sent','daily_note_sent')
                   OR (e.detail->>'feature'='consultation_note' AND e.to_status='confirmed'))
            ORDER BY week DESC,e.detail->>'feature',classroom_id,teacher_id
        """),
            dict(org=user.org_id, since=start, features=list(get_args(Feature)))).mappings()
        groups = defaultdict(list)
        for row in rows:
            edit = row['detail'].get('edit') or {}
            if ((classroom_id is None or row['classroom_id'] == classroom_id)
                    and type(edit.get('unchanged')) is bool
                    and all(type(edit.get(k)) in (int, float) for k in ('edit_distance', 'edit_ratio'))):
                groups[(row['week'], row['detail']['feature'], row['classroom_id'], row['teacher_id'])].append(edit)
        items = []
        for (week, feature, room, teacher), edits in groups.items():
            timing = {}
            for name in ('seconds_draft_to_confirm', 'seconds_confirm_to_send'):
                values = [e[name] for e in edits if type(e.get(name)) in (int, float)]
                timing['median_' + name] = median(values) if values else None
            items.append(dict(week=week, feature=feature, classroom_id=room, teacher_id=teacher, count=len(edits),
                              unchanged_rate=mean(e['unchanged'] for e in edits),
                              avg_edit_distance=mean(Decimal(str(e['edit_distance'])) for e in edits),
                              avg_edit_ratio=mean(Decimal(str(e['edit_ratio'])) for e in edits), **timing))
    reactions = {f: access_log.reaction_counts(user.org_id, f, start) for f in get_args(Feature)}
    return Insights(items=items, org_reactions=reactions)
