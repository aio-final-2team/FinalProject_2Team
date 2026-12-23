#!/usr/bin/env bash
# 백업 폴더 하나로 DB와 사진을 되돌리고, 백업 뒤에 지우거나 좁힌 것을 다시 적용한다.
# 기본은 할 일만 출력한다. --yes를 붙여야 실행한다. 각 단계는 실패하면 거기서 멈춘다.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
source infra/backup/common.sh

yes=0
args=()
for arg in "$@"; do
    if [[ "$arg" == --yes ]]; then yes=1; else args+=("$arg"); fi
done
if (( ${#args[@]} < 1 || ${#args[@]} > 2 )); then
    echo "사용법: $0 <백업 폴더> [환경 파일] [--yes]  (REAPPLY_FILE로 이미 뽑은 JSON을 쓰고, SKIP_EXPORT=1로 2단계를 건너뛰어요)" >&2
    exit 2
fi
backup=${args[0]%/}
compose_setup "${args[1]:-infra/team-server/.env.server}"
(cd "$backup" && python3 -c '
import json; print("\n".join(f"{d}  {n}" for n, d in json.load(open("meta.json"))["sha256"].items()))' \
    | sha256sum --check --quiet) || { echo "백업 폴더의 파일이 meta.json과 달라요: $backup" >&2; exit 1; }
since=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["created_at"])' "$backup/meta.json")
reapply=${REAPPLY_FILE:-$backup/reapply-$(date -u +%Y%m%dT%H%M%SZ).json}
# DB를 지운 뒤에야 없는 파일을 알게 되지 않도록 먼저 확인한다.
[[ -z "${REAPPLY_FILE:-}" || -f "$REAPPLY_FILE" ]] || { echo "REAPPLY_FILE이 없어요: $REAPPLY_FILE" >&2; exit 1; }
# 복원하다 만 DB에서 다시 뽑으면 그사이 지운 것이 빠져요.
made=$(find "$backup" -maxdepth 1 -name 'reapply-*.json' | sort | tail -1)
if [[ -n "$made" && -z "${REAPPLY_FILE:-}" && "${SKIP_EXPORT:-}" != 1 ]]; then
    echo "지난번에 뽑아 둔 파일이 있어 멈춰요. 하다 만 복원이면 REAPPLY_FILE=$made 를 붙여 다시 돌려요. 끝난 복원의 파일이면 다른 폴더로 옮기고 다시 돌려요." >&2
    exit 1
fi
stopped=() running=()
maint=("${compose[@]}" run --rm --no-deps -T --entrypoint python api -m)

step() {
    echo "== $1"
    if (( yes )); then "${@:2}"; fi
}

export_changes() {
    if [[ -n "${REAPPLY_FILE:-}" ]]; then
        echo "이미 뽑아 둔 파일을 써요: $reapply"
    elif [[ "${SKIP_EXPORT:-}" == 1 ]]; then
        reapply=
        echo "SKIP_EXPORT=1이라 건너뛰어요. 백업 뒤에 지운 글·기억은 다시 닫히지 않아요." >&2
    elif db_sh 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT 1 FROM alembic_version"' >/dev/null 2>&1; then
        "${maint[@]}" app.maintenance.after_restore export --since "$since" > "$reapply.partial"
        mv "$reapply.partial" "$reapply"
        echo "뽑았어요: $reapply"
    else
        echo "지금 DB를 읽을 수 없어 멈춰요. 이대로 복원하면 백업 뒤에 지운 글·기억이 다시 열려요." >&2
        echo "DB가 잠깐 안 뜬 거면 db를 살린 뒤 다시 돌려요. DB를 통째로 잃었으면 SKIP_EXPORT=1을 붙여요." >&2
        exit 1
    fi
}

stop_services() {
    local names='api2?|worker|worker-media|beat'
    mapfile -t stopped < <("${compose[@]}" ps -a --services | grep -xE "$names" || true)
    mapfile -t running < <("${compose[@]}" ps --services --status running --status restarting | grep -xE "$names" || true)
    # 2단계까지는 아무것도 바꾸지 않아요. 거기서 멈추면 돌던 서비스를 다시 켜고 끝내요.
    trap 'if (( ${#running[@]} )); then "${compose[@]}" start "${running[@]}"; fi' EXIT
    if (( ${#stopped[@]} )); then "${compose[@]}" stop "${stopped[@]}"; fi
}

restore_data() {
    db_sh 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" \
        -c "CREATE DATABASE \"$POSTGRES_DB\" OWNER \"$POSTGRES_USER\""'
    gunzip -c "$backup/db.sql.gz" | db_sh 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
    docker run --rm -i -v "$media_volume:/media" --entrypoint sh "$tool_image" \
        -c 'find /media -mindepth 1 -delete && tar -C /media -xzf -' < "$backup/media.tar.gz"
}

start_services() {
    if (( ${#stopped[@]} )); then "${compose[@]}" start "${stopped[@]}"; else echo "만들어 둔 서비스가 없어 켤 것도 없어요."; fi
}

reapply_changes() {
    # 복원한 덤프가 옛 판이어도 지금 코드의 표에 적용하도록 마이그레이션을 먼저 올린다.
    "${compose[@]}" run --rm --no-deps -T --entrypoint python api -m alembic -c apps/api/alembic.ini upgrade head
    if [[ -n "$reapply" ]]; then "${maint[@]}" app.maintenance.after_restore apply - < "$reapply"; fi
}

if (( yes )); then source infra/team-server/lock.sh; fi # 배포가 돌고 있으면 끝나기를 기다려요
if (( yes )) && [[ -e ${GPU_SHARE_DIR:-/srv/yuchion-gpu}/ready || -e ${NODE_SHARE_DIR:-/srv/yuchion-node}/ready ]]; then
    echo "GPU 서버나 추가 서버의 일꾼이 복원 중에 DB에 쓸 수 있어 멈춰요. infra/gpu-worker/share.sh pause를 먼저 실행하고, 복원이 끝나면 publish로 되살려요." >&2
    exit 1
fi
echo "백업 $backup (시각 $since) → 프로젝트 $project"
if [[ "${SKIP_EXPORT:-}" == 1 ]]; then export_note="SKIP_EXPORT=1이라 건너뜀"; else export_note="못 읽으면 멈춤, SKIP_EXPORT=1이면 건너뜀"; fi
step "1. api·api2·worker·worker-media·beat 멈춤" stop_services
step "2. 지금 DB에서 백업 뒤 변경 뽑기 ($export_note)" export_changes
trap - EXIT
step "3. DB와 사진 볼륨 복원" restore_data
step "4. 마이그레이션과 복원 뒤 다시 적용" reapply_changes
step "5. 고아 사진 파일 정리" "${maint[@]}" app.maintenance.media_sweep --apply --min-age 0
step "6. 1단계에서 멈춘 서비스 다시 켬" start_services
if (( ! yes )); then echo "할 일만 보였어요. 실행하려면 --yes를 붙여요."; fi
