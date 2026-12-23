"""서버 밖으로 뺀 DB·Redis에 물어봐요(DEPLOY.md 5-9). switch.sh와 share.sh가 api 컨테이너 안에서 돌려요.

    python - waiting media    밀린 일의 수(이름을 여러 개 적으면 한 줄에 하나)
    python - photos           최근 1분에 올라온 사진 수
    python - clients          DB와 Redis에 붙어 있는 서버의 주소
"""
import os
import sys


def redis():
    from redis import Redis
    return Redis.from_url(os.environ["CELERY_BROKER_URL"], socket_connect_timeout=5, socket_timeout=5)


def rows(sql):
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"].replace("+psycopg", ""), connect_timeout=5) as connection:
        return [row[0] for row in connection.execute(sql)]


what, *names = sys.argv[1:]
if what == "waiting":
    queue = redis()
    print(*(queue.llen(name) for name in names), sep="\n")
elif what == "photos":
    print(*rows("SELECT count(*) FROM class_photos WHERE created_at > now() - interval '1 minute'"))
elif what == "clients":
    print(*(client["addr"].rsplit(":", 1)[0] for client in redis().client_list()), sep="\n")
    print(*rows("SELECT host(client_addr) FROM pg_stat_activity WHERE client_addr IS NOT NULL"), sep="\n")
