"""A 감독이 배정할 수 있는 업무와 담당."""

from types import MappingProxyType
from typing import Literal, Mapping

Role = Literal["photo", "note", "schedule", "reply"]
WorkType = Literal["photo", "daily_note", "medication", "pickup", "consultation", "consult_prep",
                   "consult_summary", "event_check", "menu_read", "event_read", "doc_compare",
                   "inquiry", "complaint", "correction"]

ROUTES: Mapping[WorkType, Role] = MappingProxyType({
    work: role for role, jobs in (
        ("photo", ("photo",)),
        ("note", ("daily_note", "medication", "pickup")),
        ("schedule", ("consultation", "consult_prep", "consult_summary", "event_check", "menu_read",
                      "event_read", "doc_compare")),
        ("reply", ("inquiry", "complaint", "correction")),
    ) for work in jobs
})
