"""[TEST] 사람 확인·버스 하원과 원문 대조를 실제로 합쳤을 때의 계약."""

from importlib.util import find_spec
import json
from uuid import UUID, uuid4
import pytest
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api import test_bus_pickup as bus

if find_spec("app.modules.requests.pickup_notice") is None:
    pytest.skip("원문 대조 가지와 합친 판에서 실행하는 결합 시험이에요", allow_module_level=True)
from app.modules.requests import pickup_notice

care_backend = bus.care_backend


class Reader:
    def __init__(self, answer, during=None):
        self.answer, self.during, self.seen = answer, during, None

    def json(self, system, user):
        self.seen = json.loads(user)
        if self.during:
            self.during()
        return self.answer


def detail(client, teacher, rid):
    return client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]


def test_bus_with_a_person_in_the_text_is_compared_in_both_staff_queues(
    client, parent, teacher, director, care_backend
):
    rid = bus.create_pickup(client, parent, body="[TEST] 엄마가 데리러 가요")
    reader = Reader({"differs": True, "person": "엄마"})
    assert pickup_notice.read(UUID(rid), model=reader, mode=care_backend)
    assert reader.seen["selected_method"] == "bus" and reader.seen["selected_person"]["name"] is None
    care = detail(client, teacher, rid)
    assert care["pickup_notice"]["state"] == "different"
    assert care["pickup_notice"]["person"] == "엄마" and "pickup_person" in care["care_checks"]
    assert care["unregistered_pickup"] is False
    for user in (teacher, director):
        row = next(
            c for c in client.get(BASE + "/care-requests?size=100", headers=user).json()["items"] if c["id"] == rid
        )
        assert row["pickup_notice"] == care["pickup_notice"]


def test_parent_switch_from_bus_to_person_discards_the_old_mode_answer(client, parent, teacher, care_backend):
    rid = bus.create_pickup(client, parent)

    def change():
        response = client.patch(
            f"{BASE}/requests/{rid}/care",
            headers=parent,
            json={"version": 1, "pickup_method": "person", "pickup_guardian_id": str(seed.PARENT)},
        )
        assert response.status_code == 200, response.text

    assert (
        pickup_notice.read(UUID(rid), model=Reader({"differs": True, "person": "엄마"}, change), mode=care_backend)
        is False
    )
    reader = Reader({"differs": False, "person": None})
    assert pickup_notice.read(UUID(rid), model=reader, mode=care_backend)
    assert reader.seen["selected_method"] == "person"
    assert detail(client, teacher, rid)["pickup_notice"] is None


def test_explicit_bus_choice_does_not_keep_an_old_normalized_person_warning(client, parent, teacher, care_backend):
    guardians = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()["items"]
    relation = next(g["relation"] for g in guardians if g["id"] == str(seed.PARENT))
    other = "father" if relation != "father" else "mother"
    response = client.post(
        BASE + "/requests",
        headers=parent,
        json={
            "client_request_id": str(uuid4()),
            "child_id": str(seed.CHILD),
            "type": "pickup",
            "body": "[TEST] 하원 방법을 바꿔요",
            "pickup_guardian_id": str(seed.PARENT),
            "pickup_relation": other,
        },
    )
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    assert detail(client, teacher, rid)["pickup_notice"]["submitted_relation"] == other
    assert (
        client.patch(
            f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "pickup_method": "bus"}
        ).status_code
        == 200
    )
    assert pickup_notice.read(UUID(rid), model=Reader({"differs": False, "person": None}), mode=care_backend)
    assert detail(client, teacher, rid)["pickup_notice"] is None
