"""원 개설·명단 관리에서 두 저장소가 함께 지키는 규칙이에요."""

import json
from uuid import UUID

from app.core import business_verifier
from app.core.errors import ApiError


def virtual_directory():
    rows = json.loads(business_verifier.directory_path().read_text(encoding="utf-8"))
    return [{**row, "id": UUID(row["id"]),
             "organization_id": UUID(row["organization_id"]) if row.get("organization_id") else None} for row in rows]


def unclaimed(row):
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if row["claimed"]:
        raise ApiError(409, "ORG_ALREADY_CLAIMED", "이미 열린 원이에요. 원 운영자에게 문의해 주세요.")


def verify_director(row, body):
    unclaimed(row)
    if not business_verifier.verify(name=row["name"], business_no=body.business_no,
                                    opened_on=body.opened_on, representative_name=body.representative_name):
        raise ApiError(422, "BUSINESS_NOT_VERIFIED", "사업자 정보가 맞는지 확인해 주세요.")


def classroom_conflict():
    raise ApiError(409, "CLASSROOM_EXISTS", "같은 학년도의 반 이름이 이미 있어요.")


def check_child_move(user, old_classroom, values):
    if user.role != "director" and values.get("classroom_id", old_classroom) != old_classroom:
        raise ApiError(403, "FORBIDDEN_ROLE", "반 옮기기는 원장님만 할 수 있어요.")
