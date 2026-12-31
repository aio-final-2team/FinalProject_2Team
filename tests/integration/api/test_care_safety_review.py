"""[TEST] 최종 안전 검토: 서버 확인 누락, AI 버스 오판, 실제 투약 시각의 날짜·미래·되돌리기."""

from datetime import datetime, timedelta
from uuid import UUID
import pytest
from sqlalchemy import text
from app.core import care as core_care
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import store
from app.modules.requests import care_read
from tests.integration.api import test_bus_pickup as bus
from tests.integration.api import test_pickup_who_check as who
from tests.integration.api import test_medication_actual_time as med
from tests.integration.api.helpers import BASE

care_backend = bus.care_backend


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    at = datetime.now(KST).replace(hour=18, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(core_care, "care_now", lambda: at, raising=False)
    return at


def call(client, actor, rid, decision, **extra):
    care = client.get(f"{BASE}/requests/{rid}", headers=actor).json()["care"]
    if extra.get("actual_time"):
        extra.setdefault("actual_date", care["care_date"])
    return client.post(
        f"{BASE}/requests/{rid}/care-decisions",
        headers=actor,
        json={"version": care["version"], "decision": decision, **extra},
    )


def test_unregistered_handoff_requires_a_real_check_at_each_step_even_from_old_clients(
    client, parent, teacher, care_backend
):
    rid = who.create_pickup(client, parent)
    assert call(client, teacher, rid, "confirm").status_code == 422
    assert call(client, teacher, rid, "confirm", pickup_check="guardian_call").status_code == 200
    assert call(client, teacher, rid, "complete").status_code == 422
    assert call(client, teacher, rid, "complete", pickup_check="guardian_direct").status_code == 422
    assert call(client, teacher, rid, "complete", pickup_check="id_checked").status_code == 200


def test_unassigned_bus_check_is_enforced_and_saved_on_the_server(client, parent, teacher, care_backend):
    bus.drop_outbound_bus(care_backend)
    rid = bus.create_pickup(client, parent)
    assert call(client, teacher, rid, "confirm").status_code == 422
    assert call(client, teacher, rid, "confirm", bus_check=True).status_code == 200
    assert call(client, teacher, rid, "complete").status_code == 422
    assert call(client, teacher, rid, "complete", bus_check=True).status_code == 200
    rows = med.events(care_backend, rid)
    assert all(
        e["detail"]["bus_check"] is True for e in rows if e["detail"].get("care_decision") in ("confirm", "complete")
    )


def test_future_actual_time_and_future_care_day_cannot_be_reported_as_already_given(
    client, parent, teacher, care_backend, clock
):
    rid = med.create_med(client, parent)
    assert call(client, teacher, rid, "confirm").status_code == 200
    assert call(client, teacher, rid, "complete", actual_time="23:59").status_code == 422
    tomorrow = clock.date() + timedelta(days=1)
    rid2 = med.create_med(client, parent, care_date=str(tomorrow))
    assert call(client, teacher, rid2, "confirm").status_code == 200
    assert call(client, teacher, rid2, "complete", actual_time="12:40").status_code == 422


def test_yesterdays_actual_time_keeps_its_date_through_undo_and_new_completion(
    client, parent, teacher, care_backend, clock
):
    rid = med.create_med(client, parent)
    yesterday = clock.date() - timedelta(days=1)
    if care_backend == "mock":
        store.state().requests[UUID(rid)].care_date = yesterday
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET care_date=:day WHERE id=:id"), {"day": yesterday, "id": rid})
    assert call(client, teacher, rid, "confirm").status_code == 200
    done = call(client, teacher, rid, "complete", actual_time="12:40")
    assert done.status_code == 200, done.text
    care = done.json()["care"]
    assert care["actual_at"].startswith(str(yesterday) + "T12:40")
    undone = call(client, teacher, rid, "undo", reason_text="[TEST] 다시 확인")
    assert undone.status_code == 200
    assert undone.json()["care"]["actual_time"] is None and undone.json()["care"]["actual_at"] is None
    assert undone.json()["care"]["undone"]["actual_at"] == care["actual_at"]
    again = call(client, teacher, rid, "complete", actual_time="13:10")
    assert again.status_code == 200
    assert again.json()["care"]["actual_at"].startswith(str(yesterday) + "T13:10")
    assert again.json()["care"]["undone"] is None
    parent_view = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
    assert parent_view["actual_at"] == again.json()["care"]["actual_at"]
    notices = [n["body"] for n in med.notices(care_backend, rid) if n["kind"] == "completed"]
    assert any(f"{yesterday.month}월 {yesterday.day}일" in n and "13:10" in n for n in notices)


def test_ai_cannot_replace_a_partly_filled_person_with_bus_silently():
    class Wrong:
        def json(self, *args):
            return {"pickup_method": "bus"}

    result = care_read.propose(
        "pickup", "[TEST] 김이모가 데리러 가요", ["pickup_relation"], Wrong(), filled={"pickup_name": "김이모"}
    )
    assert result.get("pickup_method") != "bus"


def test_ai_inferred_bus_still_requires_human_check_when_a_route_is_assigned(client, parent, teacher, care_backend):
    if care_backend == "db":
        rid = bus.create_pickup(client, parent, pickup_method=None, body="[TEST] 오늘 버스로 하원해요")

        class Reader:
            def json(self, *args):
                return {"pickup_method": "bus", "care_date": "none", "child_info": None}

        care_read.read_care(UUID(rid), Reader())
    else:
        rid = bus.create_pickup(client, parent)
        store.state().requests[UUID(rid)].care_detail["ai_read_fields"] = ["pickup_method"]
    current = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert current["pickup_method"] == "bus" and current["bus_assigned"] is True
    assert current["bus_unconfirmed"] is True
    assert call(client, teacher, rid, "confirm").status_code == 422
    assert call(client, teacher, rid, "confirm", bus_check=True).status_code == 200


def test_unknown_day_never_becomes_today_only_in_mock(client, parent, teacher, care_backend):
    rid = med.create_med(client, parent)
    assert call(client, teacher, rid, "confirm").status_code == 200
    if care_backend == "mock":
        req = store.state().requests[UUID(rid)]
        req.care_date = None
        req.care_detail.update(split_date_unclear=True, care_checks=["date"])
    else:
        with transaction() as conn:
            conn.execute(
                text(
                    "UPDATE requests SET care_date=NULL,care_detail=care_detail || CAST(:patch AS jsonb) WHERE id=:id"
                ),
                {"id": rid, "patch": '{"split_date_unclear":true,"care_checks":["date"]}'},
            )
    current = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert current["care_date"] is None and current["date_unclear"] is True
    blocked = call(client, teacher, rid, "complete")
    assert blocked.status_code == 422
    assert blocked.json()["error"]["details"]["field"] == "care_date"
    assert call(client, teacher, rid, "complete", actual_time="12:40").status_code == 422


def test_last_word_reader_sees_the_bus_method_and_the_method_before_a_parent_edit():
    from app.modules.requests.last_word import _shown
    from app.core.care import with_said_over

    previous = {"pickup_method": "bus", "pickup_name": None, "pickup_relation": None}
    detail = with_said_over("pickup", {"pickup_method": "person"}, previous, {"message_id": 1})
    assert _shown("pickup", previous)["하원 방법"] == "통학버스"
    assert detail["said_over"]["fields"]["pickup_method"] == "bus"


@pytest.mark.parametrize("changed", ["inactive", "unlinked"])
def test_revoked_registration_needs_a_new_check_but_keeps_the_confirmed_person(
    client, parent, teacher, care_backend, changed
):
    from app.mock import seed

    rid = who.create_pickup(client, parent, pickup_guardian_id=str(seed.PARENT), pickup_name=None, pickup_relation=None)
    checked = call(client, teacher, rid, "confirm", pickup_guardian_id=str(seed.PARENT))
    assert checked.status_code == 200, checked.text
    if care_backend == "mock":
        if changed == "inactive":
            store.state().users[seed.PARENT].is_active = False
        else:
            store.state().children[seed.CHILD].guardian_ids = []
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE users SET is_active=false WHERE id=:user")
                if changed == "inactive"
                else text("DELETE FROM child_guardians WHERE user_id=:user AND child_id=:child"),
                {"user": seed.PARENT, "child": seed.CHILD},
            )
    care = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert care["pickup_recheck"] is True
    assert call(client, teacher, rid, "complete", pickup_guardian_id=str(seed.PARENT)).status_code == 422
    done = call(client, teacher, rid, "complete", pickup_guardian_id=str(seed.PARENT), pickup_check="id_checked")
    assert done.status_code == 200, done.text
    assert done.json()["care"]["pickup_name"] == checked.json()["care"]["pickup_name"]
    assert done.json()["care"]["pickup_checks"][-1]["method"] == "id_checked"


def test_actual_time_must_match_the_date_the_staff_saw_even_if_ai_moved_it_without_a_version_change(
    client, parent, teacher, care_backend, clock
):
    rid = med.create_med(client, parent)
    assert call(client, teacher, rid, "confirm").status_code == 200
    viewed = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    yesterday = clock.date() - timedelta(days=1)
    if care_backend == "mock":
        store.state().requests[UUID(rid)].care_date = yesterday
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET care_date=:day WHERE id=:id"), {"day": yesterday, "id": rid})
    wrong = client.post(
        f"{BASE}/requests/{rid}/care-decisions",
        headers=teacher,
        json={
            "version": viewed["version"],
            "decision": "complete",
            "actual_time": "12:40",
            "actual_date": viewed["care_date"],
        },
    )
    assert wrong.status_code == 422
    done = call(client, teacher, rid, "complete", actual_time="12:40")
    assert done.status_code == 200, done.text
    assert done.json()["care"]["actual_at"].startswith(str(yesterday) + "T12:40")


def test_midnight_does_not_treat_yesterdays_late_time_as_todays_future(
    client, parent, care_backend, clock, monkeypatch
):
    from app.core.errors import ApiError

    at = clock.replace(hour=0, minute=10)
    monkeypatch.setattr(core_care, "care_now", lambda: at)
    yesterday = at.date() - timedelta(days=1)
    assert core_care.medication_actual_at({"care_date": yesterday}, "23:50", yesterday).startswith(
        str(yesterday) + "T23:50"
    )
    with pytest.raises(ApiError):
        core_care.medication_actual_at({"care_date": at.date()}, "23:50", at.date())


def test_old_app_without_new_fields_still_completes_normal_care_and_blocks_unsafe_cases(
    client, parent, teacher, care_backend, clock
):
    """[TEST] 새 칸이 없는 예전 앱에서 보통 하원·투약은 그대로 통과하고, 확인 필수 건만 한국어 안내와 함께 막혀요."""
    from app.mock import seed

    # 1. 등록된 분 하원: 새 칸 없이 확인·완료 200
    reg_id = who.create_pickup(client, parent, pickup_guardian_id=str(seed.PARENT), pickup_name=None, pickup_relation=None)
    assert client.post(
        f"{BASE}/requests/{reg_id}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1, "pickup_guardian_id": str(seed.PARENT)},
    ).status_code == 200
    assert client.post(
        f"{BASE}/requests/{reg_id}/care-decisions",
        headers=teacher,
        json={"decision": "complete", "version": 1, "pickup_guardian_id": str(seed.PARENT)},
    ).status_code == 200

    # 2. 일반 투약: 새 칸 없이 확인·완료 200
    med_id = med.create_med(client, parent)
    assert client.post(
        f"{BASE}/requests/{med_id}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1},
    ).status_code == 200
    assert client.post(
        f"{BASE}/requests/{med_id}/care-decisions",
        headers=teacher,
        json={"decision": "complete", "version": 1},
    ).status_code == 200

    # 3. 미등록 분 하원: 422 + 읽을 수 있는 한국어 안내
    unreg_id = who.create_pickup(client, parent, pickup_name="[TEST] 이웃", pickup_relation="이웃")
    blocked_unreg = client.post(
        f"{BASE}/requests/{unreg_id}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1},
    )
    assert blocked_unreg.status_code == 422
    assert "직접 확인" in blocked_unreg.json()["error"]["message"]

    # 4. 미배정 통학버스 하원: 422 + 한국어 안내 (등록 해제 전 확인)
    bus.drop_outbound_bus(care_backend)
    bus_id = bus.create_pickup(client, parent)
    blocked_bus = client.post(
        f"{BASE}/requests/{bus_id}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1},
    )
    assert blocked_bus.status_code == 422
    assert "확인" in blocked_bus.json()["error"]["message"]

    # 5. 확인 뒤 등록 해제된 분: 완료 시 422 + 한국어 안내
    revoke_id = who.create_pickup(client, parent, pickup_guardian_id=str(seed.PARENT), pickup_name=None, pickup_relation=None)
    assert client.post(
        f"{BASE}/requests/{revoke_id}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1, "pickup_guardian_id": str(seed.PARENT)},
    ).status_code == 200
    if care_backend == "mock":
        store.state().children[seed.CHILD].guardian_ids = []
    else:
        with transaction() as conn:
            conn.execute(text("DELETE FROM child_guardians WHERE user_id=:user AND child_id=:child"),
                         {"user": seed.PARENT, "child": seed.CHILD})
    blocked_revoke = client.post(
        f"{BASE}/requests/{revoke_id}/care-decisions",
        headers=teacher,
        json={"decision": "complete", "version": 1, "pickup_guardian_id": str(seed.PARENT)},
    )
    assert blocked_revoke.status_code == 422
    assert "직접 확인" in blocked_revoke.json()["error"]["message"]
