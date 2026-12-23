"""서비스가 있을 때만 기억 사용 맥락을 붙이고 독립 평가에서도 실행해요."""
from functools import wraps


def note_child(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            from app.modules.memories.records import note_child as observe
        except ModuleNotFoundError as error:
            if error.name != 'app':
                raise
            return fn(*args, **kwargs)
        return observe(fn)(*args, **kwargs)
    return run
