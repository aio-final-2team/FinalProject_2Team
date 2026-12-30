"""백엔드 선택은 여기서만 한다. 기본 mock은 기존 구현을 그대로 쓴다.

DB 업무는 영역별로 연결한다. 아직 연결하지 않은 API는 workflows에서 막는다.
"""

from app.core.config import settings

if settings.data_backend == "mock":
    from app.mock import note_delivery
    from app.mock import accounts, onboarding, invites, refresh_tokens
    from app.mock import qa_reset
    from app.mock import cards, card_views, documents, memories, notes, notifications, request_actions, store
    from app.mock import consultation_reminders, consultation_cancellation
    from app.mock import consultation_video
    from app.mock import consultation_notes
    from app.mock import feed, consents, busy_blocks, daily_records, calendar, notification_settings, staff_ask
    from app.mock import meetups, missed, bus
    from app.mock import photos, class_photos, face_enrollment
    from app.mock import growth_videos, document_audience
    from app.mock import push_devices
    users = store
    document_search = documents
else:
    from app.modules.daily_notes import delivery as note_delivery
    from app.modules.accounts import accounts, onboarding, invites, refresh_tokens
    from app.modules.daily_notes import reset as qa_reset
    from app.modules.daily_records import records as daily_records
    from app.modules.consultations import busy_blocks
    from app.modules.consents import consents
    from app.modules.feed import feed
    from app.modules.feed import missed
    from app.modules.meetups import meetups
    from app.modules.bus import bus
    from app.modules.feed import growth_videos
    from app.modules.photos import photos
    from app.modules.photos import class_photos
    from app.modules.photos import face_enrollment
    from app.modules.consultations import reminders as consultation_reminders
    from app.modules.consultations import cancellation as consultation_cancellation
    from app.modules.consultations import video as consultation_video
    from app.modules.consultations import notes as consultation_notes
    from app.core import users
    from app.modules.daily_notes import notes as daily_notes
    from app.modules.documents import documents, search as document_search
    from app.modules.documents import calendar, audience as document_audience
    from app.modules.documents import staff_ask
    from app.modules.memories import memories
    from app.modules.requests import requests
    from app.core import jobs

    class RequestActions:
        def __getattr__(self, name):
            return getattr(requests, name)

        def create(self, user, *, background_tasks, **data):
            req, created = requests.create(user, background_tasks=background_tasks, enqueue_pickup=False, **data)
            if created:
                days = requests.open_days(user, req["id"]) if data.get("care_dates") or data.get("medications") else [req["id"]]
                for day in days:
                    jobs.dispatch_if_a(day, background_tasks)
                if req["type"] == "pickup":
                    from app.modules.requests import pickup_notice
                    pickup_notice.enqueue(background_tasks, days, mode="db")
            return req, created

        def message(self, user, request_id, body, *, background_tasks, all_days=False):
            days = requests.open_days(user, request_id) if all_days else [request_id]  # 글을 붙인 날을 모두 바로 읽어요
            response = requests.message(user, request_id, body, background_tasks=background_tasks, all_days=all_days, enqueue_pickup=False)
            for day in days:
                jobs.dispatch_if_a(day, background_tasks)
            from app.modules.requests import pickup_notice
            pickup_notice.enqueue(background_tasks, days, mode="db")
            return response

        def update_care(self, user, request_id, body, *, background_tasks):
            response = requests.update_care(user, request_id, body, background_tasks=background_tasks, enqueue_pickup=False)
            jobs.dispatch_if_a(request_id, background_tasks)  # 앞서 이어 쓴 글이 고친 칸과 어긋나는지 다시 읽어요
            from app.modules.requests import pickup_notice
            pickup_notice.enqueue(background_tasks, [request_id], mode="db")
            return response

    class NoteActions:
        def __getattr__(self, name):
            return getattr(daily_notes, name)

        def reply(self, user, note_id, body, background_tasks, trace_id, client_request_id=None):
            response = daily_notes.reply(user, note_id, body, background_tasks, trace_id, client_request_id)
            jobs.dispatch_if_a(response["request_id"], background_tasks)
            return response

    notes = NoteActions()
    request_actions = RequestActions()
    # T27에서 걷을 목록: 미구현 라우트 호환용 store=users 별칭(core/workflows.py 참고).
    store = users
    from app.modules.cards import cards, card_views
    from app.modules.notifications import notifications
    from app.modules.notifications import settings as notification_settings
    from app.modules.notifications import push as push_devices
