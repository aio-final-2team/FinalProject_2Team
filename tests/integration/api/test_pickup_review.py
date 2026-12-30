"""[TEST] 하원 안내 검토(2·3·4·5·6·7·8·9·10번)를 mock·DB 공유 API 경로에서 검증해요."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from agents.llm import ModelError
from app.core import config, pickup_notice as policy
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed, store
from tests.integration.api import test_care_requests as shared, test_pickup_notice as old
from tests.integration.api.helpers import BASE

care_backend = old.care_backend
registered_father = old.registered_father
Reader, read, shown = old.Reader, old.read, old.shown


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    value = [datetime.now(KST)]
    monkeypatch.setattr(policy, "now", lambda: value[0])
    monkeypatch.setattr(store, "now", lambda: value[0])

    def advance(seconds=120):
        value[0] += timedelta(seconds=seconds)

    return value, advance


def pickup(client, parent, **extra):
    return old.pickup(
        client,
        parent,
        **{"care_date": str(policy.now().date() + timedelta(days=1)), "body": "[TEST] 엄마가 데리러 가요", **extra},
    )


def test_parent_can_submit_ranges_and_bad_stored_dose_must_be_corrected_before_completion(
    client, parent, teacher, care_backend
):
    """[TEST] 2번: 범위 표기는 유지하고, 실제 음수로 저장된 양은 부모가 고친 뒤 확인·완료해요."""
    for dose in ("1포 - 2포", "5 ml - 10 ml", "1−2ml"):
        res = shared.create(client, parent, "medication", medication_dose=dose)
        assert res.status_code == 202, (dose, res.text)

    bad = shared.create(client, parent, "medication", medication_dose="약 -5ml")
    assert bad.status_code == 422

    # 저장된 실제 음수는 확인부터 막고, 부모가 바로잡으면 정상적으로 기록해요.
    rid = shared.create(client, parent, "medication", medication_dose="5ml").json()["request"]["id"]
    if care_backend == "mock":
        store.state().requests[UUID(rid)].care_detail["medication_dose"] = "-5ml"
    else:
        with transaction() as conn:
            conn.execute(
                text(
                    "UPDATE requests SET care_detail=jsonb_set(care_detail,'{medication_dose}','\"-5ml\"') WHERE id=:id"
                ),
                {"id": rid},
            )
    confirm = client.post(
        f"{BASE}/requests/{rid}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1},
    )
    assert confirm.status_code == 422, confirm.text
    corrected = client.patch(
        f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_dose": "5ml"}
    )
    assert corrected.status_code == 200, corrected.text
    version = corrected.json()["care"]["version"]
    confirm = client.post(
        f"{BASE}/requests/{rid}/care-decisions", headers=teacher, json={"decision": "confirm", "version": version}
    )
    assert confirm.status_code == 200, confirm.text
    complete = client.post(
        f"{BASE}/requests/{rid}/care-decisions", headers=teacher, json={"decision": "complete", "version": version}
    )
    assert complete.status_code == 200, complete.text


def test_ai_disabled_environment_shows_nothing_even_hours_later(
    client, parent, teacher, care_backend, monkeypatch, _clock
):
    """[TEST] 4번: LLM_MODEL_SUPERVISOR가 꺼져 있으면 몇 시간이 지나도 아무 안내도 뜨지 않아요."""
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    rid = pickup(client, parent)
    _clock[1](7200)
    care = shown(client, teacher, rid)
    assert care["pickup_notice"] is None
    assert "pickup_person" not in care["care_checks"]


def test_teacher_confirm_enqueues_recheck_when_guardian_snapshot_changes(
    client, parent, teacher, care_backend, monkeypatch
):
    """[TEST] 5번: 확인 시점에 등록 인계자 스냅샷이 바뀌면 주기 점검을 기다리지 않고 바로 다시 대조해요."""
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    reader = Reader(False, "아빠")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: reader)
    monkeypatch.setattr("app.modules.requests.care_read.read_care", lambda *a: False)

    rid = pickup(client, parent, body="[TEST] 아빠가 데리러 가요")
    assert reader.calls == 1

    # 확인 전에 등록 보호자의 관계가 엄마로 바뀐 상황을 만들어요(확인 때 새 스냅샷이 찍혀 token이 바뀜).
    if care_backend == "mock":
        store.state().guardian_relations[(seed.CHILD, seed.PARENT)] = "mother"
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE child_guardians SET relation='mother' WHERE child_id=:child AND user_id=:parent"),
                {"child": seed.CHILD, "parent": seed.PARENT},
            )

    reader.answer = {"differs": True, "person": "아빠"}
    res = client.post(
        f"{BASE}/requests/{rid}/care-decisions",
        headers=teacher,
        json={"decision": "confirm", "version": 1, "pickup_guardian_id": str(seed.PARENT)},
    )
    assert res.status_code == 200, res.text
    assert reader.calls == 2
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "different"
    assert shown(client, teacher, rid)["pickup_notice"]["person"] == "아빠"


def test_editing_only_pickup_time_preserves_existing_notice_without_rereading(
    client, parent, teacher, care_backend, monkeypatch
):
    """[TEST] 6번: 시각만 바꿔도 이미 뜬 '다름' 안내가 사라지지 않고 불필요한 재호출도 없어요."""
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    reader = Reader(True, "엄마")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: reader)
    monkeypatch.setattr("app.modules.requests.care_read.read_care", lambda *a: False)

    rid = pickup(client, parent, pickup_time="16:00")
    assert reader.calls == 1
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "different"

    res = client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "pickup_time": "16:30"})
    assert res.status_code == 200, res.text
    assert reader.calls == 1
    care = shown(client, teacher, rid)
    assert care["pickup_time"] == "16:30"
    assert care["pickup_notice"] == {"state": "different", "person": "엄마", "submitted_relation": None}

    # 새 글을 덧붙이면 그제야 다시 읽고 갱신해요.
    reader.answer = {"differs": False, "person": "아빠"}
    msg = client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 아빠가 가요"})
    assert msg.status_code == 201, msg.text
    assert reader.calls == 2
    assert shown(client, teacher, rid)["pickup_notice"] is None


def test_pickup_read_and_sweep_recheck_consent_and_do_not_starve_consented_requests(
    client, parent, teacher, care_backend, monkeypatch, _clock
):
    """[TEST] 7번: 동의를 다시 확인해 미동의 요청은 AI에 보내지 않고, 동의한 다른 요청을 막지도 않아요."""
    from app.modules.requests import pickup_notice

    rid_no_consent = pickup(client, parent)

    # 두 번째 보호자(동의 유지)로 다른 하원 요청도 만들어 둬요.
    if care_backend == "mock":
        store.state().children[seed.CHILD].guardian_ids.append(seed.PARENT_OTHER)
        store.state().guardian_relations[(seed.CHILD, seed.PARENT_OTHER)] = "mother"
    else:
        with transaction() as conn:
            conn.execute(
                text(
                    "INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:other,'mother') "
                    "ON CONFLICT (child_id,user_id) DO UPDATE SET relation='mother'"
                ),
                {"org": seed.ORG, "child": seed.CHILD, "other": seed.PARENT_OTHER},
            )
    other_parent = client.post(
        BASE + "/auth/login", json={"login_id": "parent02", "password": seed.DEMO_PASSWORD}
    ).json()["access_token"]
    other_headers = {"Authorization": f"Bearer {other_parent}"}
    rid_consented = pickup(client, other_headers, pickup_guardian_id=str(seed.PARENT_OTHER))

    # parent01의 현재 판 동의를 없애요(약관 판이 오른 상태와 같아요).
    if care_backend == "mock":
        store.state().consents = {k: v for k, v in store.state().consents.items() if k[1] != seed.PARENT}
    else:
        with transaction() as conn:
            conn.execute(text("DELETE FROM user_consents WHERE user_id=:parent"), {"parent": seed.PARENT})

    reader = Reader(True, "엄마")
    assert read(rid_no_consent, reader, care_backend) is False
    assert reader.calls == 0

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: reader)
    _clock[1](120)
    # 미동의 요청은 pending으로 남아 선생님이 직접 확인해요.
    assert shown(client, teacher, rid_no_consent)["pickup_notice"]["state"] == "pending"

    # sweep(limit=1)에서도 미동의 요청이 동의한 요청을 막지 않아요.
    assert pickup_notice.sweep(limit=1, mode=care_backend) == 1
    assert reader.calls == 1
    assert shown(client, teacher, rid_consented)["pickup_notice"]["state"] == "different"
    assert shown(client, teacher, rid_no_consent)["pickup_notice"]["state"] == "pending"


def test_parent_ask_omits_registered_names_unless_editing_pickup_card(client, parent, care_backend, monkeypatch):
    """[TEST] 8번: 일반 질문·투약 카드에서는 등록 보호자 이름을 빼고 관계만 보내고, 하원 확인 카드에서만 이름도 보내요."""
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend=care_backend))
    if care_backend == "mock":
        state = store.state()
        state.users[seed.PARENT].display_name = "가상작성자"
        state.users[seed.PARENT_OTHER].display_name = "비밀가족이름"
        state.children[seed.CHILD].guardian_ids = [seed.PARENT, seed.PARENT_OTHER]
        state.guardian_relations[(seed.CHILD, seed.PARENT_OTHER)] = "grandparent"
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE users SET display_name=:name WHERE id=:id"),
                [{"id": seed.PARENT, "name": "가상작성자"}, {"id": seed.PARENT_OTHER, "name": "비밀가족이름"}],
            )
            conn.execute(
                text("DELETE FROM child_guardians WHERE child_id=:child AND user_id<>:author"),
                {"child": seed.CHILD, "author": seed.PARENT},
            )
            conn.execute(
                text(
                    "INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:other,'grandparent')"
                ),
                {"org": seed.ORG, "child": seed.CHILD, "other": seed.PARENT_OTHER},
            )

    seen = []

    class Capture:
        def json(self, system, user):
            seen.append(json.loads(user))
            return {"look": [], "send": None, "risk_level": "normal"}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: Capture())

    # 1) 일반 질문 (chosen_type 없음)
    res = client.post(
        BASE + "/parent/ask",
        headers=parent,
        json={"child_id": str(seed.CHILD), "text": "[TEST] 내일 준비물 뭐예요?"},
    )
    assert res.status_code == 200 and res.json()["source"] == "ai"
    general = seen[-1]
    assert general["family_context"]["author"] == {
        "name": "가상작성자",
        "relation_to_child": "father",
        "relation_known": True,
    }
    assert all("name" not in person for person in general["family_context"]["registered_people"])
    assert {p["relation_to_child"] for p in general["family_context"]["registered_people"]} == {"father", "grandparent"}
    assert "비밀가족이름" not in json.dumps(general, ensure_ascii=False)

    # 2) 투약 확인 카드 (chosen_type="medication")
    res = client.post(
        BASE + "/parent/ask",
        headers=parent,
        json={"child_id": str(seed.CHILD), "text": "[TEST] 내일 감기약 5ml", "chosen_type": "medication"},
    )
    assert res.status_code == 200 and res.json()["source"] == "ai"
    med = seen[-1]
    assert all("name" not in person for person in med["family_context"]["registered_people"])
    assert "비밀가족이름" not in json.dumps(med, ensure_ascii=False)

    # 3) 하원 확인 카드 수정 중 (chosen_type="pickup") -> 이름 포함 허용
    res = client.post(
        BASE + "/parent/ask",
        headers=parent,
        json={"child_id": str(seed.CHILD), "text": "[TEST] 내일 할머니가 가요", "chosen_type": "pickup"},
    )
    assert res.status_code == 200 and res.json()["source"] == "ai"
    pick = seen[-1]
    assert {p["name"]: p["relation_to_child"] for p in pick["family_context"]["registered_people"]} == {
        "가상작성자": "father",
        "비밀가족이름": "grandparent",
    }


def test_connection_failures_stop_at_cap_and_reset_on_new_person(client, parent, teacher, care_backend, _clock):
    """[TEST] 9번: 연결 실패가 상한(8회)을 넘기면 unreadable로 끝나 더 부르지 않고, 사람을 바꾸면 새 예산이 생겨요."""
    rid = pickup(client, parent)
    reader = Reader()
    reader.answer = ModelError("[TEST] permanent 400")

    for _ in range(12):
        read(rid, reader, care_backend)
        _clock[1](1200)

    assert reader.calls == policy.FAILURE_LIMIT
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "unclear"

    # 사람을 바꾸면 다시 읽을 수 있어요.
    res = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 1, "pickup_guardian_id": None, "pickup_name": "[TEST] 김엄마", "pickup_relation": "엄마"},
    )
    assert res.status_code == 200, res.text
    reader.answer = {"differs": False, "person": "엄마"}
    assert read(rid, reader, care_backend) is True
    assert reader.calls == policy.FAILURE_LIMIT + 1
    assert shown(client, teacher, rid)["pickup_notice"] is None


def test_sweep_stops_when_time_budget_is_reached(client, parent, care_backend, monkeypatch):
    """[TEST] 4·10번: 주기 점검은 시간 예산을 넘기면 남은 건을 다음 차례로 넘겨 워커를 막지 않아요."""
    from app.modules.requests import pickup_notice

    for _ in range(4):
        pickup(client, parent)

    called = []
    fake_time = [0.0]
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(pickup_notice, "monotonic", lambda: fake_time[0])

    def slow_read(request_id, **kw):
        called.append(request_id)
        fake_time[0] += 25.0
        return True

    monkeypatch.setattr(pickup_notice, "read", slow_read)
    assert pickup_notice.sweep(limit=10, mode=care_backend, budget_seconds=45.0) == 2
    assert len(called) == 2
