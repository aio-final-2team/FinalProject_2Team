"""검색 종료 시 도구 인자·검색 조각을 버리고 횟수만 저장한다."""

from app.core.log_policy import RECORD_ONLY, best_effort


@best_effort
def _gather(toolbox, feature, rounds, called, summary, result):
    from app.core.db import transaction
    from app.modules.requests.events import record
    req = getattr(toolbox, "req", None) or dict(org_id=getattr(toolbox, "org_id", None), id=None)
    if req["org_id"]:
        with transaction() as conn:
            record(conn, dict(org_id=req["org_id"], id=req.get("id")), "checked", feature=feature, rounds=rounds,
                   calls=len(called), dedup_skips=sum("repeat" in row for row in summary),
                   selected_chunks=len(result or ()), failed=result is None, **RECORD_ONLY)


def selected(conn, req, groups, result):
    from app.modules.requests.events import record
    record(conn, req, "checked", feature="reply", rounds=1, calls=len(groups), dedup_skips=0,
           selected_chunks=len(result), tool_mode="fixed", **RECORD_ONLY)
    return result


def gathered(toolbox, feature, rounds, called, summary, result=None):
    _gather(toolbox, feature, rounds, called, summary, result)
    return result
