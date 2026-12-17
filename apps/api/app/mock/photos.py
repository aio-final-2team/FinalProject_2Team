"""75~77번 API의 모의 판. 가상 원본의 암호화 사본을 권한 확인 뒤 줘요."""

from datetime import date

from app.core import media
from app.core.errors import ApiError
from app.core.photos import check_range, meal_view, media_type
from app.mock import seed, store


def profile_file(user, child_id):
    with store._lock:
        child = store.state().children.get(child_id)
        allowed = child is not None and child.org_id == user.org_id and (
            user.id in child.guardian_ids if user.role == "parent"
            else user.role == "director" or child.classroom_id in store.classroom_ids_of(user.id))
    path = seed.profile_photo(child_id) if allowed else None
    if path is None:
        raise ApiError(404, "NOT_FOUND")
    name = f"mock/profiles/{child_id}{path.suffix}"
    media.write(name, path.read_bytes(), field="media.profile_photo")
    return {"path": media.path(name), "media_type": media_type(path)}


def _meals(user):
    return [m for m in seed.meal_photos() if user.org_id == seed.ORG]


def meals(user, date_from, date_to):
    check_range(date_from, date_to)
    return {"items": [meal_view(date.fromisoformat(m["date"]), m["main_dish"]) for m in _meals(user)
                      if date_from <= date.fromisoformat(m["date"]) <= date_to]}


def meal_file(user, meal_date):
    found = next((m for m in _meals(user) if m["date"] == meal_date.isoformat()), None)
    if found is None:
        raise ApiError(404, "NOT_FOUND")
    name = f"mock/meals/{user.org_id}/{meal_date}{found["path"].suffix}"
    media.write(name, found["path"].read_bytes(), field="media.meal_photo")
    return {"path": media.path(name), "media_type": media_type(found["path"])}
