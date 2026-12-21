"""알림장 마감 한 번에 필요한 자료와 아이별 사진 도구를 모아 구성해요."""

import json
import re
from collections import defaultdict

from app.core.pii_fields import read_event_detail, read_rows
from agents.guardrails.injection import suspicious_chunk
from app.core.care import care_view
from app.core.note_activities import activity_evidence

from . import queries


def _care(box):
    rows = box._rows("""
        SELECT r.id::text,r.child_id::text,r.type,r.body,r.care_detail,e.action,
               jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail,e.created_at
        FROM design_b.care_items r LEFT JOIN design_b.care_events e ON (e.org_id,e.request_id)=(r.org_id,r.id)
        WHERE r.org_id=:org AND r.classroom_id=:class AND (r.created_at AT TIME ZONE 'Asia/Seoul')::date=:today
          AND (CAST(:child AS uuid) IS NULL OR r.child_id=:child)
          AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent)
          AND EXISTS (SELECT 1 FROM public.child_guardians g
                      WHERE (g.child_id,g.org_id,g.user_id)=(r.child_id,r.org_id,r.requester_id))
        ORDER BY r.created_at,r.id,e.id
    """, reads=("requests.body", "requests.care_detail"))
    groups, requests = defaultdict(list), defaultdict(list)
    for row in rows:
        row["detail"] = read_event_detail(row["detail"]) if row["action"] else None
        groups[row["id"]].append(row)
    for events in groups.values():
        r = events[0]
        care = care_view([e for e in events if e["action"]], r["type"], r["care_detail"])
        requests[r["child_id"]].append(dict(request_id=r["id"], type=r["type"], text=r["body"],
                                             result_line=care["result_line"], care=care))
    return requests


def _menu(box):
    rows = box._rows(r"""
        SELECT d.id AS document_id,d.title,c.content AS text
        FROM design_b.documents d JOIN design_b.document_chunks c ON (c.document_id,c.org_id)=(d.id,d.org_id)
        WHERE d.org_id=:org AND d.doc_type='menu' AND d.status='active' AND d.ingest_status='succeeded'
          AND d.visibility IN ('parents','all') AND (d.effective_from IS NULL OR d.effective_from<=:today)
          AND (d.effective_to IS NULL OR d.effective_to>=:today)
          AND (NOT EXISTS (SELECT 1 FROM design_b.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org)
               OR EXISTS (SELECT 1 FROM design_b.document_classrooms dc
                          WHERE dc.document_id=d.id AND dc.org_id=:org AND dc.classroom_id=:class))
        ORDER BY d.effective_from DESC NULLS LAST,d.created_at DESC,d.id,c.chunk_index
    """, reads=("documents.title", "text=document_chunks.content"))
    grouped, matches = {}, {}
    for row in rows:
        matches[row["document_id"]] = matches.get(row["document_id"], False) or bool(re.search(r"\|\s*" + str(box.s.today)[5:] + r"([^0-9]|$)", row["text"]))
        if row["document_id"] in grouped:
            grouped[row["document_id"]]["text"] += "\n" + row["text"]
        else:
            grouped[row["document_id"]] = row.copy()
    rows = sorted(grouped.values(), key=lambda r: not matches[r["document_id"]])[:1]
    return rows[0] if rows and not suspicious_chunk(rows[0]["text"]) else None


def day_dossier(box):
    """한 사건에 한 번만 구성해 작성기와 조회 도구에서 함께 써요."""
    if box.s.guardian_id:
        raise PermissionError("알림장 마감은 교직원 전용이에요")
    if box.dossier is not None:
        return box.dossier
    s = box.s
    calendar = box.call("calendar", {})
    photos = box.call("photo_status", {})
    classroom = box._rows("SELECT id,name FROM public.classrooms WHERE id=:class AND org_id=:org")[0]
    roster = read_rows(box._rows("SELECT id::text,display_name FROM public.children WHERE org_id=:org AND classroom_id=:class ORDER BY created_at,id"), "children")
    records = box._rows("""
        SELECT id,child_id::text,body FROM design_b.daily_records WHERE org_id=:org AND classroom_id=:class
          AND note_date=:today AND deleted_at IS NULL AND (CAST(:child AS uuid) IS NULL OR child_id=:child)
        ORDER BY created_at,id
    """, reads=("daily_records.body",))
    memos = defaultdict(list)
    for record in records:
        memos[record["child_id"]].append(record["body"])
    care, notes = _care(box), queries.child_notes(box)
    children = [dict(child_id=c["id"], display_name=c["display_name"], memo="\n".join(memos[c["id"]]),
                     care_notes=notes.get(c["id"], []), requests=care[c["id"]])
                for c in roster if not s.child_id or c["id"] == str(s.child_id)]
    payload = dict(input_id=box.event.id, note_date=s.today, classroom=classroom, activities=s.activities, supplies="",
                   activity_items=activity_evidence(s.activity_items), roster_names=[c["display_name"] for c in roster],
                   memories=queries.tones(box), children=children, menu=_menu(box))
    counts = dict(activities=len(s.activity_items) or int(bool(s.activities.strip())), records=len(records),
                  care=sum(len(c["requests"]) for c in children))
    box.dossier = dict(payload=json.loads(json.dumps(payload, default=str)), counts=counts, calendar=calendar, photos=photos)
    return box.dossier


class ChildPhotos:
    def __init__(self, box, child):
        self.box, self.child = box, child["child_id"]
        self.activities = {}
        for item in box.s.activity_items:
            for pid in [*item.get("photo_ids", []), item.get("cover_photo_id")]:
                if pid is not None and (not box.s.photo_ids or str(pid) in box.s.photo_ids):
                    self.activities.setdefault(str(pid), item)

    def specs(self):
        return [{"name": "child_photos", "description": "그날 이 아이 사진 메타데이터", "args": {"date": "YYYY-MM-DD"}}]

    def call(self, name, args):
        today = str(self.box.s.today)
        if name != "child_photos" or not isinstance(args, dict) or set(args) - {"date"} or args.get("date", today) != today:
            raise ValueError("사진 조회 범위 밖")
        if not self.activities:
            return []
        rows = self.box._rows("""
            SELECT p.id::text,f.decided_by IS NOT NULL AS confirmed FROM design_b.photos p
            JOIN design_b.photo_faces f ON (f.photo_id,f.org_id)=(p.id,p.org_id)
            JOIN design_b.child_consents a ON (a.org_id,a.child_id)=(p.org_id,f.child_id)
            WHERE p.org_id=:org AND p.classroom_id=:class AND p.taken_on=:today AND p.status<>'removed'
              AND f.child_id=:child AND f.decision='auto' AND a.face AND a.ai AND p.id=ANY(CAST(:ids AS uuid[]))
            ORDER BY p.created_at,p.id LIMIT 10
        """, child=self.child, ids=list(self.activities))
        return [dict(title=self.activities[r["id"]]["title"], content=self.activities[r["id"]]["text"],
                     photo_id=r["id"], tag="confirmed" if r["confirmed"] else "auto",
                     source=dict(type="photo", photo_id=r["id"])) for r in rows]
