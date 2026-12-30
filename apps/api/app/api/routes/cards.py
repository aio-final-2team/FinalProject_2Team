"""12~21번 교직원 API."""

from uuid import UUID
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response

from app.api.schemas.actions import (InboxFilter, CardKind, DecisionIn, ReclassifyIn, BookingIn,
                                    InstructionIn, ReassignIn, RuleDecisionIn)
from app.api.schemas.views import (CardList, CardDetail, DecisionResponse, ReclassifyResponse, BookingResponse,
                                  ReassignResponse, RuleResponse, Overview, InstructionResponse)
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, current_user, require_roles
from app import backend

router = APIRouter(tags=["교직원 받은함"])
staff = require_roles("teacher", "director")


@router.get("/cards", response_model=CardList, responses=errors(401, 403, 422))
def list_cards(filter: InboxFilter | None = None, request_type: Literal["complaint", "consultation", "inquiry", "all"] | None = None,
               risk_level: Literal["urgent"] | None = None, kind: CardKind | None = None,
               assignee: Literal["me"] | None = None, page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
               queue: Literal["reports", "waiting", "delayed", "done_today", "teacher_now", "teacher_waiting", "teacher_done", "teacher_ask", "teacher_send"] | None = None,
               user: CurrentUser = Depends(staff)):
    # 옛 filter 경로는 mock을 포함해 같은 시그니처로 호출한다.
    if queue is None:
        return backend.card_views.listing(user, filter, request_type, risk_level, kind, assignee, page, size)
    return backend.card_views.listing(user, filter, request_type, risk_level, kind, assignee, page, size, queue=queue)


@router.get("/cards/{card_id}", response_model=CardDetail, responses=errors(401, 403, 404, 422))
def get_card(card_id: UUID, user: CurrentUser = Depends(staff)):
    return backend.card_views.detail(user, card_id)


@router.get("/cards/{card_id}/stream", response_class=Response,
            responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}, **errors(401, 403, 404, 422)})
def card_stream(card_id: UUID, user: CurrentUser = Depends(staff)):
    return backend.cards.stream(user, card_id)


@router.post("/cards/{card_id}/decisions", response_model=DecisionResponse, responses=errors(401, 403, 404, 409, 422))
def decide(card_id: UUID, body: DecisionIn, background_tasks: BackgroundTasks, user: CurrentUser = Depends(staff)):
    return backend.cards.decide(user, card_id, body, background_tasks)


@router.post("/cards/{card_id}/reclassify", response_model=ReclassifyResponse, responses=errors(401, 403, 404, 409, 422))
def reclassify(card_id: UUID, body: ReclassifyIn, user: CurrentUser = Depends(staff)):
    return backend.cards.reclassify(user, card_id, body)


@router.post("/cards/{card_id}/bookings", response_model=BookingResponse,
             responses={**errors(401, 403, 404, 409, 422),
                        409: {**errors(409)[409], "description": "SLOT_PAST: 이미 시작한 후보; SLOT_TAKEN: 예약 충돌"}})
def book(card_id: UUID, body: BookingIn, background_tasks: BackgroundTasks, user: CurrentUser = Depends(require_roles("teacher"))):
    result = backend.cards.book(user, card_id, body, background_tasks)
    background_tasks.add_task(backend.memories.after_request, result["request"]["id"])
    return result


@router.post("/cards/{card_id}/instructions", response_model=InstructionResponse, responses=errors(401, 403, 404, 409, 422))
def instruct(card_id: UUID, body: InstructionIn, user: CurrentUser = Depends(require_roles("director"))):
    return backend.cards.instruct(user, card_id, body)


@router.post("/cards/{card_id}/reassign", response_model=ReassignResponse, responses=errors(401, 403, 404, 409, 422))
def reassign(card_id: UUID, body: ReassignIn, user: CurrentUser = Depends(require_roles("director"))):
    return backend.cards.reassign(user, card_id, body)


@router.post("/memory-rules/{rule_id}/decision", response_model=RuleResponse, responses=errors(401, 404, 409, 422))
def rule_decision(rule_id: UUID, body: RuleDecisionIn, user: CurrentUser = Depends(current_user)):
    return backend.cards.rule_decision(user, rule_id, body)


@router.get("/overview", response_model=Overview, responses=errors(401, 403))
def overview(user: CurrentUser = Depends(require_roles("director"))):
    return backend.card_views.overview(user)
