"""설정·달력에서 함께 쓰는 한국 시계. 앱 설정이나 DB를 읽지 않는다."""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_kst(clock=None):
    return (clock or datetime).now(KST)


def today_kst(clock=None):
    return now_kst(clock).date()
