#!/usr/bin/env bash
# GPU 서버에서 켜질 때마다 돌아요. 기본 서버가 내보낸 코드·사진 폴더를 읽기 전용으로 붙이고 사진 일꾼을 띄워요.
# 10분 동안 끝낸 일이 없으면(할 일이 없거나 GPU가 고장 났거나 기본 서버가 안 보이거나) 스스로 서버를 꺼요.
set -uo pipefail
set -a
source /etc/yuchion-gpu.env # BASE_IP, BASE_MEDIA, 필요하면 MEDIA_SOURCE·GPU_WORKER_CONCURRENCY
set +a
share=/mnt/yuchion/share media=/mnt/yuchion/media idle_limit=600
log() { echo "$(date +%FT%T.%3N) $*"; }
link() { mountpoint -q "$2" || { mkdir -p "$2" && timeout 60 mount -t nfs4 -o "ro,soft,timeo=100,$3" "$BASE_IP:$1" "$2"; }; }

start() {
    link /srv/yuchion-gpu "$share" actimeo=3 && { [[ -n ${MEDIA_SOURCE:-} ]] || link "$BASE_MEDIA" "$media" lookupcache=positive; } || return
    # 배포나 복원 중에는 이 표시가 없어요. 끝나서 다시 생길 때까지 띄우지 않아요.
    [[ -e $share/ready ]] && cd "$share/app" || return
    # 이 파일도 배포로 바뀔 수 있어요. 다음에 켜질 때 새 판으로 돌게 바꿔 둬요.
    cmp -s infra/gpu-worker/worker.sh "$0" || install -m 755 infra/gpu-worker/worker.sh "$0"
    local deps
    deps=$(cat apps/api/Dockerfile apps/api/requirements*.txt | sha256sum | cut -c1-16)
    if [[ $(docker image inspect -f '{{index .Config.Labels "deps"}}' yuchion-api:gpu 2>/dev/null) != "$deps" ]]; then
        log "라이브러리가 바뀌어 이미지를 다시 만들어요"
        timeout 1800 docker build -q -f apps/api/Dockerfile --build-arg PHOTO_GPU=1 --label "deps=$deps" -t yuchion-api:gpu . || return
        docker image prune -f >/dev/null
        docker builder prune -f --max-used-space 5gb >/dev/null
    fi
    [[ -e $share/ready ]] || return # 만드는 동안 배포나 복원이 시작됐을 수 있어요
    docker compose -f infra/gpu-worker/compose.gpu.yaml up -d || return
    # 켜진 직후에는 디스크에서 조금씩 읽느라 GPU 라이브러리를 여는 데 오래 걸려요. 통째로 먼저 읽어 두면 빨라요.
    docker exec -d yuchion-gpu-worker-media-1 sh -c 'cd /usr/local/lib/python3.12/site-packages &&
        cat onnxruntime/capi/*.so nvidia/cudnn/lib/*.so* nvidia/cu13/lib/libcu[br]*.so* >/dev/null'
}

log "켜짐 (부팅하고 $(cut -d. -f1 /proc/uptime)초)"
last= tries=0
while :; do
    [[ -e $share/ready ]] || tries=0 # 배포나 복원 뒤에는 10분을 새로 줘요
    box=$(docker ps -q --filter label=com.docker.compose.project=yuchion-gpu)
    if [[ -z $box ]]; then
        if start; then
            # 뜨자마자 죽기를 되풀이하면 세 번까지만 10분을 새로 줘요. 고장 난 채로 계속 켜져 있지 않게요.
            (( ++tries > 3 )) || last=$SECONDS
            log "일꾼을 띄웠어요"
        else
            log "아직 못 띄웠어요. 다시 해 볼게요"
        fi
    elif [[ ! -e $share/ready ]]; then
        log "배포나 복원이 시작돼 하던 사진만 마치고 멈춰요"
        docker stop -t 60 "$box" >/dev/null
    # grep -q는 찾자마자 끝나서 docker logs가 실패로 끝나요. pipefail 때문에 일하는 중에도 '한 일 없음'이 되니 끝까지 읽어요.
    elif docker logs --since 20s "$box" 2>&1 | grep 'succeeded in' >/dev/null; then
        last=$SECONDS tries=0
    fi
    : "${last:=$SECONDS}" # 첫 준비(이미지 만들기)가 길어도 그 뒤부터 10분을 세요
    if (( SECONDS - last >= idle_limit )); then
        log "10분 동안 끝낸 일이 없어 서버를 꺼요"
        systemctl poweroff
        exit
    fi
    sleep 10
done
