"""[TEST] 새 투영 칸 없이도 완전한 옛 CardList 계약을 만드는 화면 fixture."""
from uuid import uuid4

from app.api.schemas.views import CardItem
from app.mock import seed


def old_cards(items, *, counts=None, page=1, size=100, bucket=None):
    rows=[]
    for item in items:
        request_type=item.get("request_type")
        row=dict(id=str(uuid4()),kind="reply_draft",status="pending",status_label="확인 필요",version=1,
                 request_id=str(uuid4()) if request_type else None,request_type=request_type,
                 child_id=str(seed.CHILD) if item.get("child_name") else None,child_name=None,requester_name=None,
                 title="[TEST] 카드",urgency=None,risk_level="normal" if request_type else None,risk_category=None,
                 is_urgent=False,repeat_count=None,check=None,parent_choice_count=None,
                 classroom=dict(id=str(seed.CLASS_STAR),name="별빛반"),
                 assignee=dict(id=str(seed.TEACHER),display_name="별빛반 선생님",role="teacher"),
                 due_at=None,is_delayed=False,hold_until=None)
        row.update(item)
        if bucket=="uncertain" and request_type in ("inquiry","complaint","consultation"):
            row["risk_level"]="uncertain"
        CardItem.model_validate(row)  # dump하지 않아 새 metadata 기본 null을 응답에 넣지 않는다.
        assert not {"teacher_tab","home_tab","inbox_filter"}&row.keys()
        rows.append(row)
    return dict(items=rows,total=len(rows),page=page,size=size,counts=counts or {},type_counts={})
