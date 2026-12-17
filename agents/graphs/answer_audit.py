"""문의 그래프를 단독으로 실행할 때도 같은 작성·검사 함수를 쓴다."""

from functools import wraps


def request_model(role):
    def decorate(fn):
        @wraps(fn)
        def call(*args, **kwargs):
            try:
                from app.core.ai_runs import ai_run, note_issues
            except ModuleNotFoundError as error:
                if error.name != "app":
                    raise
                return fn(*args, **kwargs)

            with ai_run("request", role):
                result = fn(*args, **kwargs)
                if role == "checker" and isinstance(result, list):
                    # _review가 CHECK_FIELDS로 검증해 돌려준 종류만 이 호출 행에 붙인다.
                    note_issues(issue["field"] for issue in result)
                return result

        return call

    return decorate
