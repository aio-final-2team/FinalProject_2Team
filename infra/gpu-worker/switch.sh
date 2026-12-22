#!/usr/bin/env bash
# 기본 서버에서 돌아요. 사진이 밀리면 GPU 서버를 켜고, 다 끝나고 잠잠하면 꺼요.
# 이 스크립트가 멈춰도 기본 서버는 사진을 계속 정리하고, GPU 서버는 10분 동안 할 일이 없으면 스스로 꺼져요(worker.sh).
set -uo pipefail
env_file=${1:?사용법: $0 <환경 파일>} share=${GPU_SHARE_DIR:-/srv/yuchion-gpu} state=${STATE_DIRECTORY:-/tmp}
value() { sed -n "s/^$1=//p" "$env_file" | tail -1; }
IFS=, read -ra ids <<< "$(value GPU_INSTANCE_ID)" # 쉼표로 여러 대를 적을 수 있어요
start_at=$(value GPU_START_AT) stop_after=$(value GPU_STOP_AFTER) daily=$(value GPU_DAILY_MINUTES)
redis=$(value COMPOSE_PROJECT_NAME)-redis-1
: "${ids[0]:?GPU_INSTANCE_ID를 설정해 주세요}" "${start_at:=100}" "${stop_after:=180}" "${daily:=240}"
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER="" TZ=Asia/Seoul
log() { echo "$(date +%FT%T.%3N) $*"; }

# 상태를 묻지 않고 켜고 끄기만 해요. 이미 켜진(꺼진) 서버에 다시 보내도 그대로라 권한이 두 개면 돼요.
switch() { # start | stop, 서버
    local out key=StartingInstances
    [[ $1 == stop ]] && key=StoppingInstances
    if out=$(timeout 30 aws ec2 "$1-instances" --instance-ids "$2" --output text \
        --query "${key}[0].[PreviousState.Name,CurrentState.Name]" 2>&1); then
        read -r before after <<< "$out"
        [[ $before == "$after" ]] || log "$1 $2 밀린 일 $n개: $before → $after"
    else
        log "$1 $2 실패, 기본 서버가 계속 정리해요: ${out##*$'\n'}"
        return 1
    fi
}

# 다시 시작했을 때 GPU 서버가 켜져 있을 수도 있어서 한 대는 켜진 셈 치고 시작해요.
on=1 again=0 quiet=$SECONDS tick=$SECONDS
log "시작: ${start_at}개마다 한 대씩(최대 ${#ids[@]}대), ${stop_after}초 잠잠하면 끄고, 하루 ${daily}분까지"
while sleep 5; do
    n=$(timeout 10 docker exec "$redis" redis-cli --raw LLEN media 2>&1)
    [[ $n =~ ^[0-9]+$ ]] || { log "밀린 일을 못 읽었어요: ${n:0:120}"; continue; }
    # 오늘 켜 둔 시간(대수 × 초). 계속 실패하는 사진이나 고장 난 GPU 때문에 하루 종일 켜 두지 않게 막아요.
    file=$state/$(date +%F)
    used=$(cat "$file" 2>/dev/null || echo 0)
    (( on )) && used=$((used + on * (SECONDS - tick))) && echo "$used" > "$file"
    tick=$SECONDS
    # 몇 장씩 계속 들어와도 끌 수 있게, 기준의 10분의 1 아래면 잠잠한 걸로 봐요.
    busy=$((n > start_at / 10))
    # 새 이미지를 만드는 동안(share.sh)에는 할 일이 없어도 끄지 않아요. 25분이 지나면 그만 기다려요.
    [[ -n $(find "$share/building" -mmin -25 2>/dev/null) ]] && busy=1
    (( busy )) && quiet=$SECONDS
    want=$((n / start_at < ${#ids[@]} ? n / start_at : ${#ids[@]}))
    [[ -e $share/ready ]] || want=0 # 배포·복원 중에는 켜지 않아요
    if (( on && used >= daily * 60 )) || (( on && ! busy && SECONDS - quiet >= stop_after )); then
        (( used < daily * 60 )) || log "오늘 켤 수 있는 ${daily}분을 다 썼어요. 내일까지 기본 서버가 정리해요"
        on=0
        for id in "${ids[@]}"; do switch stop "$id" || on=1; done
    elif (( want && used < daily * 60 && (want > on || SECONDS >= again) )); then
        # 밀려 있는 동안 1분마다 다시 보내요. 도중에 죽은 GPU 서버도 이때 다시 켜져요.
        ok=0 again=$((SECONDS + 60))
        for id in "${ids[@]:0:want}"; do switch start "$id" && ok=$((ok + 1)) || again=$((SECONDS + 10)); done
        on=$((ok > on ? ok : on)) # 끄는 중이라 못 켠 서버는 켜 둔 시간에 넣지 않아요
    fi
done
