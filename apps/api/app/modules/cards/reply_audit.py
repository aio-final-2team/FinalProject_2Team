"""회신이 바뀌기 전의 판을 본문 없이 남긴다."""

from sqlalchemy import text

from app.core.log_policy import best_effort, edit_metrics, fingerprint


@best_effort
def approved(original, final):
    before = original["draft"].get("text") or ""
    return dict(feature="reply", ai_hash=fingerprint(before)["sha"], edit=edit_metrics(before, final["text"]))


@best_effort
def clearing(conn, req):
    # locked가 접수와 모든 관련 카드를 잠근 뒤다. 기록 조회만 실패하면 초안 지우기는 계속한다.
    with conn.begin_nested():
        rows = conn.execute(text("""
            SELECT id,version,draft->>'text' AS body FROM cards WHERE org_id=:org_id AND request_id=:id
              AND kind='reply_draft' AND status NOT IN ('done','rejected') ORDER BY id
        """), req)
        return dict(cleared_drafts=[dict(card_id=str(row.id), version=row.version, **fingerprint(row.body))
                                    for row in rows if row.body])
