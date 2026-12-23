"""검토함의 현재 페이지에만 예약 담임이 볼 수 있는 상담 준비 자료의 유무를 붙인다."""

from uuid import UUID

from app.core import users
from app.modules.consultations import preparation


def preparation_fields(memo):
    sources = {"previous_record": memo["summaries"], "observation": memo["observations"]}
    return [code for code, rows in sources.items() if not any((value or "").strip() for value in rows)]


def with_preparation_fields(conn, user, candidates, page):
    if user.role != "teacher":
        return page
    # 권한과 예약 대상을 확인한 검토 중 실제 준비 메모만 읽는다. 인계 보고는 제외한다.
    bookings = {row["id"]: row["source_id"] for row in candidates
                if row["source_kind"] == row["work_type"] == row["purpose"] == "consult_prep" and row["child_id"]}
    for item in page["items"]:
        if item["id"] in bookings:
            memo = preparation.private_memo(conn, user.org_id, users.get_user(user.id, conn), UUID(bookings[item["id"]]))
            if fields := preparation_fields(memo):
                item["missing_fields"] = fields
            ready = {key: [row for row in memo[key] if (row or "").strip()] for key in ("summaries", "observations")}
            if any(ready.values()):
                item["preparation"] = ready
    return page
