"""[TEST] 재예약은 취소와 다른 제목으로 알려요."""
from types import SimpleNamespace
from app.core.constants import notification_title
from app.modules.notifications.push import _bundle


def test_rescheduled_title_reaches_app_and_push():
    title = notification_title("consultation_cancelled", rescheduled=True)
    assert title == "상담 시간을 다시 정해요"
    assert notification_title("consultation_cancelled") == "상담이 취소됐어요"
    row = SimpleNamespace(id=1, kind="consultation_cancelled", request_type="consultation", token="[TEST]", title=title)
    assert _bundle([row])[0][1]["message"]["notification"]["title"] == title


def test_free_text_titles_never_reach_push():
    from app.modules.notifications.push import message

    for kind in ("note_sent", "note_corrected", "consultation_cancelled"):
        sent = message(1, kind, "consultation", "[TEST]", title="[TEST] 하늘이 알림장")
        assert sent["message"]["notification"]["title"] == notification_title(kind, "consultation")
