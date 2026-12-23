"""기본 서버를 바꾸는 스크립트(infra/cutover)가 잘못된 설정으로는 아무것도 바꾸지 않는지 봐요. 실제로 갈아타는 것은 시험 서버에서 봤어요."""
import os
import subprocess
from pathlib import Path

import pytest

CUTOVER = Path(__file__).resolve().parents[2] / "infra/cutover"
FILLED = "OLD=i-1\nWEB=example.test\nNAME=new\nTYPE=m7i.xlarge\nSSH_KEY=/none\n"


@pytest.mark.parametrize("args,settings,code,message,asked", [
    ([], FILLED, 2, "prepare", []),                                               # 일을 안 적으면 쓰는 법을 보여 줘요
    (["prepare"], FILLED.replace("OLD=i-1", "OLD="), 1, "OLD", []),
    (["prepare"], FILLED, 1, "고정 공인 주소", ["describe-addresses"]),            # 주소를 옮길 수 없는 서버
])
def test_cutover_changes_nothing_with_wrong_settings(tmp_path, args, settings, code, message, asked):
    (tmp_path / "cutover.env").write_text(settings)
    (tmp_path / "aws").write_text('#!/bin/bash\necho "$2" >> "$T/asked"\necho None\n')
    (tmp_path / "aws").chmod(0o755)
    (tmp_path / "asked").touch()
    result = subprocess.run([str(CUTOVER / "cutover.sh"), *args, *([str(tmp_path / "cutover.env")] if args else [])], capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path)), timeout=30, check=False)
    assert result.returncode == code and message in result.stderr
    assert (tmp_path / "asked").read_text().split() == asked


def test_example_has_every_setting_the_script_reads():
    names = {line.split("=")[0] for line in (CUTOVER / "cutover.env.example").read_text().splitlines() if line and line[0] != "#"}
    assert names == {"OLD", "WEB", "NAME", "TYPE", "SSH_KEY", "AMI", "OVERLAY", "DEPLOY_TIMER"}
