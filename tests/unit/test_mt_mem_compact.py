"""[TEST] 압축은 원문 복사 없이 최신 정정과 중요 종류를 보존해요."""
from datetime import datetime, timedelta

from app.core.schedule import KST
from app.modules.memories import prompt_policy as policy


def test_extract_old_turns_without_mutating_source():
    now = datetime.now(KST)
    rows = [dict(id=i,body=f'[TEST] {i}번째 예전 안내. '+('자세한 설명 '*100), created_at=now-timedelta(days=40))
            for i in range(10)]
    rows[-2]['body'] = '[TEST] 최신 정정은 오후 4시예요.'
    rows[-1]['body'] = '[TEST] 정정한 시각으로 안내해 주세요.'
    body = '\n'.join(r['body'] for r in rows)
    req = dict(type='inquiry', risk_level='normal', body=body, _memory_dialogue=rows)
    compact = policy.dialogue(req, body)
    assert compact.startswith('[이전 일반 대화 요약]')
    assert '\n' not in compact.split('\n')[0] and len(compact) < len(body)/4
    assert compact.endswith(rows[-2]['body']+'\n'+rows[-1]['body'])
    assert req['body'] == body and len(rows) == 10
    for key,value in [('type','medication'),('type','pickup'),('risk_level','urgent'),('risk_level','uncertain')]:
        assert policy.dialogue({**req,key:value}, body) == body
    assert policy.dialogue(req, '부분 근거') == '부분 근거'
    rows[0]['created_at'] = now
    assert rows[0]['body'] in policy.dialogue(req, body)


def test_old_tones_fold_but_latest_and_source_survive():
    now = datetime.now(KST)
    rows = [dict(id=i, kind='tone', content='[TEST] '+str(i)+('표현 '*30), created_at=now-timedelta(days=40))
            for i in range(8)]
    result = policy.tones(rows, True)
    assert result[0] == rows[0] and len(result) == 2
    assert len(result[-1]['content']) < sum(len(r['content']) for r in rows[1:])
    assert policy.tones(rows, False) is rows
    assert policy.PRESERVE_KINDS >= {'care_note','preference','rule'}
    assert all(r['content'].startswith('[TEST]') for r in rows)
    short = [dict(r,content='[TEST]') for r in rows[:2]]
    assert policy.tones(short, True) == short


def test_record_context_preparation_failure_keeps_original_operation(monkeypatch, caplog):
    from dataclasses import replace
    from app.core import config, db
    from app.modules.memories.records import draft_run
    monkeypatch.setattr(config, 'settings', replace(config.settings, data_backend='db'))
    monkeypatch.setattr(db, 'transaction', lambda: (_ for _ in ()).throw(RuntimeError('[TEST] 비공개 원문')))
    operation = draft_run('reply','request')(lambda rid: '[TEST] done')
    assert operation('test-id') == '[TEST] done'
    assert 'RuntimeError' in caplog.text and '비공개 원문' not in caplog.text


def test_agent_hook_supports_standalone_and_exposes_broken_api_imports(monkeypatch):
    import builtins
    import pytest
    from agents.memory.usage import note_child
    original = builtins.__import__
    operation = note_child(lambda: '[TEST] standalone')
    for missing in ('app', 'app.broken'):
        def import_module(name, *args, **kwargs):
            if name == 'app.modules.memories.records':
                raise ModuleNotFoundError(name=missing)
            return original(name, *args, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(builtins, '__import__', import_module)
            if missing == 'app':
                assert operation() == '[TEST] standalone'
            else:
                with pytest.raises(ModuleNotFoundError):
                    operation()


def test_search_binding_uses_the_text_that_reaches_the_card(monkeypatch):
    import json
    from dataclasses import replace
    from app.core import config, db, log_policy
    from app.core.pii_fields import read_event_detail
    from contextlib import contextmanager
    from app.modules.memories import records
    monkeypatch.setattr(config, 'settings', replace(config.settings, data_backend='db'))
    saved = []
    class Connection:
        def scalar(self, sql, params):
            return {}  # SQL 반환 codec이 복원한 기존 빈 상세예요.
        def execute(self, sql, params=None):
            if params is not None:
                saved.append(params)
    @contextmanager
    def transaction():
        yield Connection()
    monkeypatch.setattr(db, 'transaction', transaction)
    token = records._search.set((1, True))
    try:
        records.bind_search(dict(text='대역 문장',no_evidence=True,honest_text='[TEST] 검사한 솔직한 답'))
    finally:
        records._search.reset(token)
    detail = read_event_detail(dict(detail=json.loads(saved[0]['detail']), secure_detail=saved[0]['secure_detail']))
    assert detail['draft_sha']==log_policy.fingerprint('[TEST] 검사한 솔직한 답')['sha']
    assert '[TEST] 검사한 솔직한 답' not in json.dumps(saved[0], ensure_ascii=False)


def test_shared_care_selection_keeps_default_shape_and_selected_ids():
    from app.core.memory_rules import prioritized_child_notes
    rows = [('care_note',str(i),None,i) for i in range(8)] + [('care_note','[TEST] 중요 돌봄','건강',10)]
    plain = prioritized_child_notes([r[:3] for r in rows])
    tracked = prioritized_child_notes(rows, include_ids=True)
    assert plain == [{k:v for k,v in r.items() if k!='id'} for r in tracked]
    assert [r['id'] for r in tracked] == [10,0,1,2,3,4]
