"""같은 반 보호자끼리 모임을 열고 참석·확정·취소해요."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.meetups import FixIn, MeetupIn, MeetupOut, MeetupsOut, RSVPIn
from app.api.schemas.missed import MissedOut, MissedRead
from app.core.auth import CurrentUser, current_user

router = APIRouter(tags=["반 모임"], responses=errors(401, 403, 404, 409, 422))


@router.get("/classrooms/{classroom_id}/missed", response_model=MissedOut)
def missed(classroom_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.missed.listing(user, classroom_id)


@router.post("/classrooms/{classroom_id}/missed/read", response_model=MissedRead)
def read_missed(classroom_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.missed.listing(user, classroom_id, read=True)


@router.get("/classrooms/{classroom_id}/meetups", response_model=MeetupsOut)
def listing(classroom_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.meetups.listing(user, classroom_id)


@router.post("/classrooms/{classroom_id}/meetups", response_model=MeetupOut, status_code=201)
def create(classroom_id: UUID, body: MeetupIn, user: CurrentUser = Depends(current_user)):
    return backend.meetups.create(user, classroom_id, body)


@router.put("/class-meetups/{meetup_id}/rsvp", response_model=MeetupOut)
def rsvp(meetup_id: UUID, body: RSVPIn, user: CurrentUser = Depends(current_user)):
    return backend.meetups.update(user, meetup_id, "rsvp", body.attendance)


@router.post("/class-meetups/{meetup_id}/fix", response_model=MeetupOut)
def fix(meetup_id: UUID, body: FixIn, user: CurrentUser = Depends(current_user)):
    return backend.meetups.update(user, meetup_id, "fix", body.slot_id)


@router.post("/class-meetups/{meetup_id}/cancel", response_model=MeetupOut)
def cancel(meetup_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.meetups.update(user, meetup_id, "cancel")
