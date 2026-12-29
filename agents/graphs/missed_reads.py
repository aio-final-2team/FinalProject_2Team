"""이번 답을 쓰며 읽지 못한 자료. 보호자 문의·민원 담당의 도구 안에서만 목록이 있다. 그 밖의 길은 None이라 장애를 지금처럼 올린다."""

from contextvars import ContextVar

FORECAST, LAW = "기상청 단기예보", "법령 조문"
MEANING = "낱말이 다르지만 뜻이 비슷한 원 자료"
missed_reads = ContextVar("missed_reads", default=None)
RULE = ("\nmissed_reads는 장애, 한 번에 여는 기간, 뺀 문단 때문에 이번에 읽지 못한 자료다. 그 자료에 무엇이 있고 없는지 모르므로 없다고 말하지 않는다. "
        "chunks로 답할 수 있는 것은 답하고, 물은 것이 읽지 못한 자료에 있을 만하면 그 부분은 선생님이 확인한다고 쓴다. "
        "검사는 그렇게 밝힌 답을 누락으로 지적하지 않는다.")


class MissedRead(ValueError):
    """이 자료만 못 읽었다. 자료 찾는 AI와 담당은 다른 자료로 계속한다."""


def missed(name):
    """적을 목록이 있으면 적고 True. 부른 쪽은 True일 때만 이 자료 없이 계속한다."""
    names = missed_reads.get()
    if names is not None and name not in names:
        names.append(name)
    return names is not None
