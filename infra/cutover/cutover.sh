#!/usr/bin/env bash
# 기본 서버를 끊지 않고, 옆에 띄운 새 서버로 갈아타요(DEPLOY.md 5-12). 서버가 아니라 AWS 권한과 SSH 열쇠가 있는 컴퓨터에서 돌려요.
#   infra/cutover/cutover.sh <일> <설정 파일>      설정 파일은 cutover.env.example을 저장소 밖에 복사해서 채워요
#   prepare   새 서버가 없으면 띄우고, 옛 서버를 실시간으로 따라가게 해요. 여러 번 돌려도 돼요
#   check     갈아타도 되는지 봐요(바꾸는 것 없음)
#   cancel    prepare만 하고 그만둬요. 옛 서버에 남긴 것(복제 자리·허용 줄·열쇠·보안그룹)을 치우고 새 서버를 꺼요
#   switch    check가 다 맞으면 갈아타요. 새 서버가 문을 열기 전에 어긋나면 옛 서버로 저절로 돌아가요
#   rollback  갈아탄 뒤 옛 서버로 돌아가요. 새 서버에 쌓인 글·사진까지 옛 서버로 옮긴 다음 같은 방법으로 갈아타요
#   after     갈아탄 뒤 옮길 때 쓴 규칙이 남지 않았는지 봐요(바꾸는 것 없음)
#   finish    다 괜찮으면 옮길 때 쓴 열쇠·보안그룹을 치우고 옛 서버를 꺼요(지우지는 않아요)
set -Eeuo pipefail
usage() {
    sed -n '3,10p' "$0" >&2
    exit 2
}
(($# == 2)) || usage
CMD=$1 HERE=$(cd "$(dirname "$0")" && pwd)
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER=""
set -a # 설정 파일에 AWS_PROFILE을 적어도 aws 명령이 읽게 해요
source "$2" # OLD WEB NAME TYPE SSH_KEY AMI OVERLAY DEPLOY_TIMER
set +a
: "${OLD:?}" "${WEB:?}" "${NAME:?}" "${TYPE:?}" "${SSH_KEY:?}"
ST=$(realpath "$2").state # 어디까지 했는지 적어 두는 폴더
mkdir -p "$ST"
if [ ! -f $ST/vars ]; then
    read -r EIP ALLOC < <(aws ec2 describe-addresses --filters Name=instance-id,Values=$OLD --query 'Addresses[0].[PublicIp,AllocationId]' --output text)
    [[ ${ALLOC:-} == eipalloc-* ]] || {
        echo "$OLD 에 고정 공인 주소(EIP)가 없어요. OLD를 확인해 주세요." >&2
        exit 1
    }
    printf 'SRC=%s DST= GEN=1 EIP=%s ALLOC=%s\n' $OLD $EIP $ALLOC >$ST/vars
fi
source $ST/vars
save() { printf 'SRC=%s DST=%s GEN=%s EIP=%s ALLOC=%s\n' "$SRC" "$DST" "$GEN" "$EIP" "$ALLOC" >$ST/vars; }
say() { echo "$(date +%T.%3N) $*" | tee -a $ST/log; }
attr() { aws ec2 describe-instances --instance-ids "$1" --query "Reservations[0].Instances[0].$2" --output text; }
conf() { # 공인 주소를 가진 서버(src)로 들어가고, 다른 한 대(dst)는 그 서버를 거쳐 사설 주소로 가요. 두 대의 호스트 키가 같아야만 붙어요
    SIP=$(attr $SRC PrivateIpAddress) DIP=${DST:+$(attr $DST PrivateIpAddress)}
    cat >$ST/ssh <<EOF
Host *
 User ubuntu
 IdentityFile $SSH_KEY
 IdentitiesOnly yes
 UserKnownHostsFile $ST/known
 HostKeyAlias yuchion-base
 StrictHostKeyChecking accept-new
 LogLevel ERROR
 ConnectTimeout 5
 ServerAliveInterval 3
 ControlMaster auto
 ControlPersist 300
 ControlPath $ST/c$GEN-%h
Host src
 HostName $EIP
Host dst
 HostName ${DIP:-none}
 ProxyJump src
EOF
}
R() { # 시간 제한, src|dst, 일
    local t=$1 h=$2
    shift 2
    timeout $t ssh -n -F $ST/ssh $h "bash ~/cut_remote.sh $*"
}
up() {
    for _ in $(seq 60); do
        ssh -n -F $ST/ssh $1 true 2>/dev/null && return
        sleep 2
    done
    echo "$1 접속이 안 돼요"
    return 1
}
groups() { aws ec2 describe-instances --instance-ids $1 --query 'Reservations[0].Instances[0].SecurityGroups[].GroupId' --output text; }
net() { aws ec2 describe-security-groups --filters Name=group-name,Values=$NAME-cutover --query 'SecurityGroups[0].GroupId' --output text; }
rmnet() { # 서버에서 뗀 직후에는 아직 쓰는 중이라며 안 지워져서 되풀이해요
    for _ in $(seq 15); do
        aws ec2 delete-security-group --group-id $G --query Return --output text 2>/dev/null && return
        sleep 3
    done
    say "보안그룹 $G 가 안 지워졌어요. 나중에 손으로 지워 주세요"
}

launch() { # 지금 서버의 이미지로 새 서버를 띄워요. 이미지 속 앱은 저절로 안 떠요(user-data.yaml)
    [ ! -s $ST/ami ] || AMI=$(cat $ST/ami) # 도중에 끊겼다 다시 돌려도 이미지를 또 만들지 않아요
    if [ -z "${AMI:-}" ]; then
        AMI=$(aws ec2 create-image --instance-id $SRC --no-reboot --name $NAME-$(date +%m%d%H%M) --tag-specifications "ResourceType=image,Tags=[{Key=Name,Value=$NAME}]" "ResourceType=snapshot,Tags=[{Key=Name,Value=$NAME}]" --query ImageId --output text)
        echo $AMI >$ST/ami
        say "이미지 $AMI 만드는 중이에요"
    fi
    for _ in 1 2 3; do aws ec2 wait image-available --image-ids $AMI && break; done
    T() { echo "ResourceType=$1,Tags=[{Key=Name,Value=$NAME},{Key=Project,Value=yuchion}]"; }
    run() { aws ec2 run-instances --image-id $AMI --instance-type $TYPE --count 1 --subnet-id $(attr $SRC SubnetId) --key-name $(attr $SRC KeyName) --security-group-ids $(groups $SRC) --instance-initiated-shutdown-behavior stop --metadata-options HttpTokens=required,HttpPutResponseHopLimit=1 \
        --user-data file://$HERE/user-data.yaml --tag-specifications "$(T instance)" "$(T volume)" "$(T network-interface)" --query 'Instances[0].InstanceId' --output text "$@"; }
    # 이미지로 만든 디스크를 AWS가 초당 300MiB로 미리 채워요(이미지에 든 자료 1GB마다 0.0041달러). 안 받아 주면 서버가 직접 읽어요(remote.sh follow)
    if DST=$(run --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeInitializationRate":300}}]'); then touch $ST/disk.$DST; else DST=$(run); fi
    save
    aws ec2 modify-instance-attribute --instance-id $DST --disable-api-termination
    say "새 서버 $DST"
}
disk() { # 새 서버 디스크가 다 채워졌는지 봐요. AWS는 끝난 뒤 5분까지 늦게 알려 줘요
    if [ -e $ST/disk.$DST ]; then aws ec2 describe-volume-status --volume-ids $(attr $DST 'BlockDeviceMappings[0].Ebs.VolumeId') --query 'VolumeStatuses[0].[VolumeStatus.Details[?Name==`initialization-state`]|[0].Status,InitializationStatusDetails.Progress]' --output text; else echo "$d_read"; fi
}
prepare() {
    conf
    ssh -F $ST/ssh src 'cd ~/yuchion; if grep -qE "^COMPOSE_PROFILES=.*\bapi2\b" infra/team-server/.env.server || docker ps --format "{{.Names}}" | grep -q -- "-api2-1$"; then exit 7; fi' || {
        [ $? = 7 ] && say "api2를 먼저 꺼 주세요(DEPLOY.md 5-11의 끄기). 시작하지 않았어요" || say "지금 서버에 접속이 안 돼요"
        return 1
    }
    [ -n "$DST" ] || launch
    [ "$(attr $DST State.Name)" != stopped ] || aws ec2 start-instances --instance-ids $DST --query 'StartingInstances[0].CurrentState.Name' --output text
    aws ec2 wait instance-running --instance-ids $DST
    conf
    G=$(net)
    if [ $G = None ]; then
        G=$(aws ec2 create-security-group --group-name $NAME-cutover --description "two servers during cutover" --vpc-id $(attr $SRC VpcId) --tag-specifications "ResourceType=security-group,Tags=[{Key=Name,Value=$NAME-cutover}]" --query GroupId --output text)
        aws ec2 authorize-security-group-ingress --group-id $G --protocol all --source-group $G --query Return --output text >/dev/null
    fi
    for i in $SRC $DST; do
        g=$(groups $i)
        [[ $g == *$G* ]] || aws ec2 modify-instance-attribute --instance-id $i --groups $g $G
    done
    aws ec2 modify-instance-attribute --instance-id $DST --no-source-dest-check
    up src
    up dst
    ssh -n -F $ST/ssh dst 'cloud-init status --wait' >/dev/null || true
    a=$(ssh -n -F $ST/ssh src 'cd ~/yuchion; echo "SHA=$(git rev-parse HEAD) AT=$(docker inspect -f "{{range .Config.Env}}{{println .}}{{end}}" $(sed -n s/^COMPOSE_PROJECT_NAME=//p infra/team-server/.env.server)-api-1 | sed -n s/^DEPLOYED_AT=//p)"')
    for h in src dst; do
        [ $h = src ] && m="ME=$SIP PEER=$DIP" || m="ME=$DIP PEER=$SIP"
        echo "$m EIP=$EIP WEB=$WEB ROLE=$h DISK=$([ -e $ST/disk.$DST ] && echo aws || echo read) $a" >$ST/vars.$h
        scp -q -F $ST/ssh $HERE/remote.sh $h:.cut_new
        ssh -n -F $ST/ssh $h 'mv .cut_new cut_remote.sh'
        scp -q -F $ST/ssh $ST/vars.$h $h:cutover.vars
        ssh -n -F $ST/ssh $h '[ -f ~/.ssh/cutover_key ] || ssh-keygen -qt ed25519 -N "" -C cutover-$(hostname) -f ~/.ssh/cutover_key; cat ~/.ssh/cutover_key.pub' >$ST/pub.$h
    done
    ssh -F $ST/ssh src 'read -r k; grep -qF "$k" ~/.ssh/authorized_keys || echo "$k" >> ~/.ssh/authorized_keys' <$ST/pub.dst
    ssh -F $ST/ssh dst 'read -r k; grep -qF "$k" ~/.ssh/authorized_keys || echo "$k" >> ~/.ssh/authorized_keys' <$ST/pub.src
    if [ -n "${1:-}" ]; then cp "$1" $ST/overlay; else cat ${OVERLAY:+"$OVERLAY"} </dev/null >$ST/overlay; fi
    scp -q -F $ST/ssh $ST/overlay dst:cutover.overlay
    say "새 서버를 옛 서버와 똑같이 맞추기 시작해요. 몇 분 걸려요"
    R 900 dst follow $(R 30 src src_ready)
    say "새 서버가 옛 서버를 따라가고 있어요"
}
whoami_aws() { ssh -n -F $ST/ssh $1 't=$(curl -sX PUT -H "X-aws-ec2-metadata-token-ttl-seconds: 60" 169.254.169.254/latest/api/token); curl -s -H "X-aws-ec2-metadata-token: $t" 169.254.169.254/latest/meta-data/instance-id'; }
check() {
    conf
    s=$(R 30 src state_src)
    eval "$(sed 's/\b\([a-z]*\)=/s_\1=/g' <<<"$s")"
    d=
    for _ in 1 2 3 4 5; do
        d=$(R 30 dst state_dst $s_lsn)
        [[ $d == *" lag=0 "* ]] && break
        sleep 1
    done
    eval "$(sed 's/\b\([a-z]*\)=/d_\1=/g' <<<"$d")"
    bad=0
    t() { if eval "$2"; then echo "  맞음    $1"; else
        echo "  안 맞음 $1"
        bad=1
    fi; }
    a=$(whoami_aws src) b=$(whoami_aws dst)
    t "붙은 서버가 맞음(옛 $a, 새 $b)" '[ "$a" = $SRC ] && [ "$b" = $DST ]'
    [ $bad = 0 ] || return 1
    [ -z "${DEPLOY_TIMER:-}" ] || [ $CMD = check ] || t "자동 배포 멈춤" '! systemctl is-active -q $DEPLOY_TIMER && ! systemctl is-active -q ${DEPLOY_TIMER%.timer}.service'
    [ -z "${DEPLOY_TIMER:-}" ] || t "GPU 서버에 보여 줄 폴더(/srv/yuchion-gpu)와 aws 명령이 새 서버에 있음. 없으면 다음 자동 배포가 실패해요" '[ $d_share = ok ]'
    t "API가 하나만 떠 있음(둘이면 DEPLOY.md 5-11의 끄기로 api2를 먼저 꺼 주세요)" '[ $s_two$d_two = offoff ]'
    t "두 서버의 판이 같음 ${s_sha:0:9}" '[ $s_sha = $d_sha ]'
    t "옛 서버에 손댄 파일·도는 배포 없음" '[ $s_dirty$s_deploy = 00 ]'
    t "옛 API가 답함" '[ $s_api = status:ok ]'
    t "DB 실시간 복제 중(밀린 양 ${d_lag}B)" '[ $d_wal = 1 ] && [ $d_lag = 0 ]'
    t "Redis 따라가는 중" '[ $d_redis = up ]'
    t "새 API가 미리 떠 있음" '[ $d_api = status:ok ]'
    t "새 API 문이 아직 닫혀 있음" '[ $s_gate = closed ]'
    t "새 서버 화면·인증서 $d_web" '[ $d_web = 200 ]'
    t "새 서버 화상 $d_meet" '[ $d_meet = 200 ]'
    t "화상에 들어와 있는 사람 연결 ${s_rooms}개" '[ $s_rooms = 0 ] || [ -n "${FORCE_ROOMS:-}" ]'
    k=$(disk | tr '\t' ' ')
    t "새 디스크가 다 채워짐($k)" '[[ $k == completed* || $k == done ]]'
    t "새 서버 디스크 ${d_disk}%" '[ $d_disk -lt 85 ]'
    t "공인 주소가 옛 서버에 있음" '[ "$(attr $SRC PublicIpAddress)" = $EIP ]'
    return $bad
}
giveup() { # 옛 서버로 돌아가요. 밖에서 답하고 일꾼까지 다시 켜질 때까지 되풀이하고, 끝까지 안 되면 무엇이 멈췄는지 찍어요
    local woke
    say "$1. 옛 서버로 돌아가요"
    for _ in 1 2 3 4 5; do
        woke=1
        R 200 src abort || woke=0
        for _ in 1 2 3; do
            [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' --resolve $WEB:443:$EIP https://$WEB/health)" = 200 ] && {
                [ $woke = 1 ] || break
                say "옛 서버가 다시 답하고 일꾼도 켜졌어요. prepare를 다시 돌리거나 cancel로 치워 주세요"
                [ -z "${DEPLOY_TIMER:-}" ] || systemctl start $DEPLOY_TIMER
                return
            }
            sleep 1
        done
    done
    say "!!!!!! 옛 서버를 끝까지 못 살렸어요. 화면이나 일꾼(답변·알림장·사진)이 멈춰 있을 수 있어요. 옛 서버 $SRC 의 상태예요:"
    ssh -n -F $ST/ssh src 'P=$(sed -n s/^COMPOSE_PROJECT_NAME=//p ~/yuchion/infra/team-server/.env.server); docker ps -a --format "{{.Names}} {{.Status}}"; docker logs --tail 5 $P-db-1; docker logs --tail 5 $P-api-1' 2>&1 | tee -a $ST/log
}
settle_old() { # 새 서버가 사진을 한 번 더 맞추는 동안 옛 일꾼이 하던 일을 마치게 해요. 하나라도 안 되면 실패예요
    local copy rc=0
    R 60 dst catchup &
    copy=$!
    R 150 src drain || rc=1
    wait $copy || rc=1
    return $rc
}
switch() {
    # 갈아타는 동안 자동 배포가 끼지 않게 멈춰요. 옮기다 멈춘 채가 아니면 끝날 때 다시 켜요
    [ -z "${DEPLOY_TIMER:-}" ] || {
        systemctl stop $DEPLOY_TIMER
        trap 'systemctl start $DEPLOY_TIMER' EXIT
    }
    check || {
        say "check가 안 맞아서 시작하지 않았어요"
        return 1
    }
    # 여기서부터는 실패하면 멈춘 일꾼과 스위치를 꼭 다시 켜요. 화면은 그대로라 꺼진 채로 두면 아무도 몰라요
    R 150 src detach || {
        giveup "GPU 서버나 추가 서버를 못 떼었어요"
        return 1
    }
    say "옛 일꾼이 하던 일을 마치게 해요(화면은 그대로예요)"
    settle_old || {
        giveup "옛 일꾼을 멈추거나 사진을 맞추다가 어긋났어요"
        return 1
    }
    trap - EXIT
    say "■ 앞단이 요청을 붙잡기 시작했어요"
    t0=$(date +%s%3N)
    if ! { R 8 src hold && p=$(R 25 src quiesce) && say "옛 API·DB를 멈췄어요 [$p]" && R 15 dst take ${p% *} && say "새 DB·Redis가 주인이에요"; }; then
        giveup "문을 열기 전에 어긋났어요"
        return 1
    fi
    shutn=0
    until R 8 dst open; do
        g=$(R 6 src peek || echo 모름)
        say "문을 못 열었어요. 옛 서버에서 본 문: $g"
        [ "$g" != open ] || break
        # 닫힌 것을 두 번 보면 새 API를 끝내고 돌아가요. 새 API가 한 건이라도 답했으면(3) 돌아가지 않고 계속 열어요. 두 서버가 따로 쓰기를 받는 것이 가장 나빠요
        if [ "$g" = closed ]; then shutn=$((shutn + 1)); else shutn=0; fi
        if [ $shutn -ge 2 ]; then
            rc=0
            R 8 dst shut || rc=$?
            [ $rc != 0 ] || {
                giveup "새 문이 안 열려요"
                return 1
            }
            # 새 서버에 아예 못 들어가면 서버째 끄고 돌아가요
            if [ $rc != 3 ] && [ $shutn -ge 4 ]; then aws ec2 stop-instances --force --instance-ids $DST --query 'StoppingInstances[0].CurrentState.Name' --output text && {
                giveup "새 서버에 못 들어가요"
                return 1
            }; fi
        fi
        sleep 1
    done
    say "■ 새 API가 답해요. 요청을 붙잡은 시간 $(($(date +%s%3N) - t0))ms"
    ssh -n -F $ST/ssh dst 'nohup bash ~/cut_remote.sh eip_wait > ~/eip.log 2>&1 &'
    give() {
        for _ in 1 2 3; do aws ec2 associate-address --allocation-id $ALLOC --instance-id $1 --allow-reassociation --query AssociationId --output text >/dev/null && return; done
        return 1
    }
    ask() { curl -s -m 4 -o /dev/null -w '%{http_code}' --resolve $WEB:443:$1 https://$WEB$2 || true; }
    [ "$(ssh -n -F $ST/ssh src "$(declare -f ask); WEB=$WEB; ask $DIP /health; ask $DIP /")" = 200200 ] || {
        say "새 서버 앞단이 답하지 않아 공인 주소는 옮기지 않았어요. 옛 앞단이 새 API로 넘겨 주고 있어서 서비스는 돼요"
        return 1
    }
    give $DST
    say "공인 주소를 새 서버로 옮겼어요"
    for i in $(seq 10); do
        [ "$(ask $EIP /health)" = 200 ] && break
        [ $i -lt 10 ] || {
            give $SRC
            say "새 서버가 밖에서 안 보여 공인 주소를 옛 서버로 되돌렸어요. 옛 앞단이 새 API로 넘겨 주고 있어서 서비스는 돼요"
            return 1
        }
        sleep 1
    done
    say "새 서버가 밖에서 답해요"
    x=$SRC SRC=$DST DST=$x GEN=$((GEN + 1))
    save
    conf
    up src
    say "새 서버로 들어갔어요: $(ssh -n -F $ST/ssh src 'for i in 1 2 3 4 5; do [ -s ~/eip.log ] && break; sleep 1; done; cat ~/eip.log')"
    R 400 src settle
    say "정식 API와 일꾼이 떴어요"
    R 90 dst bye
    say "옛 서버의 앱을 멈췄어요"
    R 400 src clean
    aws ec2 modify-instance-attribute --instance-id $SRC --source-dest-check
    [ -z "${DEPLOY_TIMER:-}" ] || systemctl start $DEPLOY_TIMER
    say "끝났어요. 지금 서버는 $SRC, 되돌릴 서버는 $DST 예요"
}
cancel() { # prepare만 하고 그만둘 때 써요
    conf
    G=$(net)
    aws ec2 stop-instances --instance-ids $DST --query 'StoppingInstances[0].CurrentState.Name' --output text
    R 300 src cancel
    for i in $SRC $DST; do aws ec2 modify-instance-attribute --instance-id $i --groups $(groups $i | sed "s/$G//"); done
    rmnet
    aws ec2 modify-instance-attribute --instance-id $DST --source-dest-check
    say "그만뒀어요. 옛 서버 $SRC 는 처음 그대로이고, 새 서버 $DST 는 껐어요(지우지는 않았어요)"
}
after() { # 옮길 때 쓴 것이 지금 서버에 남았는지 봐요. 보안그룹·열쇠는 되돌릴 때 쓰니 finish 전에는 남아 있어요
    conf
    echo "  $(R 30 src left) sdcheck=$(attr $SRC SourceDestCheck) sg=$(groups $SRC | tr '\t' ,) temp_sg=$(net) ip=$(attr $SRC PublicIpAddress)"
}
finish() {
    conf
    for h in src dst; do ssh -n -F $ST/ssh $h 'sed -i "/ cutover-/d" ~/.ssh/authorized_keys; rm -f ~/.ssh/cutover_key* ~/cutover.*'; done
    G=$(net)
    aws ec2 stop-instances --instance-ids $DST --query 'StoppingInstances[0].CurrentState.Name' --output text
    for i in $SRC $DST; do aws ec2 modify-instance-attribute --instance-id $i --groups $(groups $i | sed "s/$G//"); done
    rmnet
    say "옛 서버 $DST 를 껐어요"
}
case $CMD in
    rollback)
        [ $SRC != $OLD ] || {
            echo "아직 갈아타지 않았어요"
            exit 1
        }
        echo own >$ST/own
        prepare $ST/own
        switch
        ;;
    prepare)
        [ $SRC = $OLD ] || {
            echo "이미 갈아탔어요"
            exit 1
        }
        prepare
        ;;
    cancel)
        [ $SRC = $OLD ] && [ -n "$DST" ] || {
            echo "갈아탄 뒤에는 finish나 rollback을 써 주세요"
            exit 1
        }
        cancel
        ;;
    check | switch | after | finish) $CMD ;;
    *) usage ;;
esac
