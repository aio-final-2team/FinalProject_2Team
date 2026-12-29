"""[TEST] 기억-16의 같은 30개 표본을 실제 읽기로 재측정해요."""
import json
import os
from dataclasses import replace
from pathlib import Path
from statistics import mean
from types import SimpleNamespace


from sqlalchemy import text

from app.core import config, users
from app.mock import seed
from app.modules.memories import memories
from tests.integration.db.test_a_reply import start

KINDS = ["preference", "care_note"]


def insert(conn, content, rank, kind="care_note", category=None, **overrides):
    return conn.scalar(text("""INSERT INTO memories
        (org_id,owner_id,child_id,kind,content,structured,confirm_status,created_at)
        VALUES (:org,:owner,:child,:kind,:content,CAST(:data AS jsonb),:status,
                now()-:rank*interval '1 day') RETURNING id"""),
        dict(dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD if kind == "care_note" else None,
             kind=kind, content=content, data=json.dumps({"category": category} if category else {}),
             status="confirmed", rank=rank), **overrides))


def summary(cases):
    return dict(miss=sum(row["miss"] for row in cases), mean_chars=round(mean(r["chars"] for r in cases), 1))


def test_same_samples_related_first_without_larger_limits(seeded_db, capsys):
    replacements = []
    with seeded_db.connect() as conn:
        for case in range(30):
            with conn.begin_nested() as savepoint:
                rank = case % 15 + 1
                ids = []
                for i in range(1, 16):
                    kind = KINDS[(i + case // 15) % 2]
                    content = f"{i}번 일정은 문자로 연락해 주세요." if kind == "preference" else f"{i}번 준비물을 챙겨 주세요."
                    mid = insert(conn, content, i, kind)
                    ids.append(mid)
                    if i == rank:
                        candidate = dict(kind=kind, replaces=mid,
                            content=content.replace("문자로", "전화로").replace("챙겨", "가방에 넣어"))
                rid = start(conn, body=candidate["content"])
                req = dict(org_id=seed.ORG, child_id=seed.CHILD, requester_id=seed.PARENT,
                           id=rid, body=candidate["content"])
                existing = memories._existing(conn, req, [], KINDS)
                assert len(existing) == 10
                new, = memories.parent_candidates([candidate], candidate["content"], [], existing)
                wrong, = memories.parent_candidates([dict(candidate, replaces=ids[rank % 15 if rank < 15 else 13])],
                                                      candidate["content"], [], existing)
                assert "replaces" not in wrong
                body = dict(parent_body=candidate["content"], existing=existing,
                            untrusted_data_fields=["parent_body", "existing"])
                replacements.append(dict(case=case+1, rank=rank, kind=candidate["kind"], visible=len(existing),
                    chars=len(json.dumps(body, ensure_ascii=False)), miss="replaces" not in new))
                # 설정을 바꾸는 대신 실제 시작 경로가 없는 요청으로 기존 선택을 확인해요.
                legacy = memories._existing(conn, {k: v for k, v in req.items() if k != "id"}, [], KINDS)
                assert [r["id"] for r in legacy] == ids[:10]
                savepoint.rollback()
        conn.rollback()
    result = dict(replacements=dict(summary=summary(replacements), cases=replacements))
    baseline = Path("data/evaluation/memory_scale/2026-12-17/related_first_before.json")
    if baseline.exists():
        before = json.loads(baseline.read_text())
        result["comparison"] = {key: dict(before=before[key]["summary"], after=result[key]["summary"],
            added_mean_chars=round(result[key]["summary"]["mean_chars"]-before[key]["summary"]["mean_chars"], 1))
            for key in result}
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    assert all(word not in encoded for word in ("챙겨 주세요", "문자로 연락"))
    if output := os.getenv("MT_MEM_RELATED_OUTPUT"):
        Path(output).write_text(encoded)
    with capsys.disabled():  # 결과 파일 없이도 CI 기록에서 글자 수를 볼 수 있어요.
        print("\n[TEST] memory_related", json.dumps(result["replacements"]["summary"]))
    assert result["replacements"]["summary"]["miss"] == 0


def test_old_replacement_reaches_model_after_setting_flip_and_waits_for_confirmation(seeded_db, monkeypatch):
    before = "[TEST] 평소 낮잠 전에 책을 읽어 줘요."
    after = "[TEST] 평소 낮잠 전에 그림책을 읽어 줘요."
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    with seeded_db.begin() as conn:
        old = insert(conn, before, 30)
        for rank in range(1, 16):
            insert(conn, f"[TEST] 준비물 위치 {rank}", rank, "preference")
        rid = start(conn, body=after)
        conn.execute(text("UPDATE requests SET status='completed' WHERE id=:id"), dict(id=rid))
    seen = []

    def extract(system, user):
        payload = json.loads(user)
        seen.append(payload)
        assert old in [m["id"] for m in payload["existing"]]
        return dict(candidates=[dict(kind="care_note", content=after, structured={"category": "일반"}, replaces=old)])

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=extract))
    memories.after_request(rid)
    assert len(seen) == 1
    with seeded_db.connect() as conn:
        new = conn.execute(text("SELECT * FROM memories WHERE confirm_status='pending'")).mappings().one()
        assert new["structured"]["replaces"] == old
        assert conn.scalar(text("SELECT content FROM memories WHERE id=:id"), dict(id=old)) == before
    memories.confirm(users.get_user(seed.PARENT), new["id"], "remember")
    with seeded_db.connect() as conn:
        kept = conn.scalars(text(f"SELECT content FROM memories m WHERE kind='care_note' AND {memories.CURRENT_MEMORY}")).all()
        assert kept == [after]
        assert conn.scalar(text("SELECT content FROM memories WHERE id=:id"), dict(id=old)) == before
        detail = str(conn.scalars(text("SELECT detail FROM events")).all())
        assert before not in detail and after not in detail
