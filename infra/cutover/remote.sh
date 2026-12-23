#!/usr/bin/env bash
# cutover.sh가 두 서버 안에서 부르는 조각이에요. 서버에는 ~/cut_remote.sh로 복사되고, 값은 ~/cutover.vars에서 읽어요. 손으로 부르지 않아요.
set -Eeuo pipefail
trap 'case $job in state*) ;; *) echo "실패했어요: remote.sh $job, $LINENO 줄" >&2 ;; esac' ERR
job=$1
shift
source ~/cutover.vars
hostname -I | grep -qw "$ME" || {
    echo "여기는 $ME 가 아니에요. 아무것도 하지 않았어요" >&2
    exit 9
}
cd ~/yuchion
E=infra/team-server/.env.server
export GIT_SHA=$SHA DEPLOYED_AT=$AT
val() { sed -n "s/^$1=//p" $E | tail -1; }
P=$(val COMPOSE_PROJECT_NAME)
U=$(val POSTGRES_USER)
VOL=/var/lib/docker/volumes/$P
KEY="-i $HOME/.ssh/cutover_key -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 -o LogLevel=ERROR"
c() { infra/team-server/compose.sh "$@"; }
db() { docker exec -i $P-db-1 psql -XAtq -v ON_ERROR_STOP=1 -U "$U" -d "$(val POSTGRES_DB)" -c "$1"; }
red() { docker exec $P-redis-1 redis-cli "$@" | tr -d '\r'; }
repl() { red info replication | sed -n "s/^$1://p"; }
peer() { ssh -n $KEY ubuntu@$PEER "$@"; }
rule() {
    local op=$1 t=$2
    shift 2
    if [ $op = off ]; then while sudo iptables -w -t $t -D "$@" 2>/dev/null; do :; done; else sudo iptables -w -t $t -C "$@" 2>/dev/null || sudo iptables -w -t $t -I "$@"; fi
} # 몇 번 불러도 한 줄이에요. 켤 때 지웠다 다시 넣지 않아요(그 틈에 맺힌 연결은 규칙을 넣어도 계속 지나가요)
gate() { for ch in PREROUTING OUTPUT; do rule $1 nat $ch -p tcp -d $ME --dport 18001 -j REDIRECT --to-ports 9; done; } # on이면 새 API 문을 닫아요. 아무도 안 듣는 포트로 돌려서 바로 거절되고, 앞단이 요청을 붙잡고 기다려요
back() { for to in 127.0.0.1:18002 $PEER:18001; do rule $1 nat OUTPUT -p tcp -d ${to%:*} --dport ${to#*:} -j REDIRECT --to-ports 18000; done; } # on이면 앞단이 어느 쪽을 두드려도 옛 API가 답해요. 붙잡힌 요청을 돌려받을 때 써요
# 주소를 옮기기 전에 맺은 연결은 새 서버가 옛 서버로 건네줘요(SYN 없이 온 443 패킷이 옛 연결이에요). 보내던 답이 끊기지 않아요
relay() {
    rule $1 nat PREROUTING -p tcp -d $ME --dport 443 ! --syn -j DNAT --to-destination $PEER
    rule $1 nat POSTROUTING -p tcp -s $PEER --sport 443 -j SNAT --to-source $ME
    rule $1 filter DOCKER-USER -p tcp -d $PEER --dport 443 -j ACCEPT
    rule $1 filter DOCKER-USER -p tcp -s $PEER --sport 443 -j ACCEPT
}
syn() { rule $1 filter INPUT -p tcp --dport 443 --syn -j DROP; }
gw() { docker network inspect ${P}_default -f '{{(index .IPAM.Config 0).Gateway}}'; }
nic() { ip -o route get $PEER | sed 's/.* dev \([^ ]*\).*/\1/'; }
api2() { if grep -qE '^COMPOSE_PROFILES=.*\bapi2\b' $E || [ -n "$(docker ps -q --filter name="^$P-api2-1$")" ]; then echo on; else echo off; fi; } # 둘째 API가 떠 있으면 얼리지 못한 쪽이 옛 DB에 계속 써요. 포트(18001)도 겹쳐요
media() {
    [ $ROLE = dst ] || {
        echo '따라가는 서버에서만 사진을 맞춰요(--delete)' >&2
        return 1
    }
    sudo rsync -a --delete -e "ssh $KEY" --rsync-path='sudo rsync' ubuntu@$PEER:${VOL}_media_data/_data/ ${VOL}_media_data/_data/
}
wal() { db "SELECT count(*) FROM pg_stat_wal_receiver WHERE status='streaming'" 2>/dev/null || echo 0; }
busy() { # 앞단이 그 포트(기본 18000 = 옛 API)와 주고받는 중인 요청 수예요. 18080은 화상에 들어와 있는 사람의 연결이에요
    curl -fsS localhost:2019/reverse_proxy/upstreams | python3 -c 'import json,sys; print(sum(u["num_requests"] for u in json.load(sys.stdin) if u["address"].endswith(":" + sys.argv[1])))' ${1:-18000}
}
caddy_to() { # API를 보낼 곳들이에요(연결이 안 되면 40초까지 붙잡고 번갈아 다시 해 봐요). 비우면 Caddyfile 그대로예요
    docker exec caddy caddy adapt --config /etc/caddy/Caddyfile 2>/dev/null | python3 -c '
import json, sys
ups = sys.argv[1:]; hit = 0
def walk(o):
    global hit
    if isinstance(o, list): [walk(v) for v in o]
    if isinstance(o, dict):
        if ups and o.get("handler") == "reverse_proxy" and any(u.get("dial", "").endswith(":18000") for u in o["upstreams"]):
            hit += 1; o.pop("health_checks", None); o["upstreams"] = [{"dial": u} for u in ups]
            o["load_balancing"] = {"selection_policy": {"policy": "round_robin"}, "try_duration": "40s", "try_interval": "100ms"}
            o["transport"] = {**o.get("transport", {"protocol": "http"}), "dial_timeout": "500ms"} # 서버가 통째로 죽어 대답이 없어도 0.5초 만에 다른 쪽으로 가요
        [walk(v) for v in o.values()]
d = json.load(sys.stdin); walk(d)
if ups and not hit: sys.exit("Caddyfile에서 API 줄을 못 찾았어요")
json.dump(d, sys.stdout)' "$@" >/tmp/caddy.json
    # 설정을 다시 읽히는 순간 막 맺은 연결은 버려져요. 그 0.5초 동안 새 연결의 첫 패킷만 안 받으면 손님 쪽이 1초 뒤 저절로 다시 보내요. 이 스크립트가 죽어도 5초 뒤엔 풀려요
    (
        sleep 5
        syn off
    ) >/dev/null 2>&1 &
    syn on
    sleep .5
    local rc=0
    curl -fsS -H 'Content-Type: application/json' -d @/tmp/caddy.json localhost:2019/load || rc=$?
    syn off
    return $rc
}

switches_off() { # GPU 서버·추가 서버를 켜고 끄는 스위치를 멈추고, 나중에 다시 켤 것을 적어 둬요
    for u in yuchion-gpu-switch yuchion-node-switch; do if systemctl is-enabled -q $u 2>/dev/null; then
        echo $u >>~/cutover.units
        sudo systemctl disable --now $u
    fi; done
}
detach() { # 스위치를 멈추고, GPU 서버·추가 서버의 일꾼들이 하던 일을 마치고 빠질 때까지 기다려요(share.sh pause, 90초까지)
    switches_off
    [ ! -s ~/cutover.units ] || infra/gpu-worker/share.sh pause
}
attach() {
    [ -s ~/cutover.units ] || return 0
    infra/gpu-worker/share.sh publish
    sort -u ~/cutover.units | xargs sudo systemctl enable --now
    rm ~/cutover.units
}
resume() { # 멈춘 일꾼과 스위치를 다시 켜요. 이미 켜져 있으면 그대로예요
    # 접속이 끊겨도 drain은 서버 안에서 계속 돌아요. 끝나기 전에 켜면 켠 일꾼을 다시 멈춰요
    flock -w 130 ~/.cutover.drain.lock true
    c start beat worker worker-media 2>&1 | tail -1
    attach
}
unhook() {
    sudo sed -i '/# cutover$/d' ${VOL}_postgres_data/_data/pg_hba.conf
    db 'ALTER SYSTEM RESET max_slot_wal_keep_size' >/dev/null
    db 'SELECT pg_reload_conf()' >/dev/null
}
case $job in src_ready | follow | clean)
    exec 9>~/.cutover.$job.lock
    flock -w 600 9
    ;;
esac # 같은 일이 겹쳐 돌지 않게 해요
case $job in
    src_ready) # 옛 서버: 복제를 받아 갈 길을 한 줄 열어요(재시작 없음). 새 서버가 쓸 값도 돌려줘요
        hba=${VOL}_postgres_data/_data/pg_hba.conf
        back off
        sudo grep -q '# cutover$' $hba || echo "host replication $U $(gw)/16 scram-sha-256 # cutover" | sudo tee -a $hba >/dev/null
        db "ALTER SYSTEM SET max_slot_wal_keep_size='4GB'" >/dev/null # 새 서버가 오래 안 따라와도 옛 디스크에 쌓이는 기록은 여기까지예요
        db 'SELECT pg_reload_conf()' >/dev/null
        db "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name='cutover' AND NOT active" >/dev/null
        addr() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $P-$1-1; }
        echo "$(addr db) $(addr redis) $(db 'SHOW max_connections')"
        ;;
    follow) # 새 서버: 판·설정·DB·Redis·사진을 옛 서버와 똑같이 맞추고 계속 따라가요. 인자: 옛 DB 주소, 옛 Redis 주소, 옛 DB 연결 한도
        while sudo ip rule del pref 100 2>/dev/null; do :; done
        # 이미지에는 옛 서버의 스위치와 내보내기 표시가 그대로 들어 있어요. GPU 서버·추가 서버는 아직 옛 서버에 붙어 있으니 기다리지 않고 끄기만 해요
        switches_off
        sudo rm -f /srv/yuchion-gpu/ready /srv/yuchion-node/ready
        [ -s ~/env.before-cutover ] || install -m 600 $E ~/env.before-cutover
        (
            umask 077
            if grep -qx own ~/cutover.overlay; then cat $E; else peer "cat ~/yuchion/$E"; fi >/tmp/env.new
        ) # own은 되돌릴 때예요. 옛 서버는 자기 설정을 그대로 써요
        grep -qx own ~/cutover.overlay || while IFS= read -r l; do
            [ -n "$l" ] || continue
            sed -i "/^${l%%=*}=/d" /tmp/env.new
            echo "$l" >>/tmp/env.new
        done <~/cutover.overlay
        # 새 서버에 이미 붙여 둔 GPU·추가 서버 값은 지키고, DB·Redis는 새 서버의 사설 주소로도 열어요
        grep -qx own ~/cutover.overlay || {
            grep -E '^(GPU|NODE)_[A-Z_]+=.' $E || true
            echo "GPU_LINK_IP=$ME"
        } | while IFS= read -r l; do grep -q "^${l%%=*}=" ~/cutover.overlay || {
            sed -i "/^${l%%=*}=/d" /tmp/env.new
            echo "$l" >>/tmp/env.new
        }; done
        n=$(sed -n 's/^DB_MAX_CONNECTIONS=//p' /tmp/env.new | tail -1)
        ((${n:-100} >= $3)) || echo "DB_MAX_CONNECTIONS=$3" >>/tmp/env.new # 복제본의 연결 한도는 옛 DB보다 작으면 안 돼요
        same=1
        cmp -s /tmp/env.new $E || same=
        install -m 600 /tmp/env.new $E
        rm /tmp/env.new
        [ "$(git rev-parse HEAD)" = $SHA ] || {
            same=
            git fetch -q origin
            git merge -q --ff-only $SHA
        }
        need=
        for i in yuchion-api:local $P-web:latest; do [ "$(docker image inspect -f '{{.Id}}' $i 2>/dev/null)" = "$(peer docker image inspect -f '{{.Id}}' $i)" ] || {
            same=
            need="$need $i"
        }; done
        docker network inspect ${P}_default >/dev/null 2>&1 || c up --no-start --no-build redis
        printf '[Unit]\nAfter=network-online.target docker.service\n[Service]\nUser=ubuntu\nRestart=always\nRestartSec=2\nExecStart=/usr/bin/ssh -N %s -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 -L %s:15432:%s:5432 -L %s:16379:%s:6379 ubuntu@%s\n' "$KEY" $(gw) $1 $(gw) $2 $PEER >/tmp/t
        cmp -s /tmp/t /etc/systemd/system/yc-cut-tunnel.service || {
            sudo install -m 644 /tmp/t /etc/systemd/system/yc-cut-tunnel.service
            sudo systemctl daemon-reload
            sudo systemctl stop yc-cut-tunnel
        }
        sudo systemctl start yc-cut-tunnel
        gate on
        # 이미지로 만든 디스크는 처음 읽는 자리가 아주 느려요. AWS가 채워 주지 않으면(DISK) 뒤에서 통째로 한 번 읽어 둬요(check가 끝났는지 봐요)
        [ $DISK = aws ] || grep -qx own ~/cutover.overlay || [ -e /var/lib/yc-disk-read ] || systemctl is-active -q yc-disk-read || {
            D=/dev/$(lsblk -no PKNAME "$(findmnt -no SOURCE /)")
            sudo systemd-run -q --collect --unit yc-disk-read sh -c "seq 0 64 $(($(lsblk -bdno SIZE $D) / 1048576)) | xargs -P 64 -I{} dd if=$D of=/dev/null bs=1M count=64 skip={} status=none iflag=direct; touch /var/lib/yc-disk-read"
        }
        fresh=
        if [ -z "$same" ] || [ "$(wal)" != 1 ]; then
            fresh=1
            docker rm -f cut-api >/dev/null 2>&1 || true
            c rm -sf >/dev/null 2>&1
        fi
        images() {
            local i=$1
            peer docker save $i | docker load -q
        }
        data() { # DB는 비우고 옛 DB의 실시간 복제본으로 다시 만들어요. 원래 것은 옆에 남겨요
            if [ -n "$fresh" ]; then
                local V=${VOL}_postgres_data/_data
                sudo mv $V $V.before-$(date +%d%H%M%S)
                sudo install -d -o 999 -g 999 -m 700 $V
                for i in 1 2 3 4 5 6; do
                    timeout 2 bash -c "</dev/tcp/$(gw)/15432" 2>/dev/null && break
                    sleep 1
                done
                peer "bash ~/cut_remote.sh src_ready" >/dev/null # 끊긴 옛 복제 자리를 비워요
                PGPASSWORD=$(val POSTGRES_PASSWORD) docker run --rm --network ${P}_default --user 999:999 -e PGPASSWORD -v ${P}_postgres_data:/d --entrypoint pg_basebackup pgvector/pgvector:pg16 -h $(gw) -p 15432 -U $U -D /d -R -X stream -C -S cutover -c fast
                c up -d --no-build --no-deps --wait db redis 2>&1 | tail -1
            fi
            [ "$(repl master_link_status)" = up ] || red replicaof $(gw) 16379
        }
        front() {
            docker start caddy
            (cd ~/jitsi && docker compose up -d 2>&1 | tail -1)
        }
        # 자료 검색 모델(2GB)은 디스크에서 미리 읽어 둬요. 서로 기다릴 일이 없는 것들은 한꺼번에 돌려요
        model() { sudo find ${VOL}_hf_cache/_data -type f -size +50M | while read -r f; do seq 0 64 $(($(sudo stat -c %s "$f") / 1048576)) | sudo xargs -P 32 -I{} dd if="$f" of=/dev/null bs=1M count=64 skip={} status=none; done; }
        names=() pids=()
        go() {
            local n=$1 t=$(date +%s%N)
            shift
            (
                trap - ERR
                "$@" >/tmp/cut.$n 2>&1
                echo "  $n $((($(date +%s%N) - t) / 1000000000))초"
            ) &
            names+=($n) pids+=($!)
        }
        go DB·Redis data
        go 사진 media
        go 앞단·화상 front
        [ -z "$fresh" ] || go 검색모델 model
        for i in $need; do go "이미지-${i%%:*}" images $i; done
        bad=
        for i in "${!pids[@]}"; do wait ${pids[$i]} || {
            bad="$bad ${names[$i]}"
            tail -5 /tmp/cut.${names[$i]} >&2
        }; done
        [ -z "$bad" ] || {
            echo "안 된 것이 있어요:$bad"
            exit 1
        }
        docker inspect -f '{{.State.Running}}' cut-api 2>/dev/null | grep -q true || {
            docker rm -f cut-api >/dev/null 2>&1 || true
            # 읽기 전용 복제본 위에 미리 띄워 둘 API예요. 자료 검색 모델을 먼저 읽어 두고, 시작할 때 밀린 알림장을 고치는 일만 건너뛰어요(정식 API가 해요)
            c run -d --no-deps --name cut-api -p $ME:18001:8000 --entrypoint python api -c 'import app.modules.daily_notes.runner as r, uvicorn; from app.modules.documents import embedding as e; e.enabled() and e._model(); r.requeue_daily_note_drafts = lambda **k: []; uvicorn.run("app.main:app", host="0.0.0.0", port=8000, timeout_keep_alive=130)' >/dev/null
        }
        c up -d --no-build --no-deps web 2>&1 | tail -1
        for i in $(seq 60); do
            docker exec cut-api python -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:8000/health", timeout=3)' 2>/dev/null && break
            [ $i -lt 60 ]
            sleep 2
        done
        sudo sysctl -qw net.ipv4.conf.all.send_redirects=0 net.ipv4.conf.$(nic).send_redirects=0 net.netfilter.nf_conntrack_tcp_be_liberal=1
        sudo install -d -o ubuntu /srv/yuchion-gpu # GPU_LINK_IP가 있으면 deploy.sh가 이 폴더에 새 판을 내보내요. 없으면 배포가 실패해요
        relay on
        caddy_to $ME:18001
        ;; # 정식 API(18000)는 다 뜬 뒤 settle에서만 넣어요. 뜨는 중인 컨테이너의 포트는 연결을 받고 끊어서 쓰기가 502가 돼요
    state_src) # 옛 서버의 지금 상태를 한 줄로 적어요
        echo "sha=$(git rev-parse HEAD) two=$(api2) dirty=$(git status --porcelain | wc -l) lsn=$(db 'SELECT pg_current_wal_flush_lsn()') api=$(curl -fsS -m 3 localhost:18000/health | tr -d '"{} ') rooms=$(busy 18080) deploy=$(pgrep -fc '[t]eam-server/deploy.sh' || true) gate=$(timeout 3 bash -c "</dev/tcp/$PEER/18001" 2>/dev/null && echo open || echo closed)" ;;
    state_dst) # 새 서버의 지금 상태를 한 줄로 적어요. 인자: 옛 DB의 위치
        web() { curl -s -m 5 -o /dev/null -w '%{http_code}' --resolve $1:443:127.0.0.1 https://$1/ || true; }
        echo "sha=$(git rev-parse HEAD) two=$(api2) wal=$(wal) lag=$(db "SELECT greatest(0, pg_wal_lsn_diff('$1', pg_last_wal_replay_lsn()))") redis=$(repl master_link_status) api=$(docker exec cut-api python -c 'from urllib.request import urlopen; print(urlopen("http://127.0.0.1:8000/health", timeout=3).read().decode())' 2>/dev/null | tr -d '"{} \n') web=$(web $WEB) meet=$(web meet.$WEB) read=$(grep -qx own ~/cutover.overlay || [ -e /var/lib/yc-disk-read ] && echo done || echo reading) share=$([ -w /srv/yuchion-gpu ] && [ -x /usr/local/bin/aws ] && echo ok || echo none) disk=$(df --output=pcent / | tail -1 | tr -d ' %')"
        ;;
    catchup) media ;; # 새 서버: 사진을 한 번 더 맞춰요
    detach) detach ;;
    attach) attach ;;
    peek) timeout 3 bash -c "</dev/tcp/$PEER/18001" 2>/dev/null && echo open || echo closed ;; # 옛 서버에서 본 새 API의 문이에요
    drain) # 하던 일은 마치고 새 일은 줄에 남겨요
        exec 9>~/.cutover.drain.lock
        flock 9
        c stop -t 120 beat worker worker-media 2>&1 | tail -1
        ;;
    hold) caddy_to $PEER:18001 127.0.0.1:18002 ;; # 이 순간부터 새 요청은 앞단이 붙잡아요
    quiesce) # 받아 둔 요청이 다 끝나면(6초까지) API를 얼리고 DB를 정상 종료해요. 마지막 위치를 돌려줘요
        t=$(($(date +%s%3N) + 6000))
        while (($(date +%s%3N) < t)) && { [ "$(busy)" != 0 ] || [ "$(db "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND xact_start IS NOT NULL AND pid<>pg_backend_pid()")" != 0 ]; }; do sleep .1; done
        sleep .3
        left=$(busy)
        docker pause $P-api-1 >/dev/null
        at=$(db 'SELECT pg_current_wal_flush_lsn()')
        off=$(repl master_repl_offset)
        docker stop -t 20 $P-db-1 >/dev/null
        echo "$at $off $left"
        ;;
    take) # 새 서버: 끝까지 따라온 것을 확인하고 주인이 돼요. 인자: DB 위치, Redis 위치
        media &
        r=$!
        for i in $(seq 100); do
            ok=$(db "SELECT pg_last_wal_replay_lsn() >= '$1'")
            o=$(repl slave_repl_offset)
            [ "$ok" = t ] && ((o >= $2)) && break
            [ $i -lt 100 ]
            sleep .1
        done
        wait $r
        red replicaof no one >/dev/null
        [ "$(db 'SELECT pg_promote(true, 10)')" = t ]
        sed -i 's/ROLE=dst/ROLE=main/' ~/cutover.vars
        curl -fsS -m 3 -o /dev/null http://$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' cut-api):8000/health
        ;; # 새 API가 정말 답할 때만 문을 열러 가요. 아니면 옛 서버로 돌아가요
    open) gate off ;;
    shut) # 옛 서버로 돌아가기 전에 새 API를 확실히 끝내요. 얼려 놓고 보아 한 건이라도 답했으면 그 글은 새 DB에만 있으니 돌아가지 않아요(3)
        gate on
        docker pause cut-api >/dev/null 2>&1 || true
        n=$(docker logs cut-api 2>&1 | grep -c ' /api/' || true)
        [ $n = 0 ] || {
            docker unpause cut-api >/dev/null 2>&1 || true
            exit 3
        }
        docker kill cut-api >/dev/null 2>&1 || true
        [ "$(docker inspect -f '{{.State.Running}}' cut-api)" = false ]
        ;;
    eip_wait) # 새 서버: 공인 주소가 내 것이 되면 옛 서버의 답이 나를 거쳐 나가게 해요
        for i in $(seq 300); do
            [ "$(curl -s -m 1 https://checkip.amazonaws.com)" = $EIP ] && break
            sleep .1
        done
        peer "bash ~/cut_remote.sh via"
        date +'새 주소로 나가는 것을 확인했어요 %T.%3N'
        ;;
    via)
        sudo ip route replace default via $PEER dev $(nic) table 100
        sudo ip rule add ipproto tcp sport 443 table 100 pref 100
        ;;
    settle) # 새 서버: 일꾼 → 정식 API 순서로 띄우고 앞단을 Caddyfile로 돌려요
        db 'ALTER SYSTEM RESET primary_conninfo' >/dev/null
        db 'ALTER SYSTEM RESET primary_slot_name' >/dev/null
        c up -d --no-build --no-deps worker worker-media beat 2>&1 | tail -1
        c up -d --no-build --wait --wait-timeout 300 2>&1 | tail -1
        caddy_to
        ;;
    bye) # 옛 서버: 남은 연결을 마치고 앱을 다 멈춰요. 다시 켜도 저절로 안 떠요
        docker stop -t 30 caddy >/dev/null
        docker unpause $P-api-1 >/dev/null 2>&1 || true
        docker kill $P-api-1 >/dev/null 2>&1 || true
        c stop -t 20 2>&1 | tail -1
        ;;
    clean) # 새 서버: 미리 띄운 API와 옮길 때만 쓴 길을 치워요
        docker stop -t 30 cut-api >/dev/null 2>&1 || true
        docker rm -f cut-api >/dev/null 2>&1 || true
        gate off
        relay off
        sudo systemctl stop yc-cut-tunnel 2>/dev/null || true
        unhook
        attach
        ;;
    cancel) # 옛 서버: 따라가기를 그만둬요. 복제 자리를 비우지 않으면 옛 DB가 기록을 계속 쌓아요
        db "SELECT pg_terminate_backend(active_pid) FROM pg_replication_slots WHERE slot_name='cutover' AND active" >/dev/null
        for i in $(seq 20); do
            db "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name='cutover' AND NOT active" >/dev/null
            n=$(db "SELECT count(*) FROM pg_replication_slots")
            [ $n = 0 ] && break
            sleep .5
        done
        back off
        unhook
        sed -i '/ cutover-/d' ~/.ssh/authorized_keys
        rm -f ~/.ssh/cutover_key*
        echo "남은 복제 자리 $n · 허용 줄 $(sudo grep -c '# cutover$' ${VOL}_postgres_data/_data/pg_hba.conf || true)"
        resume # 옮기다가 끊긴 뒤에 그만두는 것일 수도 있어요. 다시 켤 목록(cutover.units)을 지우기 전에 켜요
        rm -f ~/cutover.*
        ;;
    left) # 옮길 때 쓴 것이 남았는지 세요
        echo "rules=$( (
            sudo iptables-save
            sudo ip rule
        ) | grep -cE "18001|18002|$PEER|sport 443" || true) tunnel=$(systemctl is-active yc-cut-tunnel || true) spare=$(docker ps -aq --filter name=cut-api | wc -l) slots=$(db 'SELECT count(*) FROM pg_replication_slots') hba=$(sudo grep -c '# cutover$' ${VOL}_postgres_data/_data/pg_hba.conf || true) key=$(ls ~/.ssh/cutover_key 2>/dev/null | wc -l)" ;;
    abort) # 옛 서버: 새 서버가 문을 열기 전에 어긋나면 그대로 이어서 써요. 붙잡힌 요청도 여기서 답해요
        docker start $P-db-1 $P-redis-1 >/dev/null
        for i in $(seq 100); do
            docker exec $P-db-1 pg_isready -q && break
            sleep .1
        done
        docker unpause $P-api-1 >/dev/null 2>&1 || true
        back on
        sleep 2
        caddy_to
        sleep 3
        resume
        ;; # 손님 요청부터 다 답하고 일꾼을 띄워요(같이 띄우면 CPU가 모자라 20초씩 밀려요)
esac
