"""[TEST] 화면 장면이 명시한 서버 metadata를 그대로 담는 CardList fixture."""
from uuid import uuid4

from app.api.schemas.views import CardItem, CardList, InboxSummary
from app.mock import seed


def card_list(items, *, summary, counts=None, page=1, size=100):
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
        assert {"teacher_tab", "home_tab", "inbox_filter", "is_closed"} <= item.keys()
        CardItem.model_validate(row)
        rows.append(row)
    response = dict(items=rows,total=len(rows),page=page,size=size,counts=counts or {},type_counts={},summary=InboxSummary.model_validate(summary).model_dump())
    CardList.model_validate(response)
    return response
