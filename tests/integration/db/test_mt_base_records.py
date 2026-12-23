"""[TEST] 서비스 기록의 실제 저장·격리·정리. 외부 호출은 하지 않는다."""

import json
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core import config, jobs
from app.core.request_id import active_trace_id
from app.maintenance import purge_org, purge_withdrawn
from app.mock import seed

TABLES = {"ai_runs", "ai_eval_scores", "access_logs", "daily_note_sent_versions"}
PRIVATE = "[TEST] 원문은 보내지 마세요"
PARENT = SimpleNamespace(id=seed.PARENT, org_id=seed.ORG, role="parent", display_name=PRIVATE)


def test_schema_round_trip(seeded_db, alembic_config):
    def tables():
        return set(inspect(seeded_db).get_table_names())

    assert TABLES <= tables()
    command.downgrade(alembic_config, "0039-1")
    assert not tables() & TABLES
    command.upgrade(alembic_config, "head")
    assert TABLES <= tables()
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT id FROM children WHERE id=:id"), {"id": seed.CHILD}) == seed.CHILD
        other = c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 이웃') RETURNING id"))
        for org, outcome in [(other, "ok"), (seed.ORG, "typo")]:
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text("""INSERT INTO ai_runs(org_id,child_id,feature,role,model,outcome)
                    VALUES (:org,:child,'reply','writer','test',:outcome)"""),
                    dict(org=org, child=seed.CHILD, outcome=outcome))


@pytest.mark.parametrize("level", ["basic", "debug"])
@pytest.mark.parametrize("design", ["legacy", "a"])
def test_write_scoped_calls_and_access(seeded_db, monkeypatch, level, design):
    from app.core.ai_runs import ai_run, note_issues, note_used, record
    from app.core.access_log import record_access

    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=level, agent_design=design))
    rule, target = uuid4(), uuid4()
    token = active_trace_id.set("test-trace")
    try:
        with ai_run("reply", "writer", org_id=seed.ORG, child_id=seed.CHILD, target_type="card",
                    target_id=target, prompt_version="v2"):
            note_used([5, 5], [rule])
            note_used(memory_ids=[6])
            record(model="test", prompt_tokens=8, completion_tokens=4, latency_ms=18, retries=1,
                   input_chars=9, output_text=PRIVATE)
            with ai_run("reply", "checker", trace_id="check"):
                record(model="test", outcome="fallback", error_type="TimeoutError")
                note_issues(["citation", "citation"])
                note_issues(["날짜", PRIVATE, {"problem": PRIVATE}])
            record(model="test", outcome="failed", error_type="ValueError")
        record(model="other", role="gather")
        record_access(user=PARENT, action="view", resource_type="daily_note", resource_id=target)
        record_access(user=None, action="login", resource_type="session", result="failed")
    finally:
        active_trace_id.reset(token)

    with seeded_db.connect() as c:
        rows = c.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()
        first, checker, last, unknown = rows
        assert (first.feature, first.role, first.prompt_version, first.org_id, first.child_id) == (
            "reply", "writer", "v2", seed.ORG, seed.CHILD)
        assert (first.target_type, first.target_id, first.trace_id) == ("card", str(target), "test-trace")
        assert (first.prompt_tokens, first.completion_tokens, first.retries, first.latency_ms) == (8, 4, 1, 18)
        assert (first.input_chars, first.output_chars, first.output_sha) == (
            9, len(PRIVATE), sha256(PRIVATE.encode()).hexdigest())
        assert first.memory_ids == [5, 6] and first.rule_ids == [str(rule)]
        assert (checker.role, checker.outcome, checker.error_type, checker.trace_id) == (
            "checker", "fallback", "TimeoutError", "check")
        assert (checker.org_id, checker.child_id, checker.target_id) == (seed.ORG, seed.CHILD, str(target))
        assert checker.check_issue_codes == {"citation": 2, "날짜": 1}
        assert checker.detail == ({"attempts": [["citation", "citation"], ["날짜"]]} if level == "debug" else None)
        assert (last.role, last.outcome, last.trace_id) == ("writer", "failed", "test-trace")
        assert first.check_issue_codes == last.check_issue_codes == {}
        assert unknown.feature == "unknown" and unknown.org_id is None and unknown.memory_ids == []
        logs = c.execute(text("SELECT * FROM access_logs ORDER BY created_at")).mappings().all()
        view, failed = logs
        assert (view.org_id, view.user_id, view.role, view.action, view.resource_id, view.trace_id) == (
            seed.ORG, seed.PARENT, "parent", "view", str(target), "test-trace")
        assert failed.user_id is None and failed.org_id is None and failed.result == "failed"
        assert PRIVATE not in str((rows, logs))


def test_access_log_is_committed_on_return_and_gives_up_on_a_lock(seeded_db, monkeypatch, caplog):
    from app.core.access_log import record_access

    def save(action):
        record_access(user=PARENT, action=action, resource_type="daily_note", resource_id=[uuid4(), uuid4()])
        with seeded_db.connect() as c:  # 다른 연결에서도 바로 보여야 확정된 거예요
            return c.scalar(text("SELECT count(*) FROM access_logs WHERE action=:action"), {"action": action})

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    assert save("before") == 2
    with seeded_db.begin() as c:
        c.execute(text("LOCK TABLE access_logs IN SHARE MODE"))
        assert save("locked") == 0
    assert "기록 실패 step=record_access error_type=LockNotAvailable" in caplog.text
    # 실패한 연결을 다시 써도 앞의 잠금 제한이나 실패가 남지 않아요
    assert save("after") == save("locked") == 2


def add_rows(c, org, child, note):
    key = dict(org=org, child=child, note=note)
    key["run"] = c.scalar(text("""INSERT INTO ai_runs(org_id,child_id,feature,role,model,outcome)
        VALUES (:org,:child,'daily_note','writer','test','ok') RETURNING id"""), key)
    c.execute(text("""INSERT INTO ai_eval_scores(org_id,child_id,ai_run_id,feature,target_type,target_id,
        judge_model,rubric_version,score) VALUES (:org,:child,:run,'daily_note','note',CAST(:note AS text),'test','1',1)"""), key)
    c.execute(text("""INSERT INTO access_logs(org_id,role,action,resource_type,resource_id,result)
        VALUES (:org,'parent','view','daily_note',CAST(:note AS text),'ok')"""), key)
    c.execute(text("""INSERT INTO daily_note_sent_versions(org_id,note_id,version,content,sent_at)
        VALUES (:org,:note,1,CAST(:content AS jsonb),now())"""), dict(key, content=json.dumps({"text": PRIVATE})))
    for table in TABLES - {"daily_note_sent_versions"}:
        assert PRIVATE not in str(c.execute(text(f"SELECT * FROM {table}")).all())


def test_withdrawn_then_org_delete(seeded_db):
    with seeded_db.begin() as c:
        key = dict(org=seed.ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER)
        key["child"] = c.scalar(text("""INSERT INTO children(org_id,classroom_id,display_name,withdrawn_at)
            VALUES (:org,:room,'[TEST] 퇴소',now()-interval '366 days') RETURNING id"""), key)
        key["input"] = c.scalar(text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
            VALUES (:org,:room,current_date,:teacher) RETURNING id"""), key)
        note = c.scalar(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date)
            VALUES (:org,:input,:child,current_date) RETURNING id"""), key)
        add_rows(c, seed.ORG, key["child"], note)
        with pytest.raises(IntegrityError), c.begin_nested():
            c.execute(text("INSERT INTO daily_note_sent_versions SELECT * FROM daily_note_sent_versions"))
        c.execute(text("""INSERT INTO ai_eval_scores(org_id,ai_run_id,feature,target_type,target_id,
            judge_model,rubric_version,score) SELECT org_id,id,'daily_note','note','1','test','1',1 FROM ai_runs"""))
        assert c.scalar(text("SELECT content FROM daily_note_sent_versions")) == {"text": PRIVATE}
        preview = purge_withdrawn.plan(c, key["child"])
        assert "access_logs" not in preview
        assert preview["ai_runs"] == preview["daily_note_sent_versions"] == 1
        assert preview["ai_eval_scores"] == 2
    assert purge_withdrawn.purge_due() == 1
    with seeded_db.begin() as c:
        for table in TABLES:
            assert c.scalar(text(f"SELECT count(*) FROM {table}")) == int(table == "access_logs")
        assert purge_org.delete_in(c, seed.ORG, [])["access_logs"] == 1
        assert not c.scalar(text("SELECT count(*) FROM access_logs"))


@pytest.mark.parametrize("mode", ["api", "worker", "custom"])
def test_retention_and_periodic_hooks(seeded_db, monkeypatch, mode):
    from app import worker

    with seeded_db.begin() as c:
        for days in (29, 31):
            c.execute(text("""INSERT INTO ai_runs(org_id,feature,role,model,outcome,created_at)
                VALUES (:org,'reply','checker','test','ok',now()-make_interval(days=>:days))"""),
                dict(org=seed.ORG, days=days))
        c.execute(text("""INSERT INTO ai_eval_scores(ai_run_id,org_id,feature,target_type,target_id,judge_model,
            rubric_version,score,created_at) SELECT id,org_id,feature,'card','1','judge','v1',1,
            now()-interval '29 days' FROM ai_runs ORDER BY created_at LIMIT 1"""))
        c.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,
            rubric_version,score,created_at) VALUES (:org,'reply','card','2','judge','v1',2,now()-interval '31 days')"""),
            dict(org=seed.ORG))
        c.execute(text("""INSERT INTO access_logs(action,resource_type,result,created_at)
            VALUES ('login','session','failed',now()-interval '731 days'),
                   ('login','session','ok',now()-interval '729 days')"""))
    if mode == "worker":
        monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
        monkeypatch.setattr(jobs, "publish", lambda *args: None)
        worker.sweep()
    else:
        if mode == "custom":
            monkeypatch.setattr(config, "settings", replace(config.settings, ai_run_retention_days=28,
                                                            access_log_retention_days=728))
        jobs.run_api_maintenance()
    with seeded_db.connect() as c:
        for table in ("ai_runs", "ai_eval_scores", "access_logs"):
            rows = c.execute(text(f"SELECT * FROM {table}")).all()
            assert len(rows) == int(mode != "custom") and PRIVATE not in str(rows)
        if mode != "custom":
            assert c.scalar(text("SELECT created_at > now()-interval '30 days' FROM ai_runs"))
            assert c.execute(text("SELECT score,ai_run_id FROM ai_eval_scores")).one() == (1, None)
            assert c.scalar(text("SELECT result FROM access_logs")) == "ok"
