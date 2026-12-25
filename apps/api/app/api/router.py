"""/api/v1 아래 라우터를 모은다. 목록은 API 설계 문서 2장 번호 순서."""

from fastapi import APIRouter, Depends

from app.core.features import optional_feature
from app.api.schemas.common import errors

from app.api.routes import auth, telemetry, requests, cards, resources, feed, consents, busy_blocks
from app.api.routes import agent_reviews, daily_records, insights, staff_instructions
from app.api.routes import note_delivery, note_replies
from app.api.routes import calendar, notification_settings, staff_ask
from app.api.routes import meetups, bus
from app.api.routes import teachers, qa_reset, qa_sandbox, photos, class_photos
from app.api.routes import consultation_notes
from app.api.routes import growth_videos
from app.api.routes import onboarding, invites
from app.api.routes import face_enrollment, document_audience
from app.api.routes import push_devices
from app.api.routes import parent_ask

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(telemetry.router)
api_router.include_router(onboarding.router)
api_router.include_router(invites.router)
api_router.include_router(requests.router)

api_router.include_router(cards.router)
api_router.include_router(agent_reviews.router)
api_router.include_router(insights.router)
api_router.include_router(resources.router)
api_router.include_router(document_audience.router)
api_router.include_router(note_delivery.router)
api_router.include_router(feed.router)
api_router.include_router(consents.router)
api_router.include_router(busy_blocks.router)
api_router.include_router(daily_records.router)
api_router.include_router(note_replies.router)
api_router.include_router(calendar.router)
api_router.include_router(notification_settings.router)
api_router.include_router(push_devices.router)
api_router.include_router(staff_ask.router)
api_router.include_router(parent_ask.router)
api_router.include_router(staff_instructions.router)
api_router.include_router(teachers.router)
api_router.include_router(qa_reset.router)
api_router.include_router(qa_sandbox.router)
api_router.include_router(photos.router)
api_router.include_router(face_enrollment.router)
api_router.include_router(class_photos.file_router)
api_router.include_router(meetups.router, dependencies=[Depends(optional_feature)])
api_router.include_router(bus.router, dependencies=[Depends(optional_feature)])
api_router.include_router(class_photos.router, dependencies=[Depends(optional_feature)], responses=errors(404))
api_router.include_router(consultation_notes.router, dependencies=[Depends(optional_feature)])
api_router.include_router(growth_videos.router, dependencies=[Depends(optional_feature)])
