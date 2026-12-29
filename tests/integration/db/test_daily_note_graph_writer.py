"""실제 그래프와 DB runner를 잇되 writer·checker는 가짜 모델만 쓴다."""

from dataclasses import replace
from datetime import datetime
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from sqlalchemy import text

from agents.graphs import daily_note as graph
from agents.llm import ModelError, OpenAIModel
from app.core.auth import issue_token
from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import runner, supplies
from tests.integration.api.helpers import BASE


@pytest.fixture
def graph_models(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("[TEST] 실제 모델 호출 금지")

    monkeypatch.setattr(OpenAIModel, "json", forbidden)
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))

    def install(writer, checker):
        class FakeModel:
            def __init__(self, answer):
                self.answer, self.inputs, self.others = answer, [], []

            def json(self, system, user):
                value = json.loads(user)
                if (reply := side_answer(system, value)) is not None:
                    self.others.append(value)
                    return reply
                self.inputs.append(value)
                return self.answer(value)

        models = {"DOCUMENT": FakeModel(writer), "CHECKER": FakeModel(checker)}
        monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: models[role])
        return models

    return install


def side_answer(system, value):
    """초안 쓰기·검사 말고 같은 자리로 나가는 물음의 답. 준비물은 쓴 대로 두고, 겹친 이름은 다른 아이가 맞다고 해요."""
    if "teacher_lines" in value:
        return {"lines": [dict(row, conflict=False, evidence=[]) for row in value["teacher_lines"]]}
    if "sentences" in value:
        yes = "## 질문: closed_day" not in system
        return {"answers": [{"no": row["no"], "answer": yes} for row in value["sentences"]]}
    return {"items": []} if "documents" in value else None


def echo_writer(value):
    return {"child": value["child_memo"] or None,
            "requests": [{"request_id": r["request_id"], "value": r["text"]} for r in value["requests"]]}


@pytest.fixture
def teacher(db_client):
    return {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}


def batch():
    return {"classroom_id": str(seed.CLASS_STAR), "note_date": datetime.now(KST).date().isoformat()}


def todays_requests():
    """그날 투약·귀가 요청만 알림장 재료예요. 문의는 받은함에서만 다뤄요."""
    now = datetime.now(KST)
    return [r for r in seed.DEMO_NOTE_REQUESTS if r["type"] in ("medication", "pickup")
            and r.get("created_at", now).astimezone(KST).date() == now.date()]


def draft(db_client, teacher, memos=()):
    return db_client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        **batch(), "activities": "[TEST] 블록 놀이", "supplies": "수건", "child_memos": list(memos)})


def notes(db_client, teacher, response):
    assert response.status_code == 202, response.text
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher)
    assert status.json()["draft_status"] == "succeeded", status.text
    listed = db_client.get(BASE + "/daily-notes", headers=teacher,
                           params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)})
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 20
    return listed.json()["items"]


def test_note_activity_runner_passes_only_common_evidence_to_graph_and_checker(
        db_client, teacher, seeded_db, graph_models, monkeypatch):
    models = graph_models(echo_writer, lambda _: {"checks": []})
    seen = []
    original = graph.draft_daily_notes

    def capture(payload, **kwargs):
        seen.append(payload)
        return original(payload, **kwargs)

    monkeypatch.setattr(graph, "draft_daily_notes", capture)
    evidence = {"title": "[TEST] 블록 놀이", "text": "[TEST] 탑을 쌓았어요.",
                "sources": ["teacher_text", "teacher"], "confirmed": True}
    response = db_client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        **batch(), "supplies": "[TEST] 수건", "activity_items": [{**evidence, "photo_ids": [str(seed.demo_id("a99"))]}],
        "child_memos": [{"child_id": str(seed.CHILD), "memo": "[TEST] 탑을 쌓음"}]})
    listed = notes(db_client, teacher, response)
    assert listed and len(seen) == 1 and seen[0]["activity_items"] == [evidence]
    assert seen[0]["activities"] == "[TEST] 탑을 쌓았어요."
    assert models["CHECKER"].inputs and all(v["activity_items"] == [evidence] for v in models["CHECKER"].inputs)
    assert all("activity_items" not in v for v in models["DOCUMENT"].inputs)


def test_graph_stores_unique_check_ids_then_resolves_and_sends(db_client, teacher, seeded_db, graph_models):
    def sensitive(value):
        return {"checks": [{"item_key": "child", "kind": "sensitive", "problem": "[TEST] 메모 확인",
                            "sentence": value["child_memo"]}] if value["child_memo"] else []}

    models = graph_models(echo_writer, sensitive)
    listed = notes(db_client, teacher, draft(db_client, teacher, [
        {"child_id": str(seed.CHILD), "memo": "[TEST] 열이 남"},
        {"child_id": str(seed.demo_id("503")), "memo": "[TEST] 약 먹음"}]))
    checked = [n for n in listed if n["open_checks"]]
    assert len(checked) == 2 and all(n["status"] == "needs_check" for n in checked)
    checks = [n["open_checks"][0] for n in checked]
    assert len({c["id"] for c in checks}) == 2
    assert all(UUID(c["id"]).version == 4 and c["request_id"] is None for c in checks)
    assert all(c["kind"] == "sensitive" and c["problem"] == "[TEST] 메모 확인" for c in checks)
    inputs = models["DOCUMENT"].inputs
    expected_children = {str(seed.CHILD), str(seed.demo_id("503"))}
    assert len(inputs) == len(models["CHECKER"].inputs) == len(expected_children)
    assert all(v["classroom"] == "만 4세 별빛반" and v["note_date"] == batch()["note_date"] for v in inputs)
    assert {r["request_id"] for v in inputs for r in v["requests"]} == set()
    with seeded_db.connect() as connection:
        stored = connection.execute(text("SELECT open_checks FROM daily_notes WHERE status='needs_check'"))
        assert {row[0][0]["id"] for row in stored} == {c["id"] for c in checks}
    target = checked[0]
    old_id = db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher,
                             json={"confirm": True, "resolved_checks": ["c1"]})
    assert old_id.status_code == 409
    for note in listed:
        resolved = db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]})
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["note"]["status"] == "ready" and resolved.json()["note"]["open_checks"] == []
    sent = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200 and sent.json()["sent_count"] == 20
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind='note_sent'")) == 18


def test_graph_writes_care_requests_without_models(db_client, teacher, graph_models):
    models = graph_models(lambda value: {"child": None, "requests": []}, lambda value: {"checks": []})
    listed = notes(db_client, teacher, draft(db_client, teacher))
    checks = [c for n in listed for c in n["open_checks"]]
    expected_requests = todays_requests()
    assert all(c["kind"] == "sensitive" and c["item_key"] == "medication" for c in checks)
    assert {line["source"]["request_id"] for n in listed for line in n["content"]["items"]
            if line["source"]["type"] == "request"} == {str(r["id"]) for r in expected_requests}
    assert all(UUID(c["id"]).version == 4 for c in checks)
    assert models["DOCUMENT"].inputs == models["CHECKER"].inputs == []
    assert all(line["key"] != "child" for n in listed for line in n["content"]["items"])
    blocked = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "NOTE_BATCH_BLOCKED"

    # 담임이 투약 확인 항목을 확인하면 반 발송이 가능하다.
    for note in listed:
        resolved = db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [check["id"] for check in note["open_checks"]]})
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["note"]["status"] == "ready"
        assert resolved.json()["note"]["open_checks"] == []
    sent = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200 and sent.json()["sent_count"] == 20


def test_superseded_graph_run_makes_no_next_model_call_or_overwrite(db_client, teacher, graph_models, monkeypatch):
    old_started, release_old, old_finished = Event(), Event(), Event()

    def writer(value):
        if not old_started.is_set():
            old_started.set()
            assert release_old.wait(20)
            old_finished.set()
            return {"child": "[TEST] 늦은 이전 초안", "requests": []}
        return echo_writer(value)

    def checker(value):
        return {"checks": []}

    models = graph_models(writer, checker)
    original_payload = runner._payload

    def only_test_child(connection, entry):
        value = original_payload(connection, entry)
        value["children"] = [child for child in value["children"] if child["child_id"] == str(seed.CHILD)]
        return value

    monkeypatch.setattr(runner, "_payload", only_test_child)
    # fixture의 FakeModel은 호출 시 입력을 기록하므로 실제 호출 횟수도 확인한다.
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=0.1))
    try:
        response = draft(db_client, teacher, [{"child_id": str(seed.CHILD), "memo": "[TEST] 모래놀이"}])
        assert response.status_code == 202
        input_id = response.json()["input_id"]
        assert old_started.is_set() and not old_finished.is_set()

        monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=5))
        regenerated = db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher)
        assert regenerated.status_code == 202, regenerated.text
        target = next(n for n in db_client.get(BASE + "/daily-notes", headers=teacher,
                         params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
                      if n["child_id"] == str(seed.CHILD))
        child_line = next(line for line in target["content"]["items"] if line["key"] == "child")
        assert child_line["value"] == "[TEST] 모래놀이"

        edited = json.loads(json.dumps(target["content"]))
        next(line for line in edited["items"] if line["key"] == "child")["value"] = "[TEST] 담임 수정본"
        changed = db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json={"content": edited})
        assert changed.status_code == 200, changed.text
    finally:
        release_old.set()
        assert old_finished.wait(20)

    # 이전 DOC 요청은 이미 진행 중이어서 끝날 수 있지만, 다음 CHECKER 호출은 token 검사에서 중단된다.
    assert len(models["DOCUMENT"].inputs) == 2
    assert len(models["CHECKER"].inputs) == 1
    after = db_client.get(BASE + "/daily-notes", headers=teacher,
                          params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    saved = next(n for n in after if n["child_id"] == str(seed.CHILD))
    assert saved["content"] == edited
    assert next(line for line in saved["content"]["items"] if line["key"] == "child")["value"] == "[TEST] 담임 수정본"


@pytest.mark.parametrize("failed_role,kind,keeps_child", [
    ("DOCUMENT", "draft_failed", False), ("CHECKER", "check_failed", True)])
def test_graph_model_failure_isolated_to_one_child(db_client, teacher, graph_models, failed_role, kind, keeps_child):
    def answer(role, value):
        if role == failed_role and value["child_memo"] == "[TEST] 실패":
            raise ModelError("[TEST] 가짜 모델 실패")
        return echo_writer(value) if role == "DOCUMENT" else {"checks": []}

    models = graph_models(lambda value: answer("DOCUMENT", value), lambda value: answer("CHECKER", value))
    listed = notes(db_client, teacher, draft(db_client, teacher, [
        {"child_id": str(seed.CHILD), "memo": "[TEST] 실패"},
        {"child_id": str(seed.demo_id("5401")), "memo": "[TEST] 성공 메모"}]))
    child = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    [check] = child["open_checks"]
    assert check["kind"] == kind and check["request_id"] is None and UUID(check["id"]).version == 4
    assert child["status"] == "needs_check"
    assert any(line["key"] == "child" for line in child["content"]["items"]) is keeps_child
    success = next(n for n in listed if n["child_id"] == str(seed.demo_id("5401")))
    assert success["status"] == "draft" and success["open_checks"] == []
    assert any(line["value"] == "[TEST] 성공 메모" for line in success["content"]["items"])
    # 전송 실패 재시도는 llm.py(API 6.2)가 하고, 그래프는 같은 모델 오류를 다시 묻지 않아요(#293)
    assert sum(v["child_memo"] == "[TEST] 실패" for v in models[failed_role].inputs) == 1


def test_graph_timeout_keeps_children_that_finished(db_client, teacher, graph_models, monkeypatch):
    """아이 하나가 5분을 넘겨도 끝난 아이 초안은 저장하고, 못 끝난 아이만 직접 쓰기·다시 만들기로 남는다(AUDIT 11번)."""
    release = Event()

    def writer(value):
        if value["child_memo"] == "[TEST] 느림":
            assert release.wait(20)
        return echo_writer(value)

    graph_models(writer, lambda value: {"checks": []})
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=4))
    try:
        listed = notes(db_client, teacher, draft(db_client, teacher, [
            {"child_id": str(seed.CHILD), "memo": "[TEST] 느림"},
            {"child_id": str(seed.demo_id("5401")), "memo": "[TEST] 빠름"}]))
    finally:
        release.set()
    slow = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    assert [c["kind"] for c in slow["open_checks"]] == ["draft_failed"] and slow["status"] == "needs_check"
    fast = next(n for n in listed if n["child_id"] == str(seed.demo_id("5401")))
    assert fast["status"] == "draft" and any(line["value"] == "[TEST] 빠름" for line in fast["content"]["items"])


def test_graph_leaves_family_only_memo_to_teacher_after_one_rewrite(db_client, teacher, graph_models):
    """가정사만 적힌 메모를 규칙대로 비우면 다시 쓰기는 한 번만 하고, 옮기지 않았다는 것을 선생님에게 함께 알린다."""
    def writer(value):
        return {"child": None, "requests": []}

    def checker(value):
        return {"checks": [{"item_key": "child", "kind": "sensitive", "problem": "[TEST] 가정 이야기라 알림장에 옮기지 않았어요",
                            "sentence": value["child_memo"]}] if value["child_memo"] else []}

    models = graph_models(writer, checker)
    listed = notes(db_client, teacher, draft(db_client, teacher, [{"child_id": str(seed.CHILD), "memo": "[TEST] 집에 일이 있대요"}]))
    child = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    assert child["status"] == "needs_check"
    assert [c["kind"] for c in child["open_checks"]] == ["sensitive", "return_limit"]
    assert child["open_checks"][1]["problem"] == "선생님 메모를 알림장에 옮기지 않았어요."
    assert sum(v["child_memo"] == "[TEST] 집에 일이 있대요" for v in models["DOCUMENT"].inputs) == 2


def test_family_only_memo_does_not_hide_medication_check_from_teacher(db_client, teacher, seeded_db, graph_models):
    """까닭 있는 확인으로 넘겨도 약·하원처럼 사람이 꼭 봐야 하는 코드 확인은 그대로 선생님에게 가고, AI 호출은 아이당 두 번을 넘지 않는다."""
    medication_id = seed.demo_id("7201")
    child_id = seed.demo_id("5412")
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET created_at=:at,care_date=CASE WHEN care_date IS NULL THEN NULL ELSE ((:at) AT TIME ZONE 'Asia/Seoul')::date END WHERE id=:id"),
                           {"at": datetime.now(KST), "id": medication_id})

    def writer(value):
        return {"child": None, "requests": [{"request_id": r["request_id"], "value": r["text"]} for r in value["requests"]]}

    def checker(value):
        return {"checks": [{"item_key": "child", "kind": "sensitive", "problem": "[TEST] 가정 이야기라 옮기지 않았어요",
                            "sentence": value["child_memo"]}] if value["child_memo"] else []}

    models = graph_models(writer, checker)
    listed = notes(db_client, teacher, draft(db_client, teacher, [{"child_id": str(child_id), "memo": "[TEST] 집에 일이 있대요"}]))
    target = next(n for n in listed if n["child_id"] == str(child_id))
    assert target["status"] == "needs_check"
    kinds = {(c["item_key"], c["kind"]) for c in target["open_checks"]}
    assert ("child", "sensitive") in kinds and any(key == "medication" for key, _ in kinds)
    assert ("child", "return_limit") in kinds and not any(kind == "draft_failed" for _, kind in kinds)
    assert sum(v["child_memo"] == "[TEST] 집에 일이 있대요" for v in models["DOCUMENT"].inputs) <= 2


def test_medication_code_check_and_checker_failure_are_both_saved(db_client, teacher, seeded_db, graph_models):
    medication_id = seed.demo_id("7201")
    child_id = seed.demo_id("5412")
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET created_at=:at,care_date=CASE WHEN care_date IS NULL THEN NULL ELSE ((:at) AT TIME ZONE 'Asia/Seoul')::date END WHERE id=:id"),
                           {"at": datetime.now(KST), "id": medication_id})

    def check(value):
        if value["child_memo"] == "[TEST] 투약 확인":
            raise ModelError("[TEST] 검사 실패")
        return {"checks": []}

    graph_models(echo_writer, check)
    listed = notes(db_client, teacher, draft(db_client, teacher, [
        {"child_id": str(child_id), "memo": "[TEST] 투약 확인"}]))
    target = next(n for n in listed if n["child_id"] == str(child_id))
    assert target["status"] == "needs_check"
    assert [c["kind"] for c in target["open_checks"]] == ["sensitive", "check_failed"]
    with seeded_db.connect() as connection:
        stored = connection.scalar(text("SELECT open_checks FROM daily_notes WHERE id=:id"), {"id": target["id"]})
    assert [c["kind"] for c in stored] == ["sensitive", "check_failed"]


def test_graph_entry_exception_marks_whole_job_failed(db_client, teacher, seeded_db, graph_models, monkeypatch):
    def fail(payload, *, writer, checker):
        raise RuntimeError("[TEST] 그래프 전체 실패")

    graph_models(echo_writer, lambda value: {"checks": []})
    monkeypatch.setattr(graph, "draft_daily_notes", fail)
    response = draft(db_client, teacher)
    assert response.status_code == 202
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
    assert status["draft_status"] == "failed" and status["error"]["code"] == "UPSTREAM_UNAVAILABLE"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 0


@pytest.mark.parametrize("blocked_role", ["DOCUMENT", "CHECKER"])
def test_superseded_graph_stops_before_next_model_call(
        db_client, teacher, seeded_db, monkeypatch, graph_models, open_days, blocked_role):
    started, release = Event(), Event()
    runs, calls = [], []

    class FakeModel:
        def __init__(self, role):
            if role == "DOCUMENT":
                runs.append(len(runs))
            self.run, self.role = runs[-1], role

        def json(self, system, user):
            calls.append((self.run, self.role))
            value = json.loads(user)
            if self.run == 0 and self.role == blocked_role:
                started.set()
                assert release.wait(20), "[TEST] 이전 호출 해제 시간 초과"
            if self.role == "DOCUMENT":
                return echo_writer(value)
            return {"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "[TEST] 다시 쓰기"}]
                    if self.run == 0 else []}

    monkeypatch.setattr("agents.ask.OpenAIModel", FakeModel)
    monkeypatch.setattr(supplies, "decide", lambda material, payload, live: supplies.stand_in(material))  # 준비물 호출은 따로 센다
    with seeded_db.begin() as connection:
        # 한 아이의 메모만 모델을 호출하게 해서 옛 실행의 호출 수를 정확히 센다.
        connection.execute(text("UPDATE requests SET created_at=created_at-interval '1 day',care_date=CASE WHEN care_date IS NULL THEN NULL ELSE ((created_at-interval '1 day') AT TIME ZONE 'Asia/Seoul')::date END"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        previous = pool.submit(draft, db_client, teacher,
                               [{"child_id": str(seed.CHILD), "memo": "[TEST] 블록 놀이"}])
        try:
            assert started.wait(15), "[TEST] 이전 호출 시작 시간 초과"
            with seeded_db.begin() as connection:
                input_id = connection.scalar(text("SELECT id FROM daily_note_inputs"))
                connection.execute(text("""
                    UPDATE cards SET draft=draft || '{"draft_started_at":"2020-01-01T00:00:00+09:00"}'::jsonb
                    WHERE subject_id=:id
                """), {"id": input_id})
            response = db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher)
            before = notes(db_client, teacher, response)
            assert all(n["status"] == "draft" for n in before)
        finally:
            release.set()
        old_response = previous.result(timeout=15)
    assert notes(db_client, teacher, old_response) == before
    assert [role for run, role in calls if run == 0] == (
        ["DOCUMENT"] if blocked_role == "DOCUMENT" else ["DOCUMENT", "CHECKER"])
    assert [role for run, role in calls if run == 1] == ["DOCUMENT", "CHECKER"]
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT draft_status FROM daily_note_inputs")) == "succeeded"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='tool_failed'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='daily_note_drafted'")) == 20
