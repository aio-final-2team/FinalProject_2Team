"""서버가 조회한 현재 사용자와 사건 대상 한 반으로 범위를 만든다."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.engine import Connection

from app.core import scope
from app.core.schedule import KST
from app.core.users import User
from app.modules.orchestration.interfaces import Scope


def build_scope(conn: Connection, org_id: UUID, user: User, *, classroom_id: UUID, child_id: UUID | None = None,
                teacher: User | None = None, request_id: UUID | None = None) -> Scope:
    """user와 teacher는 서버가 users.get_member로 읽은 행이다. 모델 입력을 받지 않는다."""
    if not user.is_active or user.org_id != org_id:
        raise PermissionError("사용자의 원 또는 활성 상태를 확인할 수 없어요")
    parent = user.role == "parent"
    if parent and child_id is None:
        raise PermissionError("보호자 요청은 아이가 필요해요")
    if not parent:
        scope.classroom_in_scope(user, classroom_id, connection=conn)
    if child_id is not None:
        child = scope.child_in_scope(user, child_id, connection=conn)
        if (child["org_id"], child["classroom_id"]) != (org_id, classroom_id):
            raise PermissionError("아이의 원 또는 반이 달라요")
    if request_id is not None:
        req = scope.request_in_scope(user, request_id, connection=conn)
        if (req["org_id"], req["classroom_id"], req["child_id"]) != (org_id, classroom_id, child_id):
            raise PermissionError("접수 대상이 달라요")
    if teacher is not None:
        if teacher.org_id != org_id or not teacher.is_active or teacher.role != "teacher":
            raise PermissionError("담당 교사를 확인할 수 없어요")
        if request_id is not None and req.get("assignee_id") == teacher.id:
            # 원장이 다른 반 교사에게 넘긴 접수도 기존 카드 재배정 권한으로 확인한다.
            scope.request_in_scope(teacher, request_id, connection=conn)
        else:
            scope.classroom_in_scope(teacher, classroom_id, connection=conn)
    elif user.role == "teacher":
        teacher = user
    return Scope(org_id, classroom_id, user.id, datetime.now(KST).date(),
                 teacher_id=teacher.id if teacher else None, child_id=child_id, guardian_id=user.id if parent else None)
