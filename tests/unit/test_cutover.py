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


def fakes(folder, **scripts):
    for name, body in scripts.items():
        (folder / name).write_text(f"#!/bin/bash\n{body}\n")
        (folder / name).chmod(0o755)


@pytest.mark.parametrize("broken", ["src detach", "src drain", "dst catchup"])
def test_old_server_is_revived_when_stopping_its_workers_fails(tmp_path, broken):
    """요청을 붙잡기 전에 어긋나면 화면은 그대로라 눈에 안 띄어요. 그래도 옛 일꾼을 다시 켜는 일(abort)이 꼭 나가야 해요."""
    (tmp_path / "cutover.env").write_text(FILLED)
    (tmp_path / "cutover.env.state").mkdir()
    (tmp_path / "cutover.env.state/vars").write_text("SRC=i-1 DST=i-2 GEN=1 EIP=192.0.2.1 ALLOC=eipalloc-1\n")
    fakes(tmp_path,
          aws='[[ "$*" == *PublicIpAddress* ]] && echo 192.0.2.1 || echo 10.0.0.1',
          curl="echo -n 200", sleep="exit 0",
          ssh="""host=$4; shift 4
case "$*" in
*169.254*) [ $host = src ] && echo i-1 || echo i-2; exit ;;
*state_src*) echo "sha=a two=off dirty=0 lsn=0/1 api=status:ok rooms=0 deploy=0 gate=closed"; exit ;;
*state_dst*) echo "sha=a two=off wal=1 lag=0 redis=up api=status:ok web=200 meet=200 read=done share=ok disk=50"; exit ;;
esac
job="$host ${*##*cut_remote.sh }"; job=${job% }; echo "$job" >> "$T/jobs"
[ "$job" != "$BROKEN" ]""")
    result = subprocess.run([str(CUTOVER / "cutover.sh"), "switch", str(tmp_path / "cutover.env")], capture_output=True, text=True, timeout=60, check=False,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), BROKEN=broken))
    jobs = (tmp_path / "jobs").read_text().splitlines()
    assert result.returncode == 1 and "일꾼도 켜졌어요" in result.stdout, result.stdout + result.stderr
    assert broken in jobs and jobs[-1] == "src abort" and "src hold" not in jobs


@pytest.mark.parametrize("job", ["abort", "cancel"])
def test_workers_and_switches_come_back_on_the_old_server(tmp_path, job):
    app = tmp_path / "yuchion"
    for folder in ("infra/team-server", "infra/gpu-worker"):
        (app / folder).mkdir(parents=True)
    (app / "infra/team-server/.env.server").write_text("COMPOSE_PROJECT_NAME=test\nPOSTGRES_USER=u\nPOSTGRES_DB=d\n")
    (tmp_path / "cutover.vars").write_text("ME=10.0.0.1 PEER=10.0.0.2 ROLE=src SHA=a AT=b DISK=aws EIP=192.0.2.1 WEB=example.test\n")
    (tmp_path / "cutover.units").write_text("yuchion-node-switch\n")
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh/authorized_keys").touch()
    fakes(app / "infra/team-server", **{"compose.sh": 'echo "compose $*" >> "$T/calls"'})
    fakes(app / "infra/gpu-worker", **{"share.sh": 'echo "share $*" >> "$T/calls"'})
    fakes(tmp_path, hostname="echo 10.0.0.1", sleep="exit 0", curl="exit 0", docker='[[ "$*" == *adapt* ]] && echo "{}" || echo 0',
          sudo='[[ $1 == iptables && "$*" == *" -D "* ]] && exit 1; [[ $1 == systemctl ]] && echo "$*" >> "$T/calls"; exit 0')
    result = subprocess.run(["bash", str(CUTOVER / "remote.sh"), job], capture_output=True, text=True, timeout=60, check=False,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), HOME=str(tmp_path)))
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "calls").read_text().splitlines() == [
        "compose start beat worker worker-media", "share publish", "systemctl enable --now yuchion-node-switch"]
    assert not (tmp_path / "cutover.units").exists()
