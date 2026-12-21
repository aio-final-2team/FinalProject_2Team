"""설계별 뒷단이 같은 업무 이름·결과 계약·확장 도구 계약을 지키는지 봐요."""

from importlib import import_module

import pytest

from agents.compare.designs import RELEVANT
from tools.eval_compare import run, score


def _design(name):
    try:
        return import_module(f"agents.compare.design_{name}").DESIGN
    except ModuleNotFoundError as exc:
        if exc.name == f"agents.compare.design_{name}":
            pytest.skip(f"design_{name} 뒷단이 아직 없어요")
        raise


@pytest.mark.parametrize("name", ["a", "b"])
def test_own_backend_keeps_job_names_and_tool_contract(name):
    design = _design(name)
    assert set(design.routes) == set(RELEVANT)
    assert set(design.routes.values()) <= set(design.roles)
    assert callable(design.run_case)
    score.extension_scope(design)  # 확장 기능에 필요한 도구가 담당에게 있어야 해요.


def test_shared_backend_stays_default():
    assert run.load_designs() is run.load_designs("shared")
    assert set(run.load_designs()) == {"A", "B"}
