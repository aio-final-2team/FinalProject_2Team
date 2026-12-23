# infra/backup

팀 서버의 DB와 사진 파일을 폴더 하나에 백업하고, 그 폴더로 다시 복원하는 스크립트가 들어 있어요.
두 스크립트는 저장소 루트로 옮겨 가서 실행되고, 환경 파일과 Compose 파일은 배포 스크립트(`infra/team-server/deploy.sh`)와 같은 것을 기본값으로 써요.
정기 실행은 아직 예약해 두지 않았어요. 주기와 보관 개수가 정해지면 여기에 적을게요.

아래 예시의 `compose`는 `infra/team-server/compose.sh`를 줄여 쓴 거예요.

## 백업

```sh
infra/backup/backup.sh                        # 환경 파일 기본값: infra/team-server/.env.server
BACKUP_KEEP=14 infra/backup/backup.sh "$SERVER_ENV_FILE"
```

실행하면 `backups/<UTC 시각>/` 폴더가 하나 생겨요.

| 파일 | 내용 |
| --- | --- |
| `db.sql.gz` | `db` 컨테이너에서 받은 `pg_dump` |
| `media.tar.gz` | 사진 볼륨(`media_data`)을 읽기 전용으로 붙인 임시 컨테이너에서 묶은 파일 |
| `meta.json` | 덤프를 시작하기 직전 시각(`created_at`), git 커밋, alembic 판, Compose 프로젝트 이름, 두 파일의 sha256 |

- 배포나 복원이 돌고 있으면 끝날 때까지 5분까지 기다렸다가 받아요. DB와 사진이 바뀌는 도중에 받으면 둘이 어긋난 백업이 돼요.
- 서비스를 켜 둔 채 받아요. 사진을 묶는 사이에 올라오거나 지워진 사진이 있어도 실패하지 않아요. DB를 먼저 받으니 그 뒤에 올라온 사진은 이번 백업에 없어도 맞아요.
- 백업을 받는 동안에는 `<시각>.partial` 폴더에 쓰다가, 다 받으면 이름을 바꿔요. 중간에 실패하면 그 폴더는 지워요.
- 다 받은 폴더가 `BACKUP_KEEP`(기본 7)개를 넘으면 오래된 것부터 지워요.
- 백업을 다른 곳에 두고 싶으면 `BACKUP_DIR`을 지정해요. `backups/`는 Git에서 제외돼 있어서 배포 스크립트의 변경 검사에 걸리지 않아요.
- Compose 프로젝트 이름은 환경 파일의 `COMPOSE_PROJECT_NAME`을 따라요. 셸에서 같은 변수를 지정하면 그 값이 우선해요. Compose 파일을 바꾸려면 `COMPOSE_FILE`을 지정하면 돼요.
- 백업 폴더에는 아이 사진과 DB 전체가 들어 있어서 소유자만 읽을 수 있게 만들어요. 서버 밖으로 옮길 때도 같은 수준으로 다뤄 주세요.

## 복원

```sh
infra/backup/restore.sh backups/<시각>               # 할 일만 보여 줘요
infra/backup/restore.sh backups/<시각> --yes         # 실제로 복원해요
infra/backup/restore.sh backups/<시각> "$SERVER_ENV_FILE" --yes
SKIP_EXPORT=1 infra/backup/restore.sh backups/<시각> --yes   # 지금 DB를 통째로 잃었을 때만
```

복원을 시작하기 전에 두 파일의 sha256을 `meta.json`에 적힌 값과 맞춰 봐요. 그다음 아래 순서대로 진행하는데, 어느 단계에서든 실패하면 그 자리에서 멈춰요.

1. api, api2, worker, worker-media, beat를 멈춰요. 웹과 DB는 그대로 둬요. 먼저 멈춰야 변경을 뽑은 뒤에 지운 글이 빠지지 않아요.
2. 지금 DB에서 백업 시각 이후의 변경을 뽑아서 `backups/<시각>/reapply-<지금 시각>.json`에 저장해요. 지금 DB를 읽을 수 없으면 돌던 서비스를 다시 켜고 멈춰요. 이 기록 없이 그대로 복원하면 백업 뒤에 지운 글과 기억이 다시 열리기 때문이에요. DB를 통째로 잃어서 다시 적용할 기록이 없을 때만 `SKIP_EXPORT=1`을 붙여 이 단계를 건너뛰어요.
3. DB를 지우고 덤프로 다시 만들어요. 사진 볼륨도 비운 뒤 백업 파일로 채워요.
4. 마이그레이션을 올린 다음, 2단계에서 뽑아 둔 변경을 복원한 DB에 다시 적용해요.
5. 고아 사진 파일을 지워요.
6. 1단계에서 멈춘 서비스를 다시 켜요. 하다 만 복원을 다시 돌려서 이미 멈춰 있던 때에도 켜요. 손으로 복원할 때도 **DB와 사진을 같은 백업으로 맞춘 뒤에 beat를 켜요.** 매일 05:40에 도는 정리가 DB에 없는 사진 파일을 지우기 때문에, DB만 옛것이면 그 뒤에 올린 사진이 지워져요.

**배포·백업·복원은 한 번에 하나만 돌아요.** 배포가 도는 중에 복원을 시작하면(또는 그 반대면) 앞의 것이 끝날 때까지 5분까지 기다렸다가 시작해요. 그래도 안 끝나면 아무것도 바꾸지 않고 멈춰요. 백업이나 복원이 5분 넘게 걸리는 동안 머지된 PR은 자동 배포가 실패로 끝나니, 끝난 뒤에 `infra/team-server/deploy.sh`를 한 번 돌려요.

2단계를 마친 뒤에 실패했다면 다시 실행할 때 `REAPPLY_FILE=<2에서 만든 파일>`을 지정해 주세요. 그래야 복원하다 만 DB에서 변경을 다시 뽑지 않아요. 잊으면 스크립트가 파일 이름을 알려 주고 멈춰요. 이미 끝난 복원의 파일이라면 다른 폴더로 옮기고 다시 돌려요.

## 복원 뒤 다시 적용

덤프에는 백업 시각까지의 상태만 담겨요. 그래서 백업 뒤에 글을 지우거나 숨기고, 기억을 지우고, 퇴소 처리를 했더라도 복원하면 그 변경이 모두 사라져요. 이렇게 다시 열린 것들을 `after_restore`가 도로 닫아요. 보통은 `restore.sh`가 4단계에서 부르지만 따로 실행해도 돼요.

```sh
# 복원하기 전, 지금 DB에서
compose exec -T api python -m app.maintenance.after_restore export --since <meta.json의 created_at> > reapply.json
# 복원한 DB에서
compose exec -T api python -m app.maintenance.after_restore apply - < reapply.json
```

| 되살아나는 것 | export가 찾는 곳 |
| --- | --- |
| 지운 글 | `feed_posts.deleted_at` |
| 숨긴 글 | `feed_post_hidden` 이력 |
| 선생님이 내린 반 사진 | `detail.removed`가 있는 `photo_scope_changed` 이력 |
| 지운 기억 | `memories.deleted_at` |
| 퇴소 | `detail.withdrawn`이 있는 `photo_scope_changed` 이력 |
| 피드 이력 행 | 위 세 종류의 이력 행 그대로 |

이력에 찍히는 시각은 트랜잭션이 시작된 시각이에요. 백업 직전에 시작해서 덤프 뒤에 커밋된 변경까지 잡아야 하니까, 백업 시각보다 10분 앞부터 살펴봐요.
`apply`는 이미 닫힌 행을 건너뛰고, 시각과 내용이 같은 이력도 다시 넣지 않아요. 두 번 실행해도 결과가 같은 건 그래서예요. 옛 공개 범위 이력은 보존하지만 사진 권한에는 쓰지 않고, 옛 JSON의 photo_scopes도 다시 적용하지 않아요.
복원한 DB에 없는 글, 아이, 기억은 건너뛰어요. 퇴소는 이력을 남기지 않고 같은 작업을 다시 돌린 뒤, 이력에는 원래 행을 그대로 넣어요.
이 단계에서는 파일을 지우지 않으니, 이어서 사진 정리를 돌려 주세요.

## 사진 정리 (고아 파일)

worker가 매일 05:40에 저절로 지워요. 이때는 생긴 지 하루가 안 된 파일을 남기고, 지운 개수만 로그에 적어요(`남은 파일 정리 count=…`). 지울 파일이 남길 파일보다 많으면 잘못된 DB에 붙었을 수 있어서 지우지 않고 오류 로그(`남은 파일 정리 멈춤`)만 남겨요. 목록을 보고 맞으면 직접 지워요. 바로 지워야 하거나 목록을 보고 싶을 때는 아래처럼 직접 돌려요.

```sh
compose exec -T api python -m app.maintenance.media_sweep            # 목록만 보여 줘요
compose exec -T api python -m app.maintenance.media_sweep --apply    # 지워요
```

`MEDIA_DIR`에 있는 파일 가운데, DB의 어떤 행도 가리키지 않는 파일을 고아로 봐요. 보는 자리는 세 곳이에요.

- 사진 폴더 바로 아래: 지우지 않은 글의 피드 사진과 내리지 않은 반 사진
- `profiles/`: 아이 프로필 사진
- `videos/`: 성장 영상

모의 모드의 `mock/`과 급식 참고 사진 `meals/`, 상담 녹음 `consultations/`는 들여다보지 않고, 링크도 건너뛰어요. 생긴 지 10분이 안 된 파일도 건너뛰는데, 올리는 중인 사진을 지우지 않으려고 그래요. 이 기준은 `--min-age`로 정하고 단위는 초예요.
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
