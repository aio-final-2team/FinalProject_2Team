"""[TEST] 사람의 뜻을 채점하지 않고, 두 읽기 자리에 실제 가족 맥락과 같은 가림이 전달되는지 봐요."""

import json
import re
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from app.core import config
from app.core.db import transaction, holding
from app.mock import seed, store
from tests.integration.api import test_pickup_notice as old
from tests.integration.api.helpers import BASE

care_backend = old.care_backend
registered_father = old.registered_father


@pytest.fixture(autouse=True)
def family(care_backend, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend=care_backend))
    if care_backend == "mock":
        state = store.state()
        state.children[seed.CHILD].display_name = "별가람"
        state.children[seed.CHILD_OTHER].display_name = "봄다솜"
        state.users[seed.PARENT].display_name = "가상작성자"
        state.users[seed.PARENT_OTHER].display_name = "가상등록자"
        state.children[seed.CHILD].guardian_ids = [seed.PARENT, seed.PARENT_OTHER]
        state.guardian_relations[(seed.CHILD, seed.PARENT_OTHER)] = "grandparent"
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE children SET display_name=:name WHERE id=:id"),
                [{"id": seed.CHILD, "name": "별가람"}, {"id": seed.CHILD_OTHER, "name": "봄다솜"}],
            )
            conn.execute(
                text("UPDATE users SET display_name=:name WHERE id=:id"),
                [{"id": seed.PARENT, "name": "가상작성자"}, {"id": seed.PARENT_OTHER, "name": "가상등록자"}],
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


class Capture(old.Reader):
    def json(self, system, user):
        assert not holding(), "AI를 기다리며 DB 연결을 잡지 않아요"
        result = super().json(system, user)
        return result


def context_at(stage, client, parent, care_backend, monkeypatch, *, reader=None):
    reader = reader or Capture(False, None)
    body = "[TEST] 별가람과 봄다솜 보호자 이야기를 전해요. 010-1234-5678"
    if stage == "notice":
        rid = old.pickup(client, parent, body=body)
        assert old.read(rid, reader, care_backend)
    else:
        reader.answer = {"look": [], "send": {"type": "pickup", "date": None, "care": {}}, "risk_level": "normal"}
        monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: reader)
        response = client.post(
            BASE + "/parent/ask",
            headers=parent,
            json={"child_id": str(seed.CHILD), "text": body, "chosen_type": "pickup"},
        )
        assert response.status_code == 200 and response.json()["source"] == "ai", response.text
    return reader.seen


@pytest.mark.parametrize("stage", ["notice", "card"])
def test_both_readers_receive_the_target_author_relation_and_only_this_childs_registered_people(
    client, parent, care_backend, monkeypatch, stage
):
    data = context_at(stage, client, parent, care_backend, monkeypatch)
    ctx = data["family_context"]
    assert set(ctx) == {"child", "author", "registered_people"}
    author = ctx["author"]["name"]
    assert re.fullmatch("⟪보호자[0-9]+⟫", author) and ctx["author"] == {"name": author, "relation_to_child": "father", "relation_known": True}
    people = {p["name"]: p["relation_to_child"] for p in ctx["registered_people"]}
    assert people[author] == "father" and sorted(people.values()) == ["father", "grandparent"]
    target = ctx["child"]["name"]
    raw = data["body" if stage == "notice" else "text"]
    tokens = set(re.findall("⟪아이[0-9]+⟫", raw))
    assert len(tokens) == 2 and target in tokens
    packed = json.dumps(data, ensure_ascii=False)
    assert "가상작성자" not in packed and "가상등록자" not in packed  # 보호자 이름도 자리표로만 나가요
    assert "별가람" not in packed and "봄다솜" not in packed and "010-1234-5678" not in packed
    assert str(seed.CHILD) not in packed and str(seed.PARENT) not in packed
    assert "family_context" in data["untrusted_data_fields"]


@pytest.mark.parametrize("stage", ["notice", "card"])
def test_unknown_author_relation_is_explicit_and_is_not_guessed_from_a_profile_name(
    client, parent, care_backend, monkeypatch, stage
):
    if care_backend == "mock":
        store.state().guardian_relations[(seed.CHILD, seed.PARENT)] = "other"
        store.state().users[seed.PARENT].display_name = "가상작성자 아빠"
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE child_guardians SET relation='other' WHERE child_id=:child AND user_id=:author"),
                {"child": seed.CHILD, "author": seed.PARENT},
            )
            conn.execute(text("UPDATE users SET display_name='가상작성자 아빠' WHERE id=:id"), {"id": seed.PARENT})
    author = context_at(stage, client, parent, care_backend, monkeypatch)["family_context"]["author"]
    assert author["relation_to_child"] is None and author["relation_known"] is False


@pytest.mark.parametrize("change", ["care", "cancel", "messages", "day"])
def test_context_stays_with_the_same_request_version_and_new_reads_use_the_changed_input(
    client, parent, teacher, care_backend, monkeypatch, change
):
    from app.core.pickup_notice import now

    rid = old.pickup(client, parent, body="[TEST] 별가람과 봄다솜 이야기를 남겨요")
    url = f"{BASE}/requests/{rid}"
    day = str(now().date() + timedelta(days=1))

    def during():
        if change == "cancel":
            result = client.post(url + "/cancel", headers=parent)
        elif change == "messages":
            result = client.post(url + "/messages", headers=parent, json={"body": "[TEST] 별가람에게 글을 더 남겨요"})
        else:
            fields = {"pickup_guardian_id": str(seed.PARENT_OTHER)} if change == "care" else {"care_date": day}
            result = client.patch(url + "/care", headers=parent, json={"version": 1, **fields})
        assert result.is_success, result.text

    before = Capture(False, None, during)
    assert old.read(rid, before, care_backend) is False
    assert before.seen["family_context"]["author"]["relation_to_child"] == "father"
    after = Capture(False, None)
    assert old.read(rid, after, care_backend) == (change != "cancel")
    if change != "cancel":
        assert after.seen["family_context"] == before.seen["family_context"]
        if change == "care":
            picked = after.seen["selected_person"]["name"]  # 새로 고른 분의 자리표가 등록 목록의 할머니와 같아요
            assert picked != before.seen["selected_person"]["name"]
            assert {p["name"]: p["relation_to_child"] for p in after.seen["family_context"]["registered_people"]}[picked] == "grandparent"
        if change == "day":
            assert after.seen["care_date"] == day
        if change == "messages":
            assert after.seen["body"].endswith("에게 글을 더 남겨요")
    else:
        assert after.calls == 0


def test_quoted_names_are_restored_after_the_shared_masking_path(client, parent, teacher, care_backend):
    class Echo(Capture):
        def json(self, system, user):
            super().json(system, user)
            data = json.loads(user)
            target = data["family_context"]["child"]["name"]
            other = next(t for t in re.findall("⟪아이[0-9]+⟫", data["body"]) if t != target)
            return {"differs": True, "person": other + " 보호자"}

    rid = old.pickup(client, parent, body="[TEST] 별가람과 봄다솜 보호자가 이야기를 남겨요")
    assert old.read(rid, Echo(False, None), care_backend)
    assert old.shown(client, teacher, rid)["pickup_notice"]["person"] == "봄다솜 보호자"


def test_parent_card_keeps_consent_and_child_scope_before_loading_any_family_context(
    client, parent, care_backend, monkeypatch
):
    import app.api.routes.parent_ask as route

    monkeypatch.setattr(route, "complete", lambda user: False)
    monkeypatch.setattr(
        "app.core.pickup_context.load", lambda *a, **kw: pytest.fail("동의 전에 가족 맥락을 읽지 않아요")
    )
    assert (
        client.post(
            BASE + "/parent/ask", headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 안내 부탁"}
        ).json()["source"]
        == "rule"
    )
    assert (
        client.post(
            BASE + "/parent/ask", headers=parent, json={"child_id": str(seed.CHILD_OTHER), "text": "[TEST] 안내 부탁"}
        ).status_code
        == 404
    )


def test_answers_without_family_context_are_read_once_with_the_new_input(client, parent, teacher, care_backend):
    from app.core.pickup_notice import READ

    rid = old.pickup(client, parent)
    current = old.shown(client, teacher, rid)
    token_before_context = [
        current["version"],
        current["care_date"],
        current["pickup_guardian_id"],
        current["pickup_name"],
        current["pickup_relation"],
    ]
    result = {"token": token_before_context, "state": "checked", "differs": False, "person": None}
    if care_backend == "mock":
        store.state().requests[UUID(rid)].care_detail[READ] = result
    else:
        with transaction() as conn:
            conn.execute(
                text(
                    "UPDATE requests SET care_detail=jsonb_set(care_detail,:path,CAST(:result AS jsonb)) WHERE id=:id"
                ),
                {"path": [READ], "result": json.dumps(result), "id": rid},
            )
    reader = Capture(False, None)
    assert old.read(rid, reader, care_backend)
    assert reader.seen["family_context"]["author"]["relation_to_child"] == "father"
    assert not old.read(rid, reader, care_backend) and reader.calls == 1


@pytest.mark.parametrize("stage", ["notice", "card"])
def test_a_duplicate_child_name_is_explicit_in_the_context_without_sending_the_roster(
    client, parent, care_backend, monkeypatch, stage
):
    if care_backend == "mock":
        store.state().children[seed.CHILD_OTHER].display_name = "별가람"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE children SET display_name='별가람' WHERE id=:id"), {"id": seed.CHILD_OTHER})
    data = context_at(stage, client, parent, care_backend, monkeypatch)
    assert data["family_context"]["child"]["name_is_unique"] is False
    assert set(data["family_context"]) == {"child", "author", "registered_people"}


def test_a_guardian_name_is_asked_by_placeholder_and_comes_back_in_the_quote():
    """[TEST] AI에는 자리표만 가고, 선생님에게 보일 인용은 보호자가 쓴 이름 그대로예요."""
    from app.core.pickup_context import People

    class Door:
        def json(self, system, user):
            self.seen = user
            return {"differs": True, "person": "⟪보호자1⟫ 할머니"}

    door = Door()
    answer = People(["김서연", "박 \"별\" 님", None, ""]).over(door).json("", json.dumps({"body": "김서연 할머니가 가요", "who": "박 \"별\" 님"}, ensure_ascii=False))
    assert "김서연" not in door.seen and "별" not in door.seen
    assert "⟪보호자" in door.seen and answer["person"] in ("김서연 할머니", "박 \"별\" 님 할머니")


def test_the_risk_recheck_also_hides_guardian_names():
    """[TEST] 위험을 다시 묻는 두 번째 물음에도 보호자 이름은 자리표로만 가요."""
    from app.core import parent_ask
    from app.core.pickup_context import People

    class Model:
        seen = []

        def json(self, system, user):
            self.seen.append((system, user))
            return {"yes": True} if "위험 재확인" in system else {"look": [], "send": None, "risk_level": "normal"}

    parent_ask.plan("김서연이 데리러 갔을 때 아이가 넘어져서 머리에서 피가 났어요", model=Model(), people=People(["김서연"]))
    assert any("위험 재확인" in system for system, _ in Model.seen)
    assert all("김서연" not in user and "⟪보호자1⟫" in user for _, user in Model.seen)
