"""[TEST] 기억-4·기억-16의 같은 30개 표본을 실제 읽기와 작성 입력으로 재측정해요."""
import json
import os
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

import pytest

from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from agents.graphs import daily_note
from app.core import ai_runs, config, users
from app.core.constants import CARE_NOTE_CATEGORIES
from app.mock import seed
from app.modules.daily_notes import runner
from app.modules.memories import memories
from tests.integration.db.test_a_reply import start
from tests.integration.db.test_mt_mem_scale import note_entry

# 관리자 표본 기억-4/measure.py의 순서·문장·개수 그대로예요.
TOPICS = ["색종이", "그림책", "크레파스", "손수건", "여벌옷", "물통", "간식통", "실내화", "모자", "우산",
          "수건", "칫솔", "스케치북", "앞치마", "가방"]
KINDS = ["preference", "care_note"]


def insert(conn, content, rank, kind="care_note", category=None, **overrides):
    return conn.scalar(pii_json("""INSERT INTO memories
        (org_id,owner_id,child_id,kind,content,structured,confirm_status,created_at)
        VALUES (:org,:owner,:child,:kind,:content,CAST(:data AS jsonb),:status,
                now()-:rank*interval '1 day') RETURNING id""", writes={'content': 'memories.content', 'data': 'memories.structured'}),
        dict(dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD if kind == "care_note" else None,
             kind=kind, content=content, data=json.dumps({"category": category} if category else {}),
             status="confirmed", rank=rank), **overrides))


class Capture:
    def json(self, system, user):
        self.notes = json.loads(user)["care_notes"]
        self.chars = len(user)
        return dict(child="", requests=[])


def summary(cases):
    return dict(miss=sum(row["miss"] for row in cases), mean_chars=round(mean(r["chars"] for r in cases), 1))


def test_same_samples_related_first_without_larger_limits(seeded_db):
    observations, replacements = [], []
    with seeded_db.connect() as conn:
        for case in range(30):
            with conn.begin_nested() as savepoint:
                rank = case % 15 + 1
                normal = [f"{name} 보관 위치를 확인해 주세요." for name in TOPICS]
                for i, content in enumerate(normal, 1):
                    insert(conn, content, i)
                count = (0, 1, 2, 4, 8, 12)[case // 5]
                for n in range(count):
                    insert(conn, f"돌봄 확인 항목 {n+1}을 살펴 주세요.", 20+n,
                           category=CARE_NOTE_CATEGORIES[n % 4])
                entry = note_entry()
                entry.update(activities="[TEST] 소지품을 정리했어요.",
                             child_memos=[dict(child_id=str(seed.CHILD), memo=f"{TOPICS[rank-1]} 정리를 도왔어요.")])
                payload = runner._payload(conn, entry)
                child = next(c for c in payload["children"] if c["child_id"] == str(seed.CHILD))
                selected = child["care_notes"]
                assert conn.scalar(text("SELECT count(*) FROM memories")) == 15 + count
                assert Counter(n.get("category") for n in selected)[None] == 5
                assert all(v <= 2 for k, v in Counter(n.get("category") for n in selected).items() if k)
                for repeat in (1, 2, 3):
                    capture = Capture()
                    daily_note.write(capture, dict(note_date="2026-12-17", activities=entry["activities"]),
                                     dict(child, display_name=f"가상{case+1}"), [])
                    observations.append(dict(case=case+1, repeat=repeat, rank=rank, classified_input=count,
                        classified_sent=sum("category" in n for n in capture.notes), chars=capture.chars,
                        miss=normal[rank-1] not in [n["content"] for n in capture.notes]))
                # 같은 관찰을 넘겨도 legacy 선택·순서는 예전 그대로예요.
                entry.pop("target")
                legacy = runner._payload(conn, entry)
                old = next(c for c in legacy["children"] if c["child_id"] == str(seed.CHILD))["care_notes"]
                assert [n["content"] for n in old if "category" not in n] == normal[:5]
                assert sum("category" in n for n in old) == count
                savepoint.rollback()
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
    result = dict(observations=dict(summary=summary(observations), cases=observations),
                  replacements=dict(summary=summary(replacements), cases=replacements))
    baseline = Path("data/evaluation/memory_scale/2026-12-17/related_first_before.json")
    if baseline.exists():
        before = json.loads(baseline.read_text())
        result["comparison"] = {key: dict(before=before[key]["summary"], after=result[key]["summary"],
            added_mean_chars=round(result[key]["summary"]["mean_chars"]-before[key]["summary"]["mean_chars"], 1))
            for key in ("observations", "replacements")}
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    assert all(word not in encoded for word in TOPICS + ["챙겨 주세요", "문자로 연락"])
    if output := os.getenv("MT_MEM_RELATED_OUTPUT"):
        Path(output).write_text(encoded)
    assert result["observations"]["summary"]["miss"] == 0
    assert result["replacements"]["summary"]["miss"] == 0


@pytest.mark.parametrize("level", ["basic", "debug"])
def test_related_selection_records_only_visible_selected_ids(seeded_db, monkeypatch, caplog, level):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=level))
    body = "[TEST] 우산 보관 위치를 확인해 주세요."
    with seeded_db.begin() as conn:
        old = insert(conn, body, 30)
        for rank in range(1, 8):
            insert(conn, f"[TEST] 일반 메모 {rank}", rank)
        insert(conn, body, 0, status="pending")
        gone = insert(conn, body, 0)
        conn.execute(text("UPDATE memories SET deleted_at=now() WHERE id=:id"), dict(id=gone))
        superseded = insert(conn, body, 0)
        conn.execute(pii_json("UPDATE memories SET structured=CAST(:structured AS jsonb) WHERE id=:id", writes={'structured': 'memories.structured'}),
                     dict(structured={'superseded_by': old}, id=superseded))
        insert(conn, body, 0, child=seed.CHILD_OTHER)
    with ai_runs.ai_run("daily_note", "writer", org_id=seed.ORG, child_id=seed.CHILD):
        with seeded_db.begin() as conn:
            selected = memories.load_child_notes(conn, seed.ORG, seed.CHILD, seed.TEACHER,
                                                 prompt_limits=True, query="우산 정리를 도왔어요.")
            assert selected[0]["content"] == body
            assert not memories.load_child_notes(conn, seed.ORG, seed.CHILD, seed.PARENT_OTHER,
                                                 prompt_limits=True, query="우산")
        ai_runs.record(model="fake", output_text=body)
    with seeded_db.connect() as conn:
        row = dict(conn.execute(text("SELECT * FROM ai_runs")).mappings().one())
        assert old in row["memory_ids"] and len(row["memory_ids"]) == 5
        assert body not in str(row) + caplog.text + str(conn.scalars(text("SELECT detail FROM events")).all())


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
        return dict(candidates=[dict(kind="care_note", content=after, replaces=old)])

    monkeypatch.setattr(memories, "OpenAIModel", lambda role: SimpleNamespace(json=extract))
    memories.after_request(rid)
    assert len(seen) == 1
    with seeded_db.connect() as conn:
        new = conn.execute(pii_json("SELECT * FROM memories WHERE confirm_status='pending'", reads=('memories.content', 'memories.structured'))).mappings().one()
        assert new["structured"]["replaces"] == old
        assert conn.scalar(pii_text("SELECT content FROM memories WHERE id=:id", reads=('memories.content',)), dict(id=old)) == before
    memories.confirm(users.get_user(seed.PARENT), new["id"], "remember")
    with seeded_db.connect() as conn:
        selected = memories.load_child_notes(conn, seed.ORG, seed.CHILD, seed.PARENT,
                                             query="평소 낮잠", prompt_limits=True)
        assert [r["content"] for r in selected] == [after]
        assert conn.scalar(pii_text("SELECT content FROM memories WHERE id=:id", reads=('memories.content',)), dict(id=old)) == before
        detail = str(conn.scalars(text("SELECT detail FROM events")).all())
        assert before not in detail and after not in detail
