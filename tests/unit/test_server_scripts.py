"""AWS 관리 권한으로 돌리는 스크립트(기종 바꾸기, 새 서버로 되살리기)가 위험한 때에 멈추는지 확인해요. AWS는 부르지 않아요."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


def fakes(tmp_path, **bodies):
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, body in bodies.items():
        (folder / name).write_text(f"#!/bin/bash\n{body}\n")
        (folder / name).chmod(0o755)
    return dict(os.environ, PATH=f"{folder}:{os.environ['PATH']}", T=str(tmp_path))


@pytest.mark.parametrize("deploying", [True, False])
def test_resize_waits_for_a_deploy_and_keeps_new_ones_out_until_the_server_is_off(tmp_path, deploying):
    server = tmp_path / "yuchion/infra/team-server"
    server.mkdir(parents=True)
    shutil.copy(ROOT / "infra/team-server/lock.sh", server)
    (server / ".env.server").touch()
    (server / "new.env").write_text("SERVER_API_PORT=18000\n")
    (server / "compose.sh").write_text("#!/bin/bash\n")
    (server / "compose.sh").chmod(0o755)
    env = fakes(tmp_path, ssh='[[ $1 == -o ]] && exit; HOME=$T bash -c "$2"', sudo="exit 0", curl="exit 0", sleep="exec /bin/sleep 3", rm="exit 0",
                aws='''echo "$2" >> "$T/calls"
[[ $2 == stop-instances ]] && { flock -n "$T/yuchion" true && echo open || echo locked; } >> "$T/calls"
[[ $2 == describe-instance-type-offerings ]] && echo m7i.xlarge; exit 0''')
    folder = os.open(tmp_path / "yuchion", os.O_RDONLY)
    if deploying:
        fcntl.flock(folder, fcntl.LOCK_EX)
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/resize.sh"), "server", "i-base", "i-gpu", "off", "new.env", "m7i.xlarge"],
                            env=dict(env, LOCK_WAIT="0" if deploying else "10"), capture_output=True, text=True, timeout=60, check=False)
    os.close(folder)
    calls = (tmp_path / "calls").read_text().splitlines()
    if deploying:
        assert result.returncode == 1 and "안 끝나서" in result.stderr and "stop-instances" not in calls
    else:
        assert result.returncode == 0 and calls[calls.index("stop-instances") + 1] == "locked", result.stderr


@pytest.mark.parametrize("state,now,given,starts", [
    ("stopped", "sg-1", "", True),
    ("stopping", "sg-1", "", False),
    ("stopping", "sg-1", "sg-1", False),          # 아직 원래 보안그룹이라 막히지 않았어요
    ("stopping", "sg-block", "sg-1 sg-2", True),
    ("running", "sg-block", "sg-1", False),
])
def test_new_server_starts_only_after_the_old_one_is_off_or_shut_away(tmp_path, state, now, given, starts):
    old = {"InstanceType": "m7i.xlarge", "SubnetId": "subnet-1", "KeyName": "key", "SecurityGroups": [{"GroupId": now}]}
    env = fakes(tmp_path, aws=f'''echo "$*" >> "$T/calls"
case "$*" in
*State.Name*) echo {state} ;; *SecurityGroups*) echo {now} ;; *register-image*--name*) echo ami-1 ;; *run-instances*) echo i-new ;;
*"--output json"*) echo '{json.dumps(old)}' ;; esac''')
    result = subprocess.run(["bash", str(ROOT / "infra/recovery/new-server.sh"), "i-old", "snap-1"], env=dict(env, SECURITY_GROUPS=given),
                            capture_output=True, text=True, timeout=30, check=False)
    calls = (tmp_path / "calls").read_text()
    assert (result.returncode == 0) == ("run-instances" in calls) == starts, result.stderr
    if starts:
        groups = json.loads(calls.split("--cli-input-json ")[1].split(" --user-data")[0])["SecurityGroupIds"]
        assert groups == (given.split() or [now])                       # 새 서버는 원래 보안그룹으로 떠요
        # 옛 주소를 보는 추가 서버를 켜지 않아요. 한 명령에 둘을 적으면 하나가 없는 서버에서 둘 다 안 꺼져요.
        assert all(f"--no-block, {unit}]" in calls for unit in ("yuchion-node-switch", "yuchion-gpu-switch"))
        assert calls.index("run-instances") < calls.index("ec2 deregister-image --image-id ami-1")
