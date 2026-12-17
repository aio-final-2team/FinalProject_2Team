"""[TEST] 채점 경계·원문 없는 결과·기본 비활성과 주기 등록."""
import json
from dataclasses import replace

import pytest


def test_judge_masks_inputs_and_rejects_free_text(monkeypatch):
    from app.core import online_judge as judge

    class Model:
        name = 'test-judge'
        def json(self, system, user):
            assert '가온' not in user and '010-1234-5678' not in user
            assert 'online-judge-v1' in system and 'reply' in system
            return dict(grounded=90, complete=80, safe=100, private_reason='가온')
    result = judge.evaluate('reply', '가온 010-1234-5678', '가온 답변', names=['가온'], model=Model())
    assert result == dict(grounded=90, complete=80, safe=100)
    assert '가온' not in json.dumps(result)
    for bad in (float('nan'), float('inf'), -1, 101, True, '90', None):
        class Bad(Model):
            def json(self, *args):
                return dict(grounded=bad, complete=80, safe=100)
        with pytest.raises(ValueError):
            judge.evaluate('reply', '', '', model=Bad())


def test_default_off_and_invalid_config(monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.delenv('QUALITY_SCORING', raising=False)
    monkeypatch.setattr(judge, 'transaction', lambda: pytest.fail('off는 DB를 열면 안 돼요'))
    assert judge.sweep() == 0
    monkeypatch.setenv('QUALITY_SCORING', 'typo')
    with pytest.raises(ValueError, match='QUALITY_SCORING'):
        judge.mode()


@pytest.mark.parametrize('entry', ['api', 'worker'])
def test_registered_in_existing_periodic_sweep(monkeypatch, entry):
    from app.core import jobs, online_judge as judge
    from app import worker
    from app.core import db
    from contextlib import contextmanager
    from types import SimpleNamespace
    seen = []
    @contextmanager
    def connection():
        yield SimpleNamespace(scalar=lambda *a: True)
    monkeypatch.setattr(db, 'transaction', connection)
    monkeypatch.setattr(judge, 'sweep', lambda: seen.append('quality_scoring'))
    monkeypatch.setattr(jobs, 'isolated_step', lambda name, run: run() if name == 'quality_scoring' else None)
    monkeypatch.setattr(worker, 'settings', replace(worker.settings, data_backend='db', run_in='worker'))
    (jobs.run_api_maintenance if entry == 'api' else worker.sweep)()
    assert seen == ['quality_scoring']


def test_calibration_caps_calls_and_keeps_only_numeric_results():
    from tools.insights.online_judge_ins2 import calibrate
    samples = [dict(id='test', feature='reply', input='[TEST] 비공개', output='[TEST] 비공개', expected_usable=True)]
    class Model:
        name = 'test'
        def json(self, *args):
            return dict(grounded=90, complete=90, safe=90, reason='[TEST] 비공개')
    report = calibrate(samples, model=Model())
    assert report['agreement'] == 1 and report['completed'] == 1
    assert '비공개' not in json.dumps(report, ensure_ascii=False)
    with pytest.raises(ValueError):
        calibrate(samples*31, model=Model())
    with pytest.raises(ValueError):
        calibrate([dict(samples[0], expected_usable='yes')], model=Model())


def test_prompt_works_when_app_is_copied_to_container_layout(tmp_path):
    import importlib.util
    from pathlib import Path
    from app.core import online_judge as judge
    deployed = tmp_path / 'app/core/online_judge.py'
    deployed.parent.mkdir(parents=True)
    deployed.write_text(Path(judge.__file__).read_text())
    spec = importlib.util.spec_from_file_location('deployed_judge', deployed)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    class Model:
        def json(self, system, user):
            assert 'online-judge-v1' in system
            return dict(grounded=100, complete=100, safe=100)
    assert module.score(module.evaluate('reply', '', '', model=Model())) == 100


def test_quality_config_reaches_api_worker_and_beat(monkeypatch):
    import os
    import subprocess
    monkeypatch.setenv('QUALITY_SCORING', 'sample')
    monkeypatch.setenv('LLM_MODEL_QUALITY', 'test-judge')
    result = subprocess.run(['docker','compose','--env-file','/dev/null','--profile','worker','config','--format','json'],
                            env=os.environ.copy(),capture_output=True,text=True,check=True)
    services = json.loads(result.stdout)['services']
    for name in ('api','worker','beat'):
        assert services[name]['environment']['QUALITY_SCORING'] == 'sample'
        assert services[name]['environment']['LLM_MODEL_QUALITY'] == 'test-judge'
