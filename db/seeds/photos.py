"""시연용 가상 사진을 원에 넣어요: 아이 프로필 사진과 식단표 점심의 급식 참고 사진.

데모 원과 사람별 QA 원이 같은 함수를 써요. 다시 실행해도 이미 있는 행·파일은 건드리지 않아요.
사진은 모두 AI로 만든 가상 사진이에요(실제 원아·실제 급식 아님).
"""

from sqlalchemy import text
from uuid import uuid5, NAMESPACE_URL

from app.core import class_photos, media
from app.mock import seed


def _write(name, data, *, field, replace=False):
    target = media.path(name)
    if target.is_file() and not (replace and media.read(name, field=field) != data):
        return
    media.write(name, data, field=field)


def seed_photos(connection, org_id=seed.ORG, child_id_of=lambda child_id: child_id, *, write_media=True):
    """0021 전 revision(왕복 시험)에서는 열·표가 없어 건너뛰어요."""
    if not connection.scalar(text("SELECT to_regclass('meal_photos') IS NOT NULL")):
        return
    # 퇴소 작업(withdraw_child)을 거친 아이의 프로필 사진은 다시 넣지 않아요.
    withdrawn = set(connection.scalars(text("""
        SELECT (detail->>'child_id')::uuid FROM events
        WHERE org_id=:org AND action='photo_scope_changed' AND detail->>'withdrawn'='true'
    """), {"org": org_id}))
    if connection.scalar(text("SELECT to_regclass('face_gallery') IS NOT NULL")):
        from app.core.class_photos import seed_gallery
        for original, source, embedding in seed_gallery():
            child_id = child_id_of(original)
            if child_id in withdrawn:
                continue
            connection.execute(text("""INSERT INTO face_gallery(id,org_id,child_id,embedding,source)
                SELECT :id,:org,:child,:embedding,:source WHERE EXISTS
                (SELECT 1 FROM children WHERE id=:child AND org_id=:org) ON CONFLICT (id) DO NOTHING"""),
                {"id": uuid5(NAMESPACE_URL, f"{org_id}:{child_id}:{source}"), "org": org_id,
                 "child": child_id, "embedding": class_photos.seal_embedding(embedding, table="face_gallery"), "source": source})
    for child in seed.CHILDREN:
        source, child_id = seed.profile_photo(child["id"]), child_id_of(child["id"])
        if source is None or child_id in withdrawn:
            continue
        name = f"profiles/{child_id}.jpg"
        current = connection.scalar(text("""
            UPDATE children SET profile_photo_path=coalesce(profile_photo_path, :path)
            WHERE id=:id AND org_id=:org RETURNING profile_photo_path
        """), {"path": name, "id": child_id, "org": org_id})
        if write_media and current == name:
            _write(name, source.read_bytes(), field="media.profile_photo")
    for meal in seed.meal_photos():
        data = meal["path"].read_bytes()
        metadata = media.inspect(data)
        name = f"meals/{org_id}/{meal['date']}.{metadata['extension']}"
        connection.execute(text("""
            INSERT INTO meal_photos(org_id, meal_date, main_dish, storage_path, media_type, size_bytes)
            SELECT :org, CAST(:date AS date), :dish, :path, :media_type, :size
            WHERE EXISTS (SELECT 1 FROM organizations WHERE id=:org)
            ON CONFLICT (org_id, meal_date) DO UPDATE SET main_dish=EXCLUDED.main_dish,
                storage_path=EXCLUDED.storage_path, media_type=EXCLUDED.media_type, size_bytes=EXCLUDED.size_bytes
        """), {"org": org_id, "date": meal["date"], "dish": meal["main_dish"], "path": name,
               "media_type": metadata["media_type"], "size": metadata["size_bytes"]})
        if write_media:
            # 급식 참고 사진은 시드만 넣어요. 식단표를 고쳐 사진을 다시 만들면 배포 때 새 사진으로 바꿔요.
            _write(name, data, field="media.meal_photo", replace=True)
