"""[TEST] 모의 서버도 휴대폰 기기 토큰 주소를 같은 규칙으로 받아요(옮기기·내 것만 지우기·탈퇴 때 지우기)."""

from app import backend
from app.mock import push_devices, seed, store

BASE = "/api/v1"


def login(client, who):
    result = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"})
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def owners():
    return {token: row["user_id"] for token, row in store.state().push_devices.items()}


def test_mock_push_devices_follow_the_contract(client, monkeypatch):
    monkeypatch.setattr(backend, "push_devices", push_devices)  # DB 모드로 도는 시험 묶음에서도 모의 판을 봐요
    parent, director = login(client, "parent01"), login(client, "director01")
    assert client.put(BASE + "/push/devices", headers=parent, json={"token": "[TEST] phone"}).status_code == 204
    assert client.put(BASE + "/push/devices", headers=director,
                      json={"token": "[TEST] phone", "platform": "android"}).status_code == 204
    assert owners() == {"[TEST] phone": seed.DIRECTOR}
    assert client.post(BASE + "/push/devices/remove", headers=parent, json={"token": "[TEST] phone"}).status_code == 204
    assert owners() == {"[TEST] phone": seed.DIRECTOR}
    assert client.post(BASE + "/push/devices/remove", headers=director, json={"token": "[TEST] phone"}).status_code == 204
    assert owners() == {} and client.put(BASE + "/push/devices", headers=parent, json={"token": ""}).status_code == 422
