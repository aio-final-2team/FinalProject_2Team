#!/usr/bin/env bash
# 백업 폴더 하나로 DB와 사진을 되돌리고, 백업 뒤에 지우거나 좁힌 것을 다시 적용한다.
# 기본은 할 일만 출력한다. --yes를 붙여야 실행한다. 각 단계는 실패하면 거기서 멈춘다.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
source infra/backup/common.sh
umask 077
BACKUP_KEY=${BACKUP_KEY:-}
backup_key_check

yes=0
args=()
for arg in "$@"; do
    if [[ "$arg" == --yes ]]; then yes=1; else args+=("$arg"); fi
done
if (( ${#args[@]} < 1 || ${#args[@]} > 2 )); then
    echo "사용법: restore.sh <백업 폴더> [환경 파일] [--yes]  (REAPPLY_FILE로 이미 뽑은 JSON을 쓰고, SKIP_EXPORT=1로 2단계를 건너뛰어요)" >&2
    exit 2
fi
backup=${args[0]%/}
compose_setup "${args[1]:-infra/team-server/.env.server}"
(cd "$backup" && python3 -c '
import json, re
m = json.load(open("meta.json"))
if m.get("encryption") != "gpg-aes256" or set(m["sha256"]) != {"db.sql.gz.gpg", "media.tar.gz.gpg"}:
    raise ValueError("암호화 백업 파일 목록이 필요해요.")
if any(not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d) for d in m["sha256"].values()):
    raise ValueError("SHA-256 형식이 달라요.")
print("\n".join(f"{d}  {n}" for n, d in m["sha256"].items()))' \
    | sha256sum --check --quiet) || { echo "백업 폴더의 파일이 meta.json과 달라요." >&2; exit 1; }
since=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["created_at"])' "$backup/meta.json")
reapply=${REAPPLY_FILE:-$backup/reapply-$(date -u +%Y%m%dT%H%M%SZ).json.gpg}
# DB를 지운 뒤에야 없는 파일을 알게 되지 않도록 먼저 확인한다.
[[ -z "${REAPPLY_FILE:-}" || -f "$REAPPLY_FILE" ]] || { echo "REAPPLY_FILE이 없어요." >&2; exit 1; }
# GPG는 인증 태그 확인 전에도 바이트를 내보낸다. 파괴적 작업 전에 끝까지 검증한다.
backup_crypt decrypt < "$backup/db.sql.gz.gpg" | gzip -t
backup_crypt decrypt < "$backup/media.tar.gz.gpg" | tar -tzf - >/dev/null
if [[ -n "${REAPPLY_FILE:-}" ]]; then
    backup_crypt decrypt < "$reapply" | python3 apps/api/app/maintenance/reapply_schema.py
    if (( yes )); then chmod 600 "$reapply"; fi
fi
running=()
maint=("${compose[@]}" run --rm --no-deps -T --entrypoint python api -m)

step() {
    echo "== $1"
    if (( yes )); then "${@:2}"; fi
}

export_changes() {
    if [[ -n "${REAPPLY_FILE:-}" ]]; then
        echo "이미 뽑아 둔 파일을 써요."
    elif [[ "${SKIP_EXPORT:-}" == 1 ]]; then
        reapply=
        echo "SKIP_EXPORT=1이라 건너뛰어요. 백업 뒤에 지운 글·기억은 다시 닫히지 않아요." >&2
    else
        local partial
        partial=$(mktemp "$reapply.XXXXXX.partial")
        if ! "${maint[@]}" app.maintenance.after_restore export --since "$since" | backup_crypt encrypt > "$partial"; then
            rm -f "$partial"
            return 1
        fi
        if ! backup_crypt decrypt < "$partial" | python3 apps/api/app/maintenance/reapply_schema.py; then
            rm -f "$partial"
            return 1
        fi
        chmod 600 "$partial"
        mv "$partial" "$reapply"
        echo "뽑았어요."
    fi
}

stop_services() {
    local services service
    services=$("${compose[@]}" ps --services --status running)
    while read -r service; do
        case "$service" in api|worker|beat) running+=("$service");; esac
    done <<< "$services"
    if (( ${#running[@]} )); then "${compose[@]}" stop "${running[@]}"; fi
}

restore_db_sh() {
    local status=0
    db_sh "$@" 2> >(python3 -c '
import re, sys
diagnostic = sys.stdin.read()
codes = set(re.findall(r"(?:ERROR|FATAL):\s+([0-9A-Z]{5})(?:\s|$)", diagnostic))
if diagnostic:
    print("DB 진단 SQLSTATE=" + (",".join(sorted(codes)) or "unavailable"), file=sys.stderr)
') || status=$?
    if (( status )); then
        echo "DB 복원에 실패했어요. DB 접속과 백업을 확인해 주세요." >&2
    fi
    return "$status"
}

restore_data() {
    restore_db_sh 'psql -v VERBOSITY=sqlstate -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" \
        -c "CREATE DATABASE \"$POSTGRES_DB\" OWNER \"$POSTGRES_USER\""'
    "${maint[@]}" app.maintenance.bootstrap_roles
    backup_crypt decrypt < "$backup/db.sql.gz.gpg" | gunzip \
        | restore_db_sh 'psql -q -v VERBOSITY=sqlstate -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
    backup_crypt decrypt < "$backup/media.tar.gz.gpg" \
        | docker run --rm -i -v "$media_volume:/media" --entrypoint sh "$tool_image" \
            -c 'find /media -mindepth 1 -delete && tar -C /media -xzf -'
}

start_services() {
    if (( ${#running[@]} )); then "${compose[@]}" start "${running[@]}"; else echo "멈춘 서비스가 없어 켤 것도 없어요."; fi
}

reapply_changes() {
    # 복원한 덤프가 옛 판이어도 지금 코드의 표에 적용하도록 마이그레이션을 먼저 올린다.
    "${maint[@]}" app.maintenance.bootstrap_roles --upgrade
    if [[ -n "$reapply" ]]; then
        backup_crypt decrypt < "$reapply" | "${maint[@]}" app.maintenance.after_restore apply -
    fi
}

echo "백업을 확인했어요."
if (( yes )); then "${maint[@]}" app.maintenance.bootstrap_roles --check; fi
if (( yes )) && [[ -z "${REAPPLY_FILE:-}" && "${SKIP_EXPORT:-}" != 1 ]]; then
    restore_db_sh 'psql -v VERBOSITY=sqlstate -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT 1 FROM alembic_version"' >/dev/null \
        || { echo "지금 DB를 읽을 수 없어 멈춰요. DB를 잃었을 때만 SKIP_EXPORT=1을 써요." >&2; exit 1; }
fi
if [[ "${SKIP_EXPORT:-}" == 1 ]]; then export_note="SKIP_EXPORT=1이라 건너뜀"; else export_note="못 읽으면 멈춤, SKIP_EXPORT=1이면 건너뜀"; fi
step "1. 실행 중 서비스 기록·api·worker·beat 쓰기 정지" stop_services
step "2. 지금 DB에서 백업 뒤 변경 뽑기 ($export_note)" export_changes
step "3. DB와 사진 볼륨 복원" restore_data
step "4. 마이그레이션과 복원 뒤 다시 적용" reapply_changes
step "5. 고아 사진 파일 정리" "${maint[@]}" app.maintenance.media_sweep --apply --min-age 0
step "6. 1단계에서 멈춘 서비스 다시 켬" start_services
if (( ! yes )); then echo "할 일만 보였어요. 실행하려면 --yes를 붙여요."; fi
