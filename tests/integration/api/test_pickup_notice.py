"""[TEST] 원문과 고른 인계자의 차이는 막지 않고 교직원에게 알려요. 같은 계약을 mock·DB에서 밟아요."""
import json
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from agents.llm import ModelError
from app.mock import seed, store
from app.core.schedule import KST
from tests.integration.api.helpers import BASE
from tests.integration.api import test_care_requests as shared

care_backend = shared.care_backend
create = shared.create


@pytest.fixture(autouse=True)
def registered_father(care_backend):
    if care_backend == "mock":
        store.state().guardian_relations[(seed.CHILD, seed.PARENT)] = "father"
    else:
        from sqlalchemy import text
        from app.core.db import transaction
        with transaction() as conn:
            conn.execute(text("UPDATE child_guardians SET relation='father' WHERE child_id=:child AND user_id=:parent"), {"child": seed.CHILD, "parent": seed.PARENT})


@pytest.fixture(autouse=True)
def _notice_clock(monkeypatch):
    from app.core import pickup_notice as policy
    value = [datetime.now(KST)]
    monkeypatch.setattr(policy, "now", lambda: value[0])
    monkeypatch.setattr(store, "now", lambda: value[0])
    def advance(seconds=120):
        value[0] += timedelta(seconds=seconds)
    return advance


class Reader:
    def __init__(self, differs=True, person="엄마", during=None):
        self.answer = {"differs": differs, "person": person}
        self.during, self.calls, self.seen = during, 0, None

    def json(self, system, user):
        self.calls += 1
        self.seen = json.loads(user)
        if self.during:
            self.during()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def read(rid, reader, mode):
    from app.modules.requests import pickup_notice
    return pickup_notice.read(UUID(rid), model=reader, mode=mode)


def shown(client, actor, rid):
    return client.get(f"{BASE}/requests/{rid}", headers=actor).json()["care"]


def pickup(client, parent, **extra):
    response = create(client, parent, "pickup", **{"body": "[TEST] 오늘 엄마가 데리러 가요", **extra})
    assert response.status_code == 202, response.text
    return response.json()["request"]["id"]


def test_relation_before_server_normalization_is_kept_and_never_rejected(client, parent, teacher, care_backend):
    rid = pickup(client, parent, pickup_relation="mother")  # 시험에서 seed.PARENT를 아빠로 등록했어요
    care = shown(client, teacher, rid)
    assert care["pickup_relation"] == "father"
    assert care["pickup_notice"]["submitted_relation"] == "mother"
    assert "pickup_person" in care["care_checks"]


def test_full_registered_card_is_read_and_both_staff_lists_see_the_same_notice(client, parent, teacher, director, care_backend):
    rid = pickup(client, parent)
    reader = Reader(True, "엄마")
    assert read(rid, reader, care_backend) is True
    care = shown(client, teacher, rid)
    assert care["pickup_notice"] == {"state": "different", "person": "엄마", "submitted_relation": None}
    for actor in (teacher, director):
        item = next(c for c in client.get(BASE + "/care-requests?size=100", headers=actor).json()["items"] if c["id"] == rid)
        assert item["pickup_notice"] == care["pickup_notice"]
        assert "pickup_person" in item["care_checks"]
    # 표시는 안내라 확인을 막지 않아요
    result = client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                         json={"decision": "confirm", "version": care["version"], "pickup_guardian_id": str(seed.PARENT)})
    assert result.status_code == 200, result.text


def test_another_person_mentioned_in_a_valid_handoff_is_not_a_keyword_conflict(client, parent, teacher, care_backend):
    rid = pickup(client, parent, body="[TEST] 엄마 대신 아빠가 가요")
    assert read(rid, Reader(False, "아빠"), care_backend)
    care = shown(client, teacher, rid)
    assert care["pickup_notice"] is None and "pickup_person" not in care["care_checks"]


@pytest.mark.parametrize("answer", [ModelError("[TEST] timeout"), {}, {"differs": False}, {"differs": True, "person": "없는 사람"}])
def test_failure_is_pending_and_retried_without_losing_the_request(client, parent, teacher, care_backend, answer, _notice_clock, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("app.modules.requests.pickup_notice.enqueue", lambda *a, **kw: None)
    rid = pickup(client, parent)
    reader = Reader()
    reader.answer = answer
    assert read(rid, reader, care_backend) is False
    assert shown(client, teacher, rid)["pickup_notice"] is None
    _notice_clock()
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "pending"
    assert read(rid, Reader(False, "엄마"), care_backend)
    assert shown(client, teacher, rid)["pickup_notice"] is None


@pytest.mark.parametrize("change", ["care", "cancel", "messages", "day"])
def test_old_model_answer_never_attaches_after_a_parent_change(client, parent, teacher, care_backend, change):
    rid = pickup(client, parent)
    url = f"{BASE}/requests/{rid}"
    def during():
        if change == "cancel":
            response = client.post(url + "/cancel", headers=parent)
        elif change == "messages":
            response = client.post(url + "/messages", headers=parent, json={"body": "[TEST] 아빠가 대신 가요"})
        else:
            fields = {"pickup_guardian_id": None, "pickup_name": "[TEST] 김아빠", "pickup_relation": "아빠"} if change == "care" else {"care_date": str(store.now().astimezone(KST).date() + timedelta(days=1))}
            response = client.patch(url + "/care", headers=parent, json={"version": 1, **fields})
        assert response.is_success, response.text
    assert read(rid, Reader(True, "엄마", during), care_backend) is False
    care = shown(client, teacher, rid)
    assert not care.get("pickup_notice") or care["pickup_notice"]["state"] == "pending"
    if change == "messages":
        reader = Reader(False, "아빠")
        assert read(rid, reader, care_backend)
        assert reader.seen["body"].endswith("아빠가 대신 가요")
        assert shown(client, teacher, rid)["pickup_notice"] is None


def test_changing_the_person_invalidates_an_existing_notice_and_can_clear_it(client, parent, teacher, care_backend):
    rid = pickup(client, parent)
    assert read(rid, Reader(True, "엄마"), care_backend)
    response = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                            json={"version": 1, "pickup_guardian_id": None, "pickup_relation": "엄마", "pickup_name": "[TEST] 김엄마"})
    assert response.status_code == 200
    assert shown(client, teacher, rid)["pickup_notice"] is None
    assert read(rid, Reader(False, "엄마"), care_backend)
    assert shown(client, teacher, rid)["pickup_notice"] is None


def test_failed_background_read_is_recovered_by_the_periodic_sweep(client, parent, teacher, care_backend, monkeypatch, _notice_clock):
    from app.modules.requests import pickup_notice
    reader = Reader()
    reader.answer = ModelError('[TEST] slow model')
    monkeypatch.setenv('LLM_MODEL_SUPERVISOR', '[TEST]')
    monkeypatch.setattr('agents.ask.OpenAIModel', lambda *a, **kw: reader)
    # 일반 빈 칸 읽기와 별개인 인계자 대조만 재요.
    monkeypatch.setattr('app.modules.requests.care_read.read_care', lambda *a: False)
    rid = pickup(client, parent)
    assert reader.calls == 1
    assert shown(client, teacher, rid)['pickup_notice'] is None
    _notice_clock()
    assert shown(client, teacher, rid)['pickup_notice']['state'] == 'pending'
    reader.answer = {'differs': True, 'person': '엄마'}
    assert pickup_notice.sweep(mode=care_backend) >= 1
    assert shown(client, teacher, rid)['pickup_notice']['person'] == '엄마'
    calls = reader.calls
    assert pickup_notice.read(UUID(rid), mode=care_backend) is False and reader.calls == calls


def test_relation_warning_tracks_the_latest_supplied_value(client, parent, teacher, care_backend):
    rid = pickup(client, parent, pickup_relation='mother')
    url = f'{BASE}/requests/{rid}/care'
    for version, relation in [(1, 'grandparent'), (2, 'father')]:
        response = client.patch(url, headers=parent, json={'version': version, 'pickup_relation': relation})
        assert response.status_code == 200
        assert shown(client, teacher, rid)['pickup_relation'] == 'father'
        assert read(rid, Reader(False, '엄마'), care_backend)
        notice = shown(client, teacher, rid)['pickup_notice']
        assert (notice['submitted_relation'] if notice else None) == (relation if version == 1 else None)


def test_the_comparison_masks_other_children_and_sensitive_text(client, parent, teacher, care_backend):
    from sqlalchemy import text
    from app.core.db import transaction
    if care_backend == 'mock':
        other = next(c for c in store.state().children.values() if c.org_id == seed.ORG and c.id != seed.CHILD)
        other.display_name = '다른아이이름'
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE children SET display_name='다른아이이름' WHERE id=(SELECT id FROM children WHERE org_id=:org AND id<>:child LIMIT 1)"), {'org':seed.ORG, 'child':seed.CHILD})
    rid = pickup(client, parent, body='[TEST] 다른아이이름한테 인사하고 엄마가 데리러 가요. 010-1234-5678')
    reader = Reader(True, '엄마')
    assert read(rid, reader, care_backend)
    assert '다른아이이름' not in json.dumps(reader.seen, ensure_ascii=False)
    assert '010-1234-5678' not in json.dumps(reader.seen, ensure_ascii=False)
    assert shown(client, teacher, rid)['pickup_notice']['person'] == '엄마'


def test_selecting_the_registered_mother_clears_the_old_father_notice(client, parent, teacher, care_backend):
    from sqlalchemy import text
    from app.core.db import transaction
    if care_backend == 'mock':
        store.state().children[seed.CHILD].guardian_ids.append(seed.PARENT_OTHER)
        store.state().guardian_relations[(seed.CHILD, seed.PARENT_OTHER)] = 'mother'
    else:
        with transaction() as conn:
            conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:mom,'mother') ON CONFLICT (child_id,user_id) DO UPDATE SET relation='mother'"), {'org':seed.ORG, 'child':seed.CHILD, 'mom':seed.PARENT_OTHER})
    rid = pickup(client, parent)
    assert read(rid, Reader(True, '엄마'), care_backend)
    response = client.patch(f'{BASE}/requests/{rid}/care', headers=parent,
                            json={'version':1, 'pickup_guardian_id':str(seed.PARENT_OTHER)})
    assert response.status_code == 200, response.text
    care = shown(client, teacher, rid)
    assert care['pickup_guardian_id'] == str(seed.PARENT_OTHER) and care['pickup_relation'] == 'mother'
    assert care['pickup_notice'] is None
    assert read(rid, Reader(False, '엄마'), care_backend)
    assert shown(client, teacher, rid)['pickup_notice'] is None


def test_each_day_is_compared_for_that_day_and_all_days_messages_trigger_new_reads(client, parent, teacher, care_backend, monkeypatch):
    from app.core import config
    from dataclasses import replace
    today = store.now().astimezone(KST).date()
    tomorrow = today + timedelta(days=1)
    class PerDay(Reader):
        def json(self, system, user):
            data = json.loads(user)
            day = data['care_date']
            self.answer = {'differs':day == str(tomorrow), 'person':'엄마' if day == str(tomorrow) else '아빠'}
            return super().json(system, user)
    reader = PerDay()
    monkeypatch.setenv('LLM_MODEL_SUPERVISOR', '[TEST]')
    monkeypatch.setattr('agents.ask.OpenAIModel', lambda *a, **kw: reader)
    monkeypatch.setattr('app.modules.requests.care_read.read_care', lambda *a: False)
    # A 판도 같은 인계자 확인을 거쳐요(빈 칸 채우기 경로와 독립).
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design='a'))
    rid = pickup(client, parent, body='[TEST] 오늘은 아빠가, 내일은 엄마가 데리러 가요', care_dates=[str(today),str(tomorrow)])
    assert reader.calls == 2
    items = client.get(BASE+'/care-requests?size=100', headers=teacher).json()['items']
    own = next(c for c in items if c['id'] == rid)
    assert own['pickup_notice'] is None
    from app import backend
    if care_backend == 'mock':
        linked = backend.request_actions.day_group(store.state().requests[UUID(rid)])
        other_id = str(next(r.id for r in linked if str(r.id) != rid))
    else:
        from app.core.db import transaction
        from app.modules.requests import commands
        with transaction() as conn:
            rows = commands.day_group(conn, commands.get_request(conn, seed.ORG, UUID(rid)))
        other_id = str(next(r['id'] for r in rows if str(r['id']) != rid))
    assert shown(client, teacher, other_id)['pickup_notice']['person'] == '엄마'
    response = client.post(f'{BASE}/requests/{rid}/messages', headers=parent,
                           json={'body':'[TEST] 내일도 아빠가 가요', 'all_days':True})
    assert response.status_code == 201, response.text
    assert reader.calls == 4  # 끝나지 않은 두 날을 각각 다시 읽어요


def test_api_maintenance_retries_without_holding_a_database_connection(client, parent, teacher, care_backend, monkeypatch):
    from app.core import jobs
    rid = pickup(client, parent)
    reader = Reader(True, '엄마')
    monkeypatch.setenv('LLM_MODEL_SUPERVISOR', '[TEST]')
    monkeypatch.setattr('agents.ask.OpenAIModel', lambda *a, **kw: reader)
    # 이 시험은 인계자 재시도 단계만 실제로 실행해요. 다른 유지보수는 대상 밖이에요.
    monkeypatch.setattr(jobs, 'isolated_step', lambda name, run: run() if name == 'pickup_notice' else [])
    monkeypatch.setattr('app.modules.memories.records.maintenance', lambda: None)
    jobs.run_pickup_maintenance(mode="mock") if care_backend == "mock" else jobs.run_api_maintenance()
    assert shown(client, teacher, rid)['pickup_notice']['person'] == '엄마'


def test_prompt_survives_the_deployed_app_folder_layout(tmp_path):
    import importlib.util
    from pathlib import Path
    from app.modules.requests import pickup_notice
    deployed = tmp_path / "app/modules/requests/pickup_notice.py"
    deployed.parent.mkdir(parents=True)
    deployed.write_text(Path(pickup_notice.__file__).read_text())
    spec = importlib.util.spec_from_file_location("deployed_pickup_notice", deployed)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PROMPT.is_file()
    assert "선생님" in module.PROMPT.read_text(encoding="utf-8")
