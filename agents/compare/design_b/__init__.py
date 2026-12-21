"""역할별 작업대. 설치 모듈은 실행기가 없어도 독립적으로 사용할 수 있어요."""


def __getattr__(name):
    if name != "DESIGN":
        raise AttributeError(name)
    from .backend import DESIGN
    return DESIGN
