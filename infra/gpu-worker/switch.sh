#!/usr/bin/env bash
# 기본 서버에서 돌아요. 사진이 밀리면 GPU 서버를 켜고, 다 끝나고 잠잠하면 꺼요.
# 두 번째 인자가 NODE면 본체 추가 서버를 맡아요. 이 서버나 API의 1분 평균 CPU(%)가 높거나 문의·알림장 줄이 밀리면 켜요(DEPLOY.md 5-10).
# 이 스크립트가 멈춰도 기본 서버는 사진을 계속 정리하고, GPU 서버는 10분 동안 할 일이 없으면 스스로 꺼져요(worker.sh).
set -uo pipefail
env_file=${1:?사용법: $0 <환경 파일> [NODE]} kind=${2:-GPU} state=${STATE_DIRECTORY:-/tmp}
value() { sed -n "s/^$1=//p" "$env_file" | tail -1; }
IFS=, read -ra ids <<< "$(value "${kind}_INSTANCE_ID")" # 쉼표로 여러 대를 적을 수 있어요
start_at=$(value "${kind}_START_AT") stop_after=$(value "${kind}_STOP_AFTER") daily=$(value "${kind}_DAILY_MINUTES")
keep='' project=$(value COMPOSE_PROJECT_NAME) redis=$(value COMPOSE_PROJECT_NAME)-redis-1
out=" $(value SCALE_OUT | tr -d "\"'") " # DB·Redis를 서버 밖으로 뺐으면 api 컨테이너에서 물어봐요(DEPLOY.md 5-9)
ask() { timeout 10 docker exec -i "$project-api-1" python - "$@" < "${BASH_SOURCE[0]%/*}/../scale/ask.py"; }
if [[ $kind == NODE ]]; then
    share=${NODE_SHARE_DIR:-/srv/yuchion-node}
    : "${start_at:=50}" "${stop_after:=600}" "${daily:=240}"
    stop_below=$(value NODE_STOP_BELOW) queue_at=$(value NODE_QUEUE_AT)
    : "${stop_below:=30}" "${queue_at:=20}"
    # 늘 켜 둘 요일(월요일이 1)과 한국 시각이에요. 예: 1-5 08:30-18:30
    keep=$(value NODE_KEEP_ON | tr -d '"')
    if [[ -n $keep ]] && ! [[ $keep =~ ^([1-7])-([1-7])\ ([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$ &&
        ${BASH_REMATCH[1]} -le ${BASH_REMATCH[2]} && ${BASH_REMATCH[3]}${BASH_REMATCH[4]} < ${BASH_REMATCH[5]}${BASH_REMATCH[6]} ]]; then
        echo "NODE_KEEP_ON은 '1-5 08:30-18:30'처럼 적어 주세요(월요일이 1). 지금 값: $keep" >&2
        exit 1
    fi
else
    share=${GPU_SHARE_DIR:-/srv/yuchion-gpu}
    : "${start_at:=70}" "${stop_after:=180}" "${daily:=240}"
    # 몇 장씩 계속 들어와도 끌 수 있게, 밀린 사진이 기준의 10분의 1 아래면 잠잠한 걸로 봐요. 많이 들어오는 중인지는 coming이 따로 봐요.
    stop_below=$((start_at / 10))
fi
: "${ids[0]:?${kind}_INSTANCE_ID를 설정해 주세요}"
last_after=$(value "${kind}_LAST_STOP_AFTER") # 마지막 한 대는 몇 초 뒤에 끌지. 안 적으면 다른 서버와 같아요
: "${last_after:=$stop_after}"
export AWS_REGION=${AWS_REGION:-ap-northeast-2} AWS_PAGER="" TZ=Asia/Seoul
log() { echo "$(date +%FT%T.%3N) $*"; }

# 상태를 묻지 않고 켜고 끄기만 해요. 이미 켜진(꺼진) 서버에 다시 보내도 그대로라 권한이 두 개면 돼요.
switch() { # start | stop, 서버
    local out key=StartingInstances
    [[ $1 == stop ]] && key=StoppingInstances
    if out=$(timeout 30 aws ec2 "$1-instances" --instance-ids "$2" --output text \
        --query "${key}[0].[PreviousState.Name,CurrentState.Name]" 2>&1); then
        read -r before after <<< "$out"
        [[ $before == "$after" ]] || log "$1 $2 부하 $n: $before → $after"
    else
        log "$1 $2 실패, 기본 서버가 계속 정리해요: ${out##*$'\n'}"
        return 1
    fi
}

# 밀린 일의 수를 한 줄에 하나씩 적어요.
length() {
    local name
    if [[ $out == *" redis "* ]]; then ask waiting "$@" 2>&1; return; fi
    for name; do timeout 10 docker exec "$redis" redis-cli --raw LLEN "$name" 2>&1; done
}
ticks=()
load() { # n에 지금 부하를 적어요. GPU는 밀린 사진 수, NODE는 CPU %예요.
    if [[ $kind == GPU ]]; then n=$(length media); return; fi
    local user nice system idle wait rest asks notes old api=0 old_api at old_at id used count=0
    read -r _ user nice system idle wait rest < "${PROC_STAT:-/proc/stat}"
    read -ra rest <<< "$rest"
    # API는 프로세스 하나라 코어가 남아도 한 코어를 다 쓰면 화면이 밀려요. 그래서 한 코어를 100%로 따로 봐요. API가 둘이면(DEPLOY.md 5-11) 평균이에요.
    for id in $(timeout 10 docker inspect -f '{{.Id}}' "$project-api-1" "$project-api2-1" 2>/dev/null); do
        used=$(sed -n 's/^usage_usec //p' "${CGROUP:-/sys/fs/cgroup/system.slice}/docker-$id.scope/cpu.stat" 2>/dev/null)
        [[ -n $used ]] && api=$((api + used)) count=$((count + 1))
    done
    ticks+=("$((user + nice + system + rest[0] + rest[1] + rest[2])) $((idle + wait)) $api $(date +%s%6N)")
    (( ${#ticks[@]} > 13 )) && ticks=("${ticks[@]:1}") # 5초마다 재서 1분이에요
    read -r busy_now idle_now api at <<< "${ticks[-1]}"; read -r old idle old_api old_at <<< "${ticks[0]}"
    n=0
    if (( ${#ticks[@]} > 12 && busy_now + idle_now > old + idle )); then
        n=$((100 * (busy_now - old) / (busy_now + idle_now - old - idle)))
        # 배포로 API가 새로 뜨면 값이 0부터 다시 올라요. 그 1분은 API를 빼고 봐요.
        (( old_api && api > old_api && 100 * (api - old_api) / (at - old_at) / count > n )) && n=$((100 * (api - old_api) / (at - old_at) / count))
    fi
    read -rd '' asks notes <<< "$(length default notes)"
    if [[ $asks$notes =~ ^[0-9]+$ ]] && (( asks + notes >= queue_at )); then n=100; fi
}

# 사진이 많이 들어오고 있는지 봐요. GPU 서버가 오는 대로 정리하면 밀린 사진은 0에 가까워서, 최근 1분에 온 사진도 세요.
# 기준의 절반이면 기본 서버 혼자 하기에는 빠듯해요. DB를 못 읽으면 밀린 사진만 보고 정해요.
coming() {
    local new
    if [[ $out == *" db "* ]]; then new=$(ask photos 2>/dev/null); else new=$(timeout 10 docker exec "$project-db-1" sh -c 'psql -XAtq -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh \
        "SELECT count(*) FROM class_photos WHERE created_at > now() - interval '1 minute'" 2>/dev/null); fi
    [[ $new =~ ^[0-9]+$ ]] && (( new * 2 >= start_at ))
}

# 켜 둘 시간인지 봐요. 그 시각에 이미 받고 있게 시작은 5분 앞당겨요.
kept() {
    [[ -n $keep ]] || return
    local day now soon
    soon=$(date -d '5 minutes' +%H:%M)
    read -r day now <<< "$(date '+%u %H:%M')"
    [[ $day -ge ${keep:0:1} && $day -le ${keep:2:1} && ! $soon < ${keep:4:5} && $now < ${keep:10:5} ]]
}

# 이 스크립트만 다시 시작했으면(설정을 바꿨을 때) 켜 뒀던 서버를 이어서 세요. 적어 둔 것이 없어도 한 대는 켜진 셈 치고 시작해서, 켜진 서버가 있으면 꺼요.
up=() && read -ra up 2>/dev/null < "$state/up"
on=$((${#up[@]} > 1 ? ${#up[@]} : 1)) again=0 quiet=$SECONDS tick=$SECONDS
ready=$(stat -c %Y.%i "$share/ready" 2>/dev/null)
asked=0 grew=0 # 마지막으로 켜 달라고 한 대수와, 그 수가 늘어난 때
[[ $kind == GPU ]] && how="${start_at}장부터 ${#ids[@]}대를 한꺼번에 켜고" || how="${start_at}마다 한 대씩(최대 ${#ids[@]}대)"
log "$kind 시작: $how, ${stop_below} 아래로 ${stop_after}초(마지막 한 대는 ${last_after}초) 잠잠하면 끄고, 하루 ${daily}분까지${keep:+, ${keep}에는 켜 둬요}"
while sleep 5; do
    load
    [[ $n =~ ^[0-9]+$ ]] || { log "밀린 일을 못 읽었어요: ${n:0:120}"; continue; }
    # 배포·복원 중(ready가 없을 때)에는 추가 서버를 세지도 끄지도 않아요. 끝나면 share.sh가 모두 켜 두니, 그때부터 켜진 것으로 세고 한가해지면 꺼요.
    if [[ $kind == NODE ]]; then
        mark=$(stat -c %Y.%i "$share/ready" 2>/dev/null)
        [[ $mark == "$ready" ]] || ready=$mark on=${#ids[@]} up=("${ids[@]}") quiet=$SECONDS
        [[ -n $mark ]] || { tick=$SECONDS; continue; }
    fi
    kept && hold=1 || hold=0
    # 오늘 켜 둔 시간(대수 × 초). 계속 실패하는 사진이나 고장 난 GPU 때문에 하루 종일 켜 두지 않게 막아요. 켜 두기로 한 시간은 세지 않아요.
    file=$state/$(date +%F)
    used=$(cat "$file" 2>/dev/null || echo 0)
    at=$SECONDS # 시계를 두 번 읽으면 그 사이에 넘어간 1초를 빠뜨려요
    (( on && ! hold )) && used=$((used + on * (at - tick))) && echo "$used" > "$file"
    tick=$at
    # 켜 두기로 한 시간에도 한가하면 둘째부터는 꺼요. 남기는 것은 첫 대예요.
    busy=$((n > stop_below || (hold && on < 2)))
    [[ $kind == GPU ]] && (( on && ! busy )) && coming && busy=1
    # 새 이미지를 만드는 동안(share.sh가 모두 켜요)에는 할 일이 없거나 하루 한도를 다 써도 끄지 않아요. 25분이 지나면 그만 기다려요.
    building=$(find "$share/building" -mmin -25 2>/dev/null)
    [[ -z $building ]] || busy=1 on=${#ids[@]} up=("${ids[@]}")
    (( busy )) && quiet=$SECONDS
    want=$((n / start_at < ${#ids[@]} ? n / start_at : ${#ids[@]}))
    # 추가 서버는 CPU를 보고 켜요. 한 대가 나눠 받아도 2분 뒤에 여전히 바쁘면 한 대씩 더 켜요.
    if [[ $kind == NODE ]] && (( want )); then
        want=$((asked ? asked + (SECONDS - grew >= 120) : 1))
        (( want <= ${#ids[@]} )) || want=${#ids[@]}
    fi
    # GPU 서버는 켜지는 데 45초쯤 걸려서, 더 밀린 뒤에 두 번째를 켜면 사진이 거의 끝난 때에 붙어요. 그래서 한꺼번에 켜요.
    [[ $kind == GPU ]] && (( want )) && want=${#ids[@]}
    (( hold && ! want )) && want=$((on > 1 ? on : 1))
    [[ -e $share/ready ]] || want=0 # 배포·복원 중에는 켜지 않아요
    calm=$((busy ? -1 : SECONDS - quiet))
    if (( on && ! hold && ((used >= daily * 60 && ! ${#building}) || (calm >= stop_after && calm >= last_after)) )); then
        (( used < daily * 60 )) || log "오늘 켤 수 있는 ${daily}분을 다 썼어요. 내일까지 기본 서버가 정리해요"
        on=0 asked=0 up=()
        for id in "${ids[@]}"; do switch stop "$id" || on=1; done
    elif (( on > 1 && calm >= stop_after )); then
        # 곧 또 몰릴 때를 위해 한 대만 더 켜 둬요.
        on=1 asked=1 last=${up[0]}
        (( hold )) && last=${ids[0]}
        for id in "${ids[@]}"; do [[ $id == "$last" ]] || switch stop "$id" || on=2; done
        (( on > 1 )) || up=("$last")
    elif (( want && (hold || used < daily * 60) && (want > asked || SECONDS >= again) )); then
        # 밀려 있는 동안 1분마다 다시 보내요. 도중에 죽은 GPU 서버도 이때 다시 켜져요.
        # 꺼지는 중인 서버는 6분쯤 못 켜요. 켤 수 있는 서버로 먼저 정리하고, 못 켠 서버는 10초마다 다시 봐요.
        (( want > asked )) && grew=$SECONDS
        asked=$want again=$((SECONDS + 60)) started=()
        for id in "${ids[@]:0:want}"; do switch start "$id" && started+=("$id") || again=$((SECONDS + 10)); done
        # 따로따로 켜졌어도 합쳐서 세요. 못 켠 서버는 켜 둔 시간에 넣지 않아요.
        for id in "${up[@]}"; do [[ " ${started[*]} " == *" $id "* ]] || started+=("$id"); done
        up=("${started[@]}") on=$((${#started[@]} > on ? ${#started[@]} : on))
    fi
    echo "${up[*]}" > "$state/up"
done
