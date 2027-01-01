#!/usr/bin/env bash
# 중앙 PG와 다른 컨테이너는 쓰지 않는다. Docker가 호스트의 빈 포트를 고른다.
set -Eeuo pipefail
exec > >(sed -u 's/^/[TEST] /') 2>&1
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH="$PWD/.venv/bin:$PATH"

container="yuchion-test-pg-$(python -c 'import secrets; print(secrets.token_hex(6))')"
created=0
cleanup() {
    local result=$?
    if (( created )); then
        # 이미지가 데이터 볼륨을 선언해서 -v가 없으면 익명 볼륨(약 100MB)이 매번 남는다.
        if ! docker rm -fv "$container"; then
            echo "시험 컨테이너 정리 실패: $container"
            result=1
        fi
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker create --name "$container" --publish 127.0.0.1::5432 \
    --env POSTGRES_USER=yuchion --env POSTGRES_PASSWORD=yuchion_test \
    --env POSTGRES_DB=yuchion_test pgvector/pgvector:pg16
created=1
docker start "$container"
port=$(docker port "$container" 5432/tcp)
port=${port##*:}
export TEST_DATABASE_URL="postgresql+psycopg://yuchion:yuchion_test@127.0.0.1:$port/yuchion_test"
export DATABASE_URL="$TEST_DATABASE_URL"
export TEST_DB_CONTAINER="$container"
export DATA_BACKEND=db
# 임시 DB 시험용 키만 만든다. 실제 환경의 키나 mock 기본값을 쓰지 않는다.
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"

ready=0
for (( attempt=0; attempt<60; attempt++ )); do
    if docker exec "$container" pg_isready -U yuchion -d yuchion_test >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
if (( ! ready )); then
    docker logs "$container"
    echo "시험 DB 준비 시간 초과"
    exit 1
fi
echo "임시 DB: $container, 포트 $port"
python -m pytest -q -rs tests/integration/db "$@"
# 공유 HTTP 시험은 fixture로 mock·DB를 고른다. 별도 프로세스로 설정을 분리한다.
DATA_BACKEND=mock python -m pytest -q -rs tests/integration/api/test_auth.py tests/integration/api/test_signup_accounts.py tests/integration/api/test_refresh_rotation.py \
    tests/integration/api/test_signup_onboarding.py \
    tests/integration/api/test_signup_invites.py \
    tests/integration/api/test_signup_lifecycle.py \
    tests/integration/api/test_daily_notes.py \
    tests/integration/api/test_note_activities.py \
    tests/integration/api/test_read_resources.py tests/integration/api/test_note_v05.py tests/integration/api/test_requests.py \
    tests/integration/api/test_cards.py tests/integration/api/test_complaints.py \
    tests/integration/api/test_consultations.py tests/integration/api/test_consultation_video.py \
    tests/integration/api/test_consultation_screen.py tests/integration/api/test_consultation_cancel.py tests/integration/api/test_consult_again.py \
    tests/integration/api/test_memories.py \
    tests/integration/api/test_memory_learning.py tests/integration/api/test_memory_parent.py tests/integration/api/test_allergy_memory_api.py tests/integration/api/test_memory_note_evidence.py \
    tests/integration/api/test_consultation_reminders.py tests/integration/api/test_care_requests.py tests/integration/api/test_note_care_line_sync.py \
    tests/integration/api/test_feed.py tests/integration/api/test_consents.py \
    tests/integration/api/test_busy_blocks.py tests/integration/api/test_daily_records.py \
    tests/integration/api/test_note_replies.py \
    tests/integration/api/test_calendar.py tests/integration/api/test_action_steps.py tests/integration/api/test_notification_settings.py \
    tests/integration/api/test_document_upload_formats.py tests/integration/api/test_staff_ask.py \
    tests/integration/api/test_staff_teachers.py tests/integration/api/test_staff_handover.py tests/integration/api/test_qa_reset.py \
    tests/integration/api/test_qa_sandbox.py tests/integration/api/test_optional_features.py \
    tests/integration/api/test_a_review_api.py tests/integration/api/test_document_upload_cleanup.py tests/integration/api/test_document_titles.py \
    tests/integration/api/test_fx_cns_correction.py tests/integration/api/test_fx_consent_photos.py \
    tests/integration/api/test_photo_answers.py tests/integration/api/test_director_note.py tests/integration/api/test_org_phone.py tests/integration/api/test_stale_marks.py tests/integration/api/test_supplies_edit_confirm.py \
    tests/integration/api/test_fx_consent_roster.py tests/integration/api/test_fx_int_correction.py \
    tests/integration/api/test_fx_qa24_correction.py tests/integration/api/test_fx_qa24_resolve.py \
    tests/integration/api/test_fx_qa24_teacher.py tests/integration/api/test_mt_base_reset.py \
    tests/integration/api/test_mt_note_uploads.py tests/integration/api/test_mt_rvw_consult.py \
    tests/integration/api/test_qa24_talk_consult.py tests/integration/api/test_qa24_talk_reasons.py \
    tests/integration/api/test_mt_web_reviews.py tests/integration/api/test_parent_tour.py tests/integration/api/test_parent_flows.py \
    tests/integration/api/test_fx_qa24_inbox.py tests/integration/api/test_mt_web_note_checks.py \
    tests/integration/api/test_consult_outside_screens.py tests/integration/api/test_consultation_note_screen.py tests/integration/api/test_rvw_teacher_h6.py \
    tests/integration/api/test_film_seen_chosen_slots.py \
    tests/integration/api/test_staff_ask_waiting_consult.py \
    tests/integration/api/test_staff_ask_child_recent.py \
    tests/integration/api/test_staff_ask_consult_merge.py \
    tests/integration/api/test_staff_ask_review_fixes.py \
    tests/integration/api/test_daily_records_history.py \
    tests/integration/api/test_photo_face_retag.py tests/integration/api/test_growth_video_sources.py \
    tests/integration/api/test_photo_review_fixes.py tests/integration/api/test_photo_review2_fixes.py \
    tests/integration/api/test_pickup_who_check.py tests/integration/api/test_bus_pickup.py \
    tests/integration/api/test_medication_actual_time.py tests/integration/api/test_pickup_notice.py \
    tests/integration/api/test_pickup_notice_policy.py tests/integration/api/test_pickup_context.py \
    tests/integration/api/test_pickup_method_notice.py tests/integration/api/test_pickup_review.py \
    tests/integration/api/test_care_safety_review.py "$@"
