"""실행기가 정한 아이·날짜·알림장 입력의 사진 메타데이터만 읽어요."""

from datetime import date

from sqlalchemy import text

from app.core.db import transaction
from app.modules.documents.tools import _check_keys
from app.modules.photos import ports


class NoteToolbox:
    def __init__(self, org_id, classroom_id, child_id, note_date, *, activity_items, target=None):
        self.target = target
        self.org_id, self.classroom_id, self.child_id = org_id, classroom_id, child_id
        self.note_date = str(note_date)
        # 현재 실행의 입력 한 건만 사용해요. 같은 사진이 여러 활동에 있으면 첫 항목이에요.
        self.activities = {}
        for item in activity_items:
            for photo_id in [*item.get("photo_ids", []), item.get("cover_photo_id")]:
                if photo_id is not None:
                    self.activities.setdefault(str(photo_id), (item["title"], item["text"]))

    def specs(self):
        # 평가한 FixtureToolbox(note_gather.py)와 글자까지 같아야 해요. 시험이 둘을 비교해요.
        return [{"name": "child_photos", "description": "그날 이 아이 사진 메타데이터",
                 "args": {"date": "YYYY-MM-DD"}}]

    def call(self, name, args):
        if name != "child_photos":
            raise ValueError("없는 도구예요")
        _check_keys(args, ("date",) if isinstance(args, dict) and "date" in args else ())
        if args.get("date", self.note_date) != self.note_date:
            raise ValueError("요청 날짜가 도구함 범위를 벗어났어요")
        if not self.activities:
            return []
        with transaction() as connection:
            if self.target:
                if (self.target.classroom_id, str(self.target.child_id)) != (self.classroom_id, str(self.child_id)):
                    raise PermissionError("아이 또는 반이 달라요")
                rows = ports.child_photos(connection, self.org_id, self.target, date.fromisoformat(self.note_date))
                photos = [p for p in rows if str(p["id"]) in self.activities][:10]
            else:
                photos = connection.execute(text("""
                    SELECT p.id, f.decided_by IS NOT NULL AS confirmed
                    FROM class_photos p JOIN class_photo_faces f
                      ON (f.photo_id,f.org_id)=(p.id,p.org_id)
                    JOIN children c ON (c.id,c.org_id,c.classroom_id)=(f.child_id,p.org_id,p.classroom_id)
                    WHERE p.org_id=:org AND p.classroom_id=:class AND p.taken_on=:day
                      AND p.status<>'removed' AND f.child_id=:child AND f.decision='auto'
                      AND p.id=ANY(CAST(:ids AS uuid[]))
                    ORDER BY p.created_at,p.id LIMIT 10
                """), {"org": self.org_id, "class": self.classroom_id, "child": self.child_id,
                       "day": self.note_date, "ids": list(self.activities)}).mappings().all()
        return [{"title": self.activities[str(p["id"])][0], "content": self.activities[str(p["id"])][1],
                 "photo_id": str(p["id"]), "tag": "confirmed" if p["confirmed"] else "auto",
                 "source": {"type": "photo", "photo_id": str(p["id"])}} for p in photos]
