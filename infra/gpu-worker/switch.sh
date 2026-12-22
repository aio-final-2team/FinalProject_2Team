#!/usr/bin/env bash
# 기본 서버에서 돌아요. 사진이 밀리면 GPU 서버를 켜고, 다 끝나고 잠잠하면 꺼요.
# 이 스크립트가 멈춰도 기본 서버는 사진을 계속 정리하고, GPU 서버는 10분 동안 할 일이 없으면 스스로 꺼져요(worker.sh).
set -uo pipefail
env_file=${1:?사용법: $0 <환경 파일>}
value() { sed -n "s/^$1=//p" "$env_file" | tail -1; }
IFS=, read -ra ids <<< "$(value GPU_INSTANCE_ID)"  # 쉼표로 여러 대를 적을 수 있어요
start_at=$(value GPU_START_AT) stop_after=$(value GPU_STOP_AFTER)
redis=$(value COMPOSE_PROJECT_NAME)-redis-1
: "${ids[0]:?GPU_INSTANCE_ID를 설정해 주세요}" "${start_at:=100}" "${stop_after:=180}"
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER=""
log() { echo "$(date +%FT%T.%3N) $*"; }

# Celery는 우선순위가 다른 일을 다른 목록에 쌓아요(media, media\x06\x163 …). 넷을 모두 더해요.
waiting() {
    timeout 10 docker exec "$redis" redis-cli --raw EVAL \
        'local n = redis.call("LLEN", "media") for _, p in ipairs({3, 6, 9}) do n = n + redis.call("LLEN", "media\6\22" .. p) end return n' 0
}

# 상태를 묻지 않고 켜고 끄기만 해요. 이미 켜진(꺼진) 서버에 다시 보내도 그대로라 권한이 두 개면 돼요.
switch() {  # start | stop, 서버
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

# 다시 시작했을 때 GPU 서버가 켜져 있을 수도 있어서 켜진 셈 치고 시작해요.
on=1 asked=0 again=0 quiet=$SECONDS
log "시작: ${start_at}개마다 한 대씩(최대 ${#ids[@]}대) 켜고 ${stop_after}초 잠잠하면 모두 꺼요"
while sleep 5; do
    n=$(waiting 2>&1)
    [[ $n =~ ^[0-9]+$ ]] || { log "밀린 일을 못 읽었어요: ${n:0:120}"; continue; }
    (( n > 0 )) && quiet=$SECONDS
    want=$(( n / start_at < ${#ids[@]} ? n / start_at : ${#ids[@]} ))
    # 밀려 있는 동안 1분마다 다시 보내요. 도중에 죽은 GPU 서버도 이때 다시 켜져요.
    if (( want > asked || (want && SECONDS >= again) )); then
        on=1 asked=$want again=$((SECONDS + 60))
        for id in "${ids[@]:0:want}"; do switch start "$id" || again=$((SECONDS + 10)); done
    elif (( on && SECONDS - quiet >= stop_after )); then
        on=0 asked=0
        for id in "${ids[@]}"; do switch stop "$id" || on=1; done
    fi
done
