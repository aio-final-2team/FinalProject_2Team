#!/usr/bin/env bash
# 기본 서버의 기종과 환경 파일을 한 번에 바꿔요. AWS 관리 권한이 있는 컴퓨터에서 실행하고, 몇 분 동안 서비스가 끊겨요.
#   resize.sh <SSH 대상> <기본 서버 ID> <GPU 서버 ID,…> <on|off> <서버에 둔 환경 파일> <기종…>
# on이면 GPU 서버를 켜고 끄기를 다시 시작하고, off면 멈추고 GPU 서버도 꺼요. 기종은 앞에서부터 자리가 있는 것을 써요.
# 되돌리기 예: resize.sh team-server i-기본 i-GPU off .env.server.8core c7i.2xlarge m7i.2xlarge c6i.2xlarge
set -Eeuo pipefail
(( $# >= 6 )) && [[ $4 == on || $4 == off ]] || { sed -n '2,5p' "$0" >&2; exit 2; }
target=$1 id=$2 gpu=$3 switch=$4 env_name=$5
shift 5
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER=""
dir='cd ~/yuchion/infra/team-server'
zone=$(aws ec2 describe-instances --instance-ids "$id" --query 'Reservations[0].Instances[0].Placement.AvailabilityZone' --output text)
for type in "$@"; do # 끄기 전에 이 서버가 있는 자리(가용 영역)에서 띄울 수 있는 기종인지부터 봐요
    aws ec2 describe-instance-type-offerings --location-type availability-zone \
        --filters "Name=location,Values=$zone" "Name=instance-type,Values=$type" --query 'InstanceTypeOfferings[0].InstanceType' --output text | grep -qx "$type" ||
        { echo "$zone에 없는 기종이에요: $type" >&2; exit 1; }
done
# shellcheck disable=SC2029
ssh "$target" "set -e; cd ~/yuchion; . infra/team-server/lock.sh; $dir; test -s '$env_name'; [ -e .env.server.before-resize ] || cp -p .env.server .env.server.before-resize
    sudo systemctl disable --now yuchion-gpu-switch || true; rm -f /srv/yuchion-gpu/ready
    setsid sleep 600 >/dev/null 2>&1 </dev/null &" # 서버가 꺼질 때까지 잠금을 쥐고 있어서 그사이 배포가 시작되지 않아요
aws ec2 stop-instances --instance-ids "$id" ${gpu//,/ } --query 'StoppingInstances[].[InstanceId,CurrentState.Name]' --output text
aws ec2 wait instance-stopped --instance-ids "$id" # GPU 서버는 다 꺼지는 데 6분쯤 걸려서 기다리지 않아요
ok='' tries=0
for type in "$@"; do
    if aws ec2 modify-instance-attribute --instance-id "$id" --instance-type "Value=$type" &&
        aws ec2 start-instances --instance-ids "$id" --query 'StartingInstances[0].CurrentState.Name' --output text; then ok=$type; break; fi
    echo "$type 로 켜지 못해 다음 기종으로 해 봐요" >&2
done
[[ -n $ok ]] || { echo "어느 기종도 못 켰어요. 기종을 바꿔 다시 실행해 주세요" >&2; exit 1; }
aws ec2 wait instance-running --instance-ids "$id"
until ssh -o ConnectTimeout=5 "$target" true 2>/dev/null; do
    ((++tries < 60)) || { echo "서버는 켰는데 접속이 안 돼요: $target" >&2; exit 1; }
    sleep 5
done
# shellcheck disable=SC2029
ssh "$target" "set -e; cd ~/yuchion; . infra/team-server/lock.sh; $dir; cp -p '$env_name' .env.server; cd ~/yuchion
    infra/team-server/compose.sh up -d --no-build
    if [ $switch = on ]; then infra/gpu-worker/share.sh publish; sudo systemctl enable --now yuchion-gpu-switch; fi
    port=\$(sed -n 's/^SERVER_API_PORT=//p' infra/team-server/.env.server); url=http://127.0.0.1:\${port:-18000}/health
    for i in \$(seq 60); do curl -fsS -m 5 -o /dev/null \$url 2>/dev/null && exit; sleep 5; done; echo 'API가 5분 안에 안 떴어요' >&2; exit 1"
echo "$ok 로 바꿨어요. GPU 켜고 끄기: $switch"
