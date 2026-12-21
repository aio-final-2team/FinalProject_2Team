"""[TEST] 실제 A 작성 입력만 압축하고 원문·latest·중요 돌봄을 보존해요."""
import json
import os
from pathlib import Path
from dataclasses import replace

from sqlalchemy import text

from app.core.pii_fields import pii_text

from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.memories import memories
from app.modules.orchestration.interfaces import Incident, WorkItem
from tests.integration.db.test_a_reply import start, model
from tests.integration.db.test_a_sources import ORG, PARENT, upload
from tests.integration.db.test_mt_mem_records import PRIVATE, memory


def test_old_tones_compact_only_in_a(seeded_db, caplog):
    with seeded_db.begin() as c:
        ids = [memory(c, 'tone', days=40) for _ in range(8)]
        legacy = memories.load_tones(c, seed.ORG, seed.TEACHER)
        bounded = memories.load_tones(c, seed.ORG, seed.TEACHER, prompt_limits=True)
        assert len(bounded) == 2 and len(legacy) == 8
        assert bounded[0]['content'] == PRIVATE and bounded[1]['content'].startswith('[이전 일반 대화 요약]')
        assert sum(content == PRIVATE for content in c.scalars(
            pii_text('SELECT content FROM memories WHERE id=ANY(:ids)', reads=('memories.content',)), dict(ids=ids))) == 8
    assert PRIVATE not in caplog.text


def test_old_dialogue_compacts_at_writer_without_moving_evidence_offsets(seeded_db, monkeypatch, caplog):
    from app.modules.requests import commands, redraft
    import logging
    caplog.set_level(logging.INFO)
    monkeypatch.setenv('EMBEDDING_MODEL', '')
    upload("[TEST] 행사 준비물은 물통이에요.")
    with seeded_db.begin() as c:
        rid = start(c, body='[TEST] 지난 행사 안내 '+('오래된 일반 설명 '*150))
        for i in range(6):
            commands.append_message(c, ORG, rid, seed.PARENT, '[TEST] '+str(i)+('이전 안내 '*150))
        commands.append_message(c, ORG, rid, seed.PARENT, '[TEST] 최신 정정 오후 네 시')
        commands.append_message(c, ORG, rid, seed.PARENT, '[TEST] 정정한 시각으로 안내해 주세요')
        c.execute(text("UPDATE request_messages SET created_at=now()-interval '40 days' WHERE request_id=:id"), dict(id=rid))
        c.execute(text("UPDATE requests SET risk_level='normal' WHERE id=:id"), dict(id=rid))
        req = commands.get_request(c, ORG, rid)
        rows = commands.messages(c, ORG, rid)
        raw, _ = redraft.conversation(c, req, input_version=rows[-1]['id'])
        event = Incident(ORG, rid, 'request', rid, rows[-1]['id'], 'inquiry', replace(PARENT, teacher_id=seed.TEACHER), '[TEST]')
    with seeded_db.connect() as c:
        sources = reply.documents(c, ORG, PARENT, 'inquiry', 'notice', '행사')
    assert sources
    seen = []
    model(monkeypatch, lambda data: seen.append(data['question']) or dict(text='',evidence=[]))
    reply.draft_answer(event, WorkItem(1, 'inquiry'), sources)
    assert seen[0].startswith('[이전 일반 대화 요약]')
    assert len(seen[0]) < 600 and seen[0].endswith('[TEST] 정정한 시각으로 안내해 주세요')
    assert 'read_messages=9' in caplog.text and 'input_chars=' in caplog.text
    assert '정정한 시각' not in caplog.text
    with seeded_db.begin() as c:
        assert redraft.conversation(c, req, input_version=rows[-1]['id'])[0] == raw
        assert len(commands.messages(c, ORG, rid)) == 9
        care = memory(c)
        assert memories.load_child_notes(c, ORG, seed.CHILD, seed.PARENT, prompt_limits=True) == [dict(kind='care_note',content=PRIVATE)]
        assert c.scalar(pii_text('SELECT content FROM memories WHERE id=:id', reads=('memories.content',)), dict(id=care)) == PRIVATE

    assert PRIVATE not in caplog.text
    if destination := os.getenv('MT_MEM_COMPACT_OUTPUT'):
        measured = dict(read_messages=len(rows), raw_chars=len(raw), before_input_chars=min(4000,len(raw)),
                        after_input_chars=len(seen[0]), stored_raw_unchanged=True, important_care_unchanged=True)
        Path(destination).write_text(json.dumps(measured, indent=2)+'\n')
        assert PRIVATE not in Path(destination).read_text()
