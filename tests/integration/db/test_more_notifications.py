"""[TEST] 새 앱 안 알림: 반 사진 도착(받을 수 있는 집에만·아이마다 연달아 보낸 사진은 한 줄)과 원장이 대신 처리한 투약·귀가(담당 교사에게 바로)."""

from datetime import timedelta

import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app.core import class_photos as rules
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.notifications.delivery import deliver_pending
from tests.integration.db.test_care_requests import BASE
from tests.integration.db.test_class_photos import (  # noqa: F401  photo_env는 시험 틀이에요
    OTHER, VECTORS, assign, complete_photo_roster, created, photo_env, publish)


def notices(kind):
    with transaction() as connection:
        return [dict(n) for n in connection.execute(text("SELECT * FROM notifications WHERE kind=:kind ORDER BY id"),
                                                    {"kind": kind}).mappings()]


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
def test_photo_notice_goes_only_to_homes_that_can_receive_once_per_child_and_day(photo_env, monkeypatch):
    complete_photo_roster(photo_env)  # 같이 찍힌 다른 아이(OTHER)에게도 보호자(PARENT_OTHER)가 있어요
    boxes = [[10, 10, 100, 100], [150, 10, 260, 100]]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face(b, .99, VECTORS[i]) for i, b in enumerate(boxes)])
    first, second = created(photo_env), created(photo_env)
    assert {f["child_id"] for f in first["faces"]} == {str(seed.CHILD), str(OTHER)}
    for photo in (first, second):
        for face in photo["faces"]:
            assert assign(photo_env, {**photo, "faces": [face]}, face["child_id"]).status_code == 200
    with transaction() as connection:  # OTHER 집은 얼굴 동의를 거둬서 이 사진을 못 받아요(숨긴 아이)
        connection.execute(text("DELETE FROM user_consents WHERE user_id=:id AND item='child_face'"),
                           {"id": seed.PARENT_OTHER})
    assert publish(photo_env, [first["id"]]).status_code == 200
    assert publish(photo_env, [first["id"], second["id"]]).status_code == 200  # 같은 날 또 보내도
    assert publish(photo_env, [first["id"]]).status_code == 200  # 이미 보낸 사진만 다시 보내도
    rows = notices("class_photo_published")
    assert [(n["recipient_id"], n["subject_type"], n["subject_id"]) for n in rows] == [(seed.PARENT, "child", seed.CHILD)]
    assert rows[0]["title"] == "우리 아이 사진이 왔어요" and rows[0]["body"] is None


def decide(client, who, rid, decision="confirm"):
    login = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"}).json()
    return client.post(f"{BASE}/requests/{rid}/care-decisions", headers={"Authorization": "Bearer " + login["access_token"]},
                       json={"decision": decision, "version": 1})


def care_request(client, key):
    login = client.post(BASE + "/auth/login", json={"login_id": "parent01", "password": "demo1234"}).json()
    result = client.post(BASE + "/requests", headers={"Authorization": "Bearer " + login["access_token"]}, json={
        "client_request_id": key, "child_id": str(seed.CHILD), "type": "medication", "body": "[TEST] 해열제 부탁해요"})
    assert result.status_code == 202, result.text
    return result.json()["request"]["id"]


def test_director_handling_tells_the_teacher_right_away_but_teacher_own_decision_does_not(db_client):
    by_director, by_teacher = care_request(db_client, "[TEST] handled-1"), care_request(db_client, "[TEST] handled-2")
    assert decide(db_client, "director01", by_director).status_code == 200
    assert decide(db_client, "director01", by_director).status_code == 200  # 같은 단계를 두 번 눌러도 한 줄
    assert decide(db_client, "teacher01", by_teacher).status_code == 200
    rows = notices("care_handled")
    assert [(n["recipient_id"], str(n["request_id"])) for n in rows] == [(seed.TEACHER, by_director)]
    assert rows[0]["deliver_after"] == rows[0]["created_at"]  # 밤·방해금지여도 바로
    assert rows[0]["title"] == "원장님이 요청을 처리했어요" and rows[0]["body"] is None
    # 보낼 때 시각을 다시 재도 밤에 바로 나가요. 밤에 온 투약 요청 자체는 다음 근무일 08:30까지 기다려요.
    night = (rows[0]["created_at"].astimezone(KST) + timedelta(days=1)).replace(hour=23, minute=30)
    deliver_pending(night)
    assert notices("care_handled")[0]["status"] == "sent"
    assert {n["status"] for n in notices("care_requested")} == {"pending"}


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
def test_photo_notice_comes_again_for_a_later_batch_the_same_day(photo_env, monkeypatch):
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([10, 10, 100, 100], .99, VECTORS[0])])
    photos = [created(photo_env) for _ in range(3)]
    for photo in photos:
        assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert publish(photo_env, [photos[0]["id"]]).status_code == 200
    assert publish(photo_env, [photos[1]["id"]]).status_code == 200  # 연달아 보낸 사진은 한 줄로 묶어요
    assert len(notices("class_photo_published")) == 1
    with transaction() as connection:  # 첫 알림이 한 시간 전에 갔다고 봐요
        connection.execute(text("UPDATE notifications SET created_at=created_at-interval '1 hour' "
                                "WHERE kind='class_photo_published'"))
    assert publish(photo_env, [photos[2]["id"]]).status_code == 200
    rows = notices("class_photo_published")
    assert [(n["recipient_id"], n["subject_id"]) for n in rows] == [(seed.PARENT, seed.CHILD)] * 2
