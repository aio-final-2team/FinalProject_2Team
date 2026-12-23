#!/usr/bin/env bash
# 기본 서버의 디스크 스냅샷으로 새 서버를 띄워요. 서버 크기·네트워크·보안그룹·역할은 죽은 서버와 똑같이 맞춰요(README.md 2번).
#   AWS_PROFILE=… infra/recovery/new-server.sh <죽은 기본 서버 ID> [스냅샷 ID]
# 스냅샷을 안 적으면 매일 찍은 것 가운데 가장 새것을 써요. 공인 주소는 옮기지 않아요. 앱을 확인한 다음 README.md 2번의 ④에서 옮겨요.
# 옛 서버가 stopping에서 안 넘어가면 보안그룹을 막는 것으로 바꾼 뒤, 원래 보안그룹을 SECURITY_GROUPS에 적어 돌려요(README.md 2번의 ①).
set -Eeuo pipefail
(( $# == 1 || $# == 2 )) || { sed -n '2,5p' "$0" >&2; exit 2; }
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER=""
old=$1 snapshot=${2:-}
# 두 서버가 같이 돌면 글이 양쪽에 나뉘어 쌓여요. 죽은 서버가 저 혼자 살아나지 못하게 확실히 꺼진 다음에만 띄워요.
state=$(aws ec2 describe-instances --instance-ids "$old" --query 'Reservations[0].Instances[0].State.Name' --output text)
if [[ $state == stopping && -n ${SECURITY_GROUPS:-} ]]; then
    now=$(aws ec2 describe-instances --instance-ids "$old" --query 'Reservations[0].Instances[0].SecurityGroups[].GroupId' --output text)
    for group in $SECURITY_GROUPS; do
        [[ ! " ${now//$'\t'/ } " == *" $group "* ]] || { echo "옛 서버에 아직 원래 보안그룹($group)이 붙어 있어요. 먼저 막아 주세요." >&2; exit 1; }
    done
    state=stopped
fi
[[ $state == stopped ]] || { echo "아직 안 꺼졌어요($state). aws ec2 stop-instances --force --instance-ids $old 로 끄고 다시 해 주세요." >&2; exit 1; }
[[ -n $snapshot ]] || snapshot=$(aws ec2 describe-snapshots --owner-ids self --output text \
    --filters Name=tag:Name,Values="${SNAPSHOT_NAME:-yuchion-daily}" Name=status,Values=completed --query 'sort_by(Snapshots,&StartTime)[-1].SnapshotId')
[[ $snapshot == snap-* ]] || { echo "다 찍힌 스냅샷이 없어요." >&2; exit 1; }
echo "$(aws ec2 describe-snapshots --snapshot-ids "$snapshot" --query 'Snapshots[0].StartTime' --output text)에 찍은 $snapshot 으로 되살려요(UTC). 그 뒤의 글과 사진은 없어요."
name=${NAME:-yuchion-server-$(date +%m%d)}
image=$(aws ec2 register-image --name "$name-$(date +%H%M%S)" --architecture x86_64 --virtualization-type hvm --ena-support --boot-mode uefi-preferred --imds-support v2.0 \
    --root-device-name /dev/sda1 --block-device-mappings "DeviceName=/dev/sda1,Ebs={SnapshotId=$snapshot,VolumeType=gp3}" \
    --tag-specifications "ResourceType=image,Tags=[{Key=Name,Value=$name}]" --query ImageId --output text)
trap 'aws ec2 deregister-image --image-id "$image" >/dev/null' EXIT # 서버를 띄울 때만 쓰는 이미지예요. 지워도 새 서버와 스냅샷은 그대로예요
aws ec2 wait image-available --image-ids "$image"
request=$(aws ec2 describe-instances --instance-ids "$old" --query 'Reservations[0].Instances[0]' --output json | python3 -c '
import json, os, sys
old, (image, name) = json.load(sys.stdin), sys.argv[1:]
new = {key: old[key] for key in ("InstanceType", "SubnetId", "KeyName")}
new |= {"ImageId": image, "MinCount": 1, "MaxCount": 1, "SecurityGroupIds": os.getenv("SECURITY_GROUPS", "").split() or [group["GroupId"] for group in old["SecurityGroups"]],
        # 스냅샷으로 만든 디스크는 처음 읽는 자리가 느려요. AWS가 미리 채우게 해요(1GB에 $0.0041).
        "BlockDeviceMappings": [{"DeviceName": "/dev/sda1", "Ebs": {"VolumeInitializationRate": 300}}],
        "MetadataOptions": {"HttpTokens": "required", "HttpPutResponseHopLimit": 1}, "InstanceInitiatedShutdownBehavior": "stop",
        "TagSpecifications": [{"ResourceType": kind, "Tags": [{"Key": "Name", "Value": name}]} for kind in ("instance", "volume", "network-interface")]}
if "IamInstanceProfile" in old:
    new["IamInstanceProfile"] = {"Arn": old["IamInstanceProfile"]["Arn"]}
print(json.dumps(new))' "$image" "$name")
# SSH 호스트 키를 새로 만들지 않아야 공인 주소를 옮긴 뒤에도 자동 배포가 그대로 접속해요.
# 스위치는 처음 켜질 때 한 번 꺼 둬요. 그대로 뜨면 아직 옛 주소를 보는 추가 서버를 켜요. README.md 2번의 ⑤에서 다시 켜요.
data=$'#cloud-config\nssh_deletekeys: false\nbootcmd:\n'
for unit in yuchion-node-switch yuchion-gpu-switch; do data+="  - [cloud-init-per, instance, hold-$unit, systemctl, disable, --now, --no-block, $unit]"$'\n'; done
id=$(aws ec2 run-instances --cli-input-json "$request" --user-data "$data" --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --instance-ids "$id"
aws ec2 describe-instances --instance-ids "$id" --output text \
    --query 'Reservations[0].Instances[0].join(`\n`, [join(``, [`NEW_ID=`, InstanceId]), join(``, [`NEW_IP=`, PrivateIpAddress]), join(``, [`NEW_PUBLIC=`, PublicIpAddress || `없음`])])'
