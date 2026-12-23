"""안내문 문장별 대상 확인 API (장부 Y-430). 올릴 때나 올린 뒤에 원장·담임이 AI 제안을 확인하고 고친다."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.audience import AudienceIn, AudienceResponse
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, require_roles

router = APIRouter(tags=["알림장·자료"])
ROLES = require_roles("teacher", "director")
CODES = errors(401, 403, 404, 409, 422)


@router.get("/documents/{document_id}/audience", response_model=AudienceResponse, responses=CODES,
            description="문장마다 AI 제안과 사람이 확인한 대상을 보여요. 답에는 확인된 것만 쓰여요.")
def audience_view(document_id: UUID, user: CurrentUser = Depends(ROLES)):
    return {"audience": backend.document_audience.view(user, document_id)}


@router.post("/documents/{document_id}/audience/suggestions", response_model=AudienceResponse,
             responses={**CODES, 503: CODES[404]},
             description="AI가 조각 안의 문장마다 대상을 제안해요. 확인된 값은 건드리지 않아요.")
def audience_suggest(document_id: UUID, user: CurrentUser = Depends(ROLES)):
    return {"audience": backend.document_audience.suggest(user, document_id)}


@router.put("/documents/{document_id}/audience", response_model=AudienceResponse, responses=CODES,
            description="문장별 대상을 확인하거나 고쳐요. target을 비우면 확인을 풀어요. 담임은 자기 반 자료만, 원 전체 자료는 원장만 해요.")
def audience_confirm(document_id: UUID, body: AudienceIn, user: CurrentUser = Depends(ROLES)):
    items = [{"chunk_index": line.chunk_index, "text": line.text,
              "target": line.target.model_dump(mode="json", exclude_none=True) if line.target else None}
             for line in body.lines]
    return {"audience": backend.document_audience.confirm(user, document_id, items)}
