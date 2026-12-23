#!/usr/bin/env bash
# 이 서버가 켜진 지 정한 시간이 지나면 스스로 꺼지게 해요. 켤 때마다 처음부터 세요. GPU 서버와 추가 서버 안에서 한 번만 실행해요.
#   sudo infra/aws/max-on.sh 4h     켜진 지 4시간이면 꺼요. 시간을 바꾸려면 새 값으로 다시 실행해요
#   sudo infra/aws/max-on.sh off    없애요
# 스위치(switch.sh)와 일꾼의 스스로 끄기가 둘 다 고장 났을 때 요금이 계속 나가는 것을 막아요. 기본 서버에서는 실행하지 않아요.
set -Eeuo pipefail
limit=${1:?4h처럼 시간을 적어 주세요. 없애려면 off} unit=yuchion-max-on dir=/etc/systemd/system
if [[ $limit == off ]]; then
    systemctl disable --now $unit.timer
    rm -f $dir/$unit.timer $dir/$unit.service
    systemctl daemon-reload
    exit
fi
systemd-analyze timespan "$limit" >/dev/null
if [[ -d /srv/yuchion-gpu || -d /srv/yuchion-node ]]; then
    echo "여기는 기본 서버예요. 꺼지면 서비스가 멈추니 넣지 않아요." >&2
    exit 1
fi
# poweroff는 yuchion-gpu-worker·yuchion-node의 ExecStop을 거쳐서, 하던 일을 마치고 꺼져요.
cat > $dir/$unit.service <<'UNIT'
[Unit]
Description=Yuchion power off after the time limit
[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl poweroff
UNIT
cat > $dir/$unit.timer <<UNIT
[Unit]
Description=Yuchion time limit since boot
[Timer]
OnBootSec=$limit
AccuracySec=5s
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable $unit.timer
systemctl restart $unit.timer
# head는 두 줄만 받고 먼저 닫아서, 타이머를 잘 걸고도 실패(141)로 끝날 때가 있어요. sed는 끝까지 읽어요.
systemctl list-timers $unit.timer --no-pager | sed -n 1,2p
