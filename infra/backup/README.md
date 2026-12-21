# infra/backup

팀 서버의 DB와 사진 파일을 폴더 하나에 백업하고, 그 폴더로 다시 복원하는 스크립트가 들어 있어요.
두 스크립트는 저장소 루트로 옮겨 가서 실행되고, 환경 파일과 Compose 파일은 배포 스크립트(`infra/team-server/deploy.sh`)와 같은 것을 기본값으로 써요.
정기 실행은 아직 예약해 두지 않았어요. 주기와 보관 개수가 정해지면 여기에 적을게요.

호스트에 이미 설치된 `gpg`를 사용해요. 실행할 셸에 PII 키와 별개인 무작위 `BACKUP_KEY`(32자 이상,
줄바꿈 없음)를 먼저 넣어 주세요. 예를 들어 비밀 보관소에서 가져오거나 `read -rs BACKUP_KEY; export BACKUP_KEY`로
입력해요. 키를 명령 인자나 로그에 쓰지 않고, 키 사본은 백업과 분리해 보관해요. 백업·복원 모두 키가 없으면 실패해요.
Compose 환경 파일은 셸로 실행하지 않으므로 거기에 적은 BACKUP_KEY를 자동으로 읽지는 않아요.
DB 컨테이너는 환경 파일의 `DB_BACKUP_URL`을 받고, 덤프·판 조회는 그 주소의 `yuchion_backup` 읽기 전용 계정으로 해요.
복원 때 DB 재생성과 덤프 적용은 기존 DB 관리 계정, 마이그레이션은 `DB_MIGRATION_URL`, 변경 재적용은 앱 계정을 써요.

아래 예시의 `compose`는 `docker compose --env-file infra/team-server/.env.server -f compose.yaml -f infra/team-server/compose.server.yaml`을 줄여 쓴 거예요.

## 백업

```sh
infra/backup/backup.sh                        # 환경 파일 기본값: infra/team-server/.env.server
BACKUP_KEEP=14 infra/backup/backup.sh "$SERVER_ENV_FILE"
```

실행하면 `backups/<UTC 시각>/` 폴더가 하나 생겨요.

| 파일 | 내용 |
| --- | --- |
| `db.sql.gz.gpg` | `db` 컨테이너에서 받은 SQL을 gzip → GPG AES-256 순서로 바로 암호화한 파일 |
| `media.tar.gz.gpg` | 읽기 전용 사진 볼륨(`media_data`)의 tar.gz 스트림을 바로 암호화한 파일 |
| `meta.json` | 시작 시각(`created_at`), git 커밋, alembic 판, Compose 프로젝트 이름, `encryption=gpg-aes256`, 두 **암호문** 파일의 sha256 |

- 백업을 받는 동안에는 `<시각>.partial` 폴더에 쓰다가, 다 받으면 이름을 바꿔요. 중간에 실패하면 그 폴더는 지워요.
- 다 받은 폴더가 `BACKUP_KEEP`(기본 7)개를 넘으면 오래된 것부터 지워요.
- 백업을 다른 곳에 두고 싶으면 `BACKUP_DIR`을 지정해요. `backups/`는 Git에서 제외돼 있어서 배포 스크립트의 변경 검사에 걸리지 않아요.
- Compose 프로젝트 이름은 환경 파일의 `COMPOSE_PROJECT_NAME`을 따라요. 셸에서 같은 변수를 지정하면 그 값이 우선해요. Compose 파일을 바꾸려면 `COMPOSE_FILE`을 지정하면 돼요.
- 백업 폴더에는 아이 사진과 DB 전체가 들어 있어서 소유자만 읽을 수 있게 만들어요. 서버 밖으로 옮길 때도 같은 수준으로 다뤄 주세요.
- 평문 임시 파일을 만들지 않아요. 새 폴더는 700, 암호문·메타 파일은 600이에요. 기존 평문 백업은 자동 변환하지 않으며
  이 복원 스크립트는 거부해요. 기존 사본을 별도 암호화하고 평문 사본의 보관·폐기를 확인해 주세요.

## 복원

```sh
infra/backup/restore.sh backups/<시각>               # 할 일만 보여 줘요
infra/backup/restore.sh backups/<시각> --yes         # 실제로 복원해요
infra/backup/restore.sh backups/<시각> "$SERVER_ENV_FILE" --yes
SKIP_EXPORT=1 infra/backup/restore.sh backups/<시각> --yes   # 지금 DB를 통째로 잃었을 때만
```

복원을 시작하기 전에 암호문 sha256·GPG 무결성·gzip/tar 형식을 끝까지 확인해요. 잘못된 키나 변조가 있으면
서비스를 멈추거나 DB·미디어를 지우기 전에 실패해요. `REAPPLY_FILE`도 먼저 복호화하고 버전·필수 목록·행 자료형·UUID·양의 bigint ID·시간대 있는 시각을 검사해요. 대칭 복호화 성공과 MDC/AEAD 무결성 상태가 없는 OpenPGP 입력은 거부해요.
그다음 아래 순서대로 진행하며 어느 단계든 실패하면 멈춰요. 할 일만 보는 실행도 같은 사전 검사를 해요.

1. 실행 중인 api·worker·beat 목록을 기록하고 멈춰 쓰기를 정지해요. 웹과 DB는 그대로 둬요. 외부 DB 쓰기 도구·예약 배포도 운영자가 먼저 멈춰야 해요.
2. 정지한 시점의 삭제 이력을 한 읽기 스냅샷으로 뽑아 `reapply-<지금 시각>.json.gpg`에 600으로 저장하고 구조까지 검증해요. 현재 DB 접속은 서비스 중지 전에 미리 확인해요. DB를 통째로 잃어서 기록이 없을 때만 `SKIP_EXPORT=1`로 건너뛰어요.
3. DB를 다시 만들고 `app.maintenance.bootstrap_roles`로 역할·비밀번호·현재 DB의 로그 설정을 준비한 뒤 덤프를 적재해요. 사진 볼륨도 비운 뒤 백업 파일로 채워요.
4. 마이그레이션을 올린 다음, 2단계에서 뽑아 둔 변경을 복원한 DB에 다시 적용해요.
5. 고아 사진 파일을 지워요.
6. 1단계에서 기록한 서비스만 다시 켜요. 원래 멈춰 있던 서비스는 켜지 않아요.

어느 단계든 실패하면 자동 재기동하지 않아요. 2단계를 마친 뒤 실패했다면 `REAPPLY_FILE=<2에서 만든 파일>`을 지정해 다시 실행해요. 이미 멈춘 서비스는 재시도의 기록에 없으므로 복원·검사 성공 뒤 필요한 서비스만 직접 켜요.

## 복원 뒤 다시 적용

덤프에는 백업 시각까지의 상태만 담겨요. 그래서 백업 뒤에 글을 지우거나 숨기고, 기억을 지우고, 퇴소 처리를 했더라도 복원하면 그 변경이 모두 사라져요. 이렇게 다시 열린 것들을 `after_restore`가 도로 닫아요. 보통은 `restore.sh`가 4단계에서 부르지만 따로 실행해도 돼요.

```sh
# 저장소 루트의 bash에서, 위 BACKUP_KEY 환경을 먼저 준비해요.
set -o pipefail
umask 077
source infra/backup/common.sh
backup_key_check
# 외부 쓰기도 막고 api·worker·beat를 멈춘 뒤 실행해요. 평문을 디스크에 쓰지 않아요.
compose stop api worker beat
compose run --rm --no-deps -T --entrypoint python api -m app.maintenance.after_restore export --since <meta.json의 created_at> \
  | backup_crypt encrypt > reapply.json.gpg
# 복원한 DB에서: 인증 검사를 먼저 끝내고, 다시 풀어 적용해요.
backup_crypt decrypt < reapply.json.gpg | python3 apps/api/app/maintenance/reapply_schema.py
backup_crypt decrypt < reapply.json.gpg | compose run --rm --no-deps -T --entrypoint python api -m app.maintenance.after_restore apply -
```

| 되살아나는 것 | export가 찾는 곳 |
| --- | --- |
| 지운 글 | `feed_posts.deleted_at` |
| 숨긴 글 | `feed_post_hidden` 이력 |
| 지운 기억 | `memories.deleted_at` |
| 퇴소 | `detail.withdrawn`이 있는 `photo_scope_changed` 이력 |
| 피드 이력 행 | 위 세 종류의 이력 행 그대로 |

이력에 찍히는 시각은 트랜잭션이 시작된 시각이에요. 백업 직전에 시작해서 덤프 뒤에 커밋된 변경까지 잡아야 하니까, 백업 시각보다 10분 앞부터 살펴봐요.
새 export는 `version=1`을 넣어요. 버전 없는 옛 파일도 읽고, 옛 파일의 선택 목록(`comments_deleted`·`records_deleted`·`accounts_withdrawn`·`orgs_purged`) 생략을 허용해요.
`apply`는 이미 닫힌 행을 건너뛰고, 시각과 내용이 같은 이력도 다시 넣지 않아요. 두 번 실행해도 결과가 같은 건 그래서예요. 옛 공개 범위 이력은 보존하지만 사진 권한에는 쓰지 않고, 옛 JSON의 photo_scopes도 다시 적용하지 않아요.
복원한 DB에 없는 글, 아이, 기억은 건너뛰어요. 퇴소는 이력을 남기지 않고 같은 작업을 다시 돌린 뒤, 이력에는 원래 행을 그대로 넣어요.
이 단계에서는 파일을 지우지 않으니, 이어서 사진 정리를 돌려 주세요.

## 사진 정리 (고아 파일)

```sh
compose exec -T api python -m app.maintenance.media_sweep            # 총 개수만 보여 줘요
compose exec -T api python -m app.maintenance.media_sweep --apply    # 지워요
```

`MEDIA_DIR`에 있는 파일 가운데, 지우지 않은 글의 `feed_photos.storage_path` 어디에도 없는 파일을 고아로 봐요.
피드 사진은 사진 폴더 바로 아래에만 저장돼서, 그 자리의 파일만 봐요. 모의 모드의 `mock/`이나 다른 기능이 쓰는 하위 폴더(예: 성장 영상 `videos/`)는 들여다보지 않고, 링크도 건너뛰어요. 생긴 지 10분이 안 된 파일도 건너뛰는데, 올리는 중인 사진을 지우지 않으려고 그래요. 이 기준은 `--min-age`로 정하고 단위는 초예요.
지울 경로가 `MEDIA_DIR` 밖을 가리키면 지우지 않고 거부해요.

## 퇴소 관리 작업

```sh
compose exec -T api python -m app.maintenance.withdraw_child <child_id>            # 할 일만 보여 줘요
compose exec -T api python -m app.maintenance.withdraw_child <child_id> --apply    # 실행해요
```

DB 설계서의 '아이가 퇴소할 때'에 나오는 네 단계를 한 트랜잭션에서 처리해요. 보호자 연결을 끝내고, 얼굴 모음·자동 태그·후보를 지우고, 그 아이만 찍힌 사진을 지우고, 기억을 비워요.
사진 파일은 커밋한 뒤에 지워요. 다른 아이와 함께 찍힌 수동 태그 사진은 지우지 않고 같은 반 고정 규칙으로 보여 줘요. 보호자 계정을 끄는 일(`users.is_active = false`)은 이 작업에서 하지 않아요.
처리 기록은 `photo_scope_changed` 이력 한 줄로 남고, `detail`에 `withdrawn: true`와 지운 사진 ID가 들어가요. 이미 퇴소 처리가 끝난 아이에게 다시 돌려도 아무것도 바뀌지 않아요.

데모 시드 아이를 퇴소 처리하면 `SEED_DEMO`가 켜진 API가 다시 떠도 되돌아오지 않아요. 시드가 `withdrawn` 이력이 있는 아이에게는 보호자 연결, 그 아이가 태그된 사진을 다시 넣지 않아서예요.

새 DB 볼륨의 `SKIP_EXPORT=1` 복원도 `DB_BOOTSTRAP_URL`(현재 DB 이름의 슈퍼유저 주소)과 다섯 `DB_*_PASSWORD`가 필요해요. `--yes` 실행 전 관리자 접속·비밀번호를 검사하고, 덤프 적재 전에 역할을 멱등 준비해요. 복원 후 관리자 주소를 환경에서 제거해요. 이전 revision 백업의 마이그레이션도 이 관리자 자격으로 실행하므로 `0060`에서 역할 생성 권한 부족으로 중단되지 않아요. `0061` 모니터링 역할은 팀원이 만들고 같은 관리자 자격이 필요해요.

관리 도구 미리보기는 ID·이름·경로 없이 대상 수·표별 행 수·파일 수를 출력해요. `media_sweep`은 총 고아 파일 수 한 줄만 출력해요. 복원 psql 실패는 입력·SQL 원문 없이 SQLSTATE와 고정 안내를 출력하고 종료 코드를 유지해요.
