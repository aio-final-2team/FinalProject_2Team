# shellcheck shell=bash
# backup.sh·restore.sh가 같이 쓰는 Compose 설정이다. 기본값은 deploy.sh와 같다.
# COMPOSE_FILE을 주면 -f 대신 그 파일들을 쓰고, COMPOSE_PROJECT_NAME을 주면 환경 파일 값보다 앞선다.

compose_setup() {
    local env_file=$1 info
    if [[ ! -f "$env_file" ]]; then
        echo "환경 파일이 없어요." >&2
        exit 1
    fi
    compose=(docker compose --env-file "$env_file")
    [[ -n "${COMPOSE_FILE:-}" ]] || compose+=(-f compose.yaml -f infra/team-server/compose.server.yaml)
    "${compose[@]}" config --quiet
    # 설정 JSON에는 비밀값이 들어 있어 화면에 내지 않고 이름만 꺼낸다.
    info=$("${compose[@]}" config --format json | python3 -c '
import json, sys
c = json.load(sys.stdin)
print(c["name"], c["volumes"]["media_data"]["name"], c["services"]["db"]["image"])')
    # shellcheck disable=SC2034  # 불러 쓰는 스크립트가 쓴다.
    read -r project media_volume tool_image <<< "$info"
}

db_sh() {
    "${compose[@]}" exec -T db sh -c "$1"
}

# 백업 키는 호스트 셸에만 둔다. PII 키·Compose 환경·프로세스 인자로 전달하지 않는다.
backup_key_check() {
    local key=${BACKUP_KEY:-}
    if [[ ${#key} -lt 32 || "$key" == *$'\n'* || "$key" == *$'\r'* ]]; then
        echo "BACKUP_KEY에 줄바꿈 없는 별도 무작위 키(32자 이상)를 넣어 주세요." >&2
        return 1
    fi
    command -v gpg >/dev/null || { echo "설치된 gpg가 필요해요." >&2; return 1; }
}

backup_crypt() (
    # 사용자 GPG 설정·키 캐시와 격리하고, 키는 익명 파이프의 FD로만 전달한다.
    umask 077
    crypto_home=$(mktemp -d)
    trap 'rm -rf "$crypto_home"' EXIT
    options=(--no-options --homedir "$crypto_home" --batch --yes --no-symkey-cache
             --pinentry-mode loopback --passphrase-fd 3 --output -)
    if [[ "$1" == encrypt ]]; then
        gpg "${options[@]}" --symmetric --cipher-algo AES256 --compress-algo none --force-mdc 3<<< "$BACKUP_KEY"
    else
        gpg "${options[@]}" --status-fd 4 --decrypt 3<<< "$BACKUP_KEY" 4>"$crypto_home/status" || exit $?
        # 종료 코드만으로는 비암호화 OpenPGP도 통과한다. 대칭 AES256과 무결성 완료를 함께 요구한다.
        python3 - "$crypto_home/status" <<'PY'
from pathlib import Path
import sys

status = [line.split()[1:] for line in Path(sys.argv[1]).read_text().splitlines()
          if line.startswith("[GNUPG:] ")]
tags = {row[0] for row in status if row}
info = [row[1:] for row in status if row and row[0] == "DECRYPTION_INFO"]
valid = len(info) == 1 and len(info[0]) >= 3 and info[0][1] == "9"
valid = valid and ("GOODMDC" in tags or info[0][2] in {"1", "2", "3"})
if not valid or not {"NEED_PASSPHRASE_SYM", "DECRYPTION_OKAY"} <= tags:
    sys.exit("인증된 대칭 암호화 백업이 필요해요.")
PY
    fi
)

backup_db_sh() {
    # libpq의 PGDATABASE 환경 변수는 URL을 해석하지 않는다. 비밀번호는 argv 없이 환경으로만 넘긴다.
    "${compose[@]}" config --format json | python3 -c '
import json, os, subprocess, sys
from urllib.parse import unquote, urlsplit
raw = json.load(sys.stdin)["services"]["db"]["environment"].get("DB_BACKUP_URL", "")
try:
    u = urlsplit(raw)
    valid = u.scheme == "postgresql" and u.username == "yuchion_backup" and u.hostname and u.path.strip("/")
    values = dict(PGHOST=u.hostname or "", PGPORT=str(u.port or 5432), PGUSER=u.username or "",
                  PGPASSWORD=unquote(u.password or ""), PGDATABASE=unquote(u.path.lstrip("/")))
except ValueError:
    valid = False
if not valid or u.query or u.fragment:
    sys.exit("DB_BACKUP_URL에 yuchion_backup의 PostgreSQL 주소가 필요해요.")
args = [*sys.argv[2:], "exec", "-T"]
for name in values:
    args += ["-e", name]
sys.exit(subprocess.run([*args, "db", "sh", "-c", sys.argv[1]],
                        env={**os.environ, **values}, check=False).returncode)
' "$1" "${compose[@]}"
}
