"""운영 추적의 명시적 허용과 실제 SDK 입출력 숨김을 외부 전송 없이 검증한다."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("app_env", ["prod", "production"])
@pytest.mark.parametrize("switch", [None, "", "off", "true", "typo", "on", " ON "])
def test_production_switch_controls_sdk_and_graph_with_hidden_inputs_outputs(app_env, switch):
    code = '''
import os
import socket
from typing import TypedDict
from langsmith import Client, run_trees, traceable, utils

def reject_network(*args, **kwargs):
    raise AssertionError('external network forbidden')
socket.socket.connect = reject_network
# 시작 전 SDK 환경 캐시와 숨김을 끈 기본 client가 있어도 새 정책이 적용된다.
utils.get_env_var('HIDE_INPUTS')
run_trees.configure(client=Client(auto_batch_tracing=False, hide_inputs=False, hide_outputs=False))
import app
from agents import llm
from agents.tracing_privacy import protect_tracing
from langgraph.graph import StateGraph

enabled = os.environ['EXPECTED_ENABLED'] == '1'
assert protect_tracing() is enabled
assert llm.tracing_on() is enabled
assert utils.tracing_is_enabled() is enabled
for prefix in ('LANGSMITH', 'LANGCHAIN'):
    for field in ('HIDE_INPUTS', 'HIDE_OUTPUTS'):
        assert os.environ[prefix + '_' + field] == 'true'
client = run_trees.get_cached_client()
assert client._hide_run_inputs({'private': 'input-marker'}) == {}
assert client._hide_run_outputs({'private': 'output-marker'}) == {}
records = []
# SDK가 숨김을 적용한 뒤의 실제 전송 경계만 대역으로 바꾼다.
Client._create_run = lambda self, data, **kw: records.append(data)
Client._update_run = lambda self, data, **kw: records.append(data)
@traceable
def succeed(value):
    return 'output-marker'
@traceable
def fail(value):
    raise ValueError('error-marker')
assert succeed('input-marker') == 'output-marker'
class State(TypedDict):
    value: str
builder = StateGraph(State)
builder.add_node('fail', lambda state: fail(state['value']))
builder.set_entry_point('fail')
try:
    builder.compile().invoke({'value': 'input-marker'}, config={'metadata': {'secret': 'metadata-marker'}})
except ValueError:
    pass
else:
    raise AssertionError('expected error')
assert bool(records) is enabled
if enabled:
    assert any('inputs' in record for record in records)
    assert any('outputs' in record for record in records)
    assert all(record.get('inputs') in (None, {}) and record.get('outputs') in (None, {}) for record in records)
    assert any('error-marker' in str(record.get('error', '')) for record in records)
    assert any(record.get('extra', {}).get('metadata', {}).get('secret') == 'metadata-marker' for record in records)
print('[TEST] sdk_graph_policy=PASS external_calls=0')
'''
    enabled = switch is not None and switch.strip().lower() == "on"
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("LANGSMITH_", "LANGCHAIN_"))}
    env.update(APP_ENV=app_env, PYTHONPATH="apps/api:.", EXPECTED_ENABLED=str(int(enabled)),
               LANGSMITH_TRACING="false" if enabled else "true", LANGSMITH_API_KEY="test-only-key",
               LANGCHAIN_TRACING_V2="true", LANGSMITH_HIDE_INPUTS="false", LANGSMITH_HIDE_OUTPUTS="false",
               LANGCHAIN_HIDE_INPUTS="false", LANGCHAIN_HIDE_OUTPUTS="false")
    if switch is not None:
        env["LANGSMITH_PRODUCTION_TRACING"] = switch
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    assert "sdk_graph_policy=PASS" in result.stdout
    warning = "PII_TRACING_ENABLED" if enabled else "PII_TRACING_DISABLED"
    assert result.stderr.count(warning) == 1
    if enabled:
        assert "예외 원문·metadata가 외부 LangSmith로 전송될 수 있어요" in result.stderr
    assert all(marker not in result.stderr for marker in ("input-marker", "output-marker", "error-marker", "metadata-marker"))


@pytest.mark.parametrize("server", [False, True])
@pytest.mark.parametrize("switch", [None, "on"])
def test_compose_passes_production_switch_to_api_and_worker_only(server, switch):
    args = ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml"]
    if server:
        args += ["-f", "infra/team-server/compose.server.yaml"]
    env = {key: value for key, value in os.environ.items() if key != "LANGSMITH_PRODUCTION_TRACING"}
    env.update(JWT_SECRET="test-only-" * 5, CORS_ORIGINS="http://localhost",
               POSTGRES_PASSWORD="test-only", VITE_API_BASE_URL="http://localhost")
    if switch is not None:
        env["LANGSMITH_PRODUCTION_TRACING"] = switch
    result = subprocess.run(args + ["--profile", "worker", "config", "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    services = json.loads(result.stdout)["services"]
    for service in ("api", "worker"):
        assert services[service]["environment"]["LANGSMITH_PRODUCTION_TRACING"] == (switch or "off")
    assert "LANGSMITH_PRODUCTION_TRACING" not in services["beat"]["environment"]
