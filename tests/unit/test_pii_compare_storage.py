"""비교용 복사본도 원본 컬럼의 codec으로 읽고 수정해요."""

from types import SimpleNamespace

import pytest
from sqlalchemy import event, text

from agents.compare.design_a import events
from agents.compare.design_b import storage
from app.core.pii_fields import pii_json
from tests.unit.test_compare_design_a_events import engine as a_engine  # noqa: F401
from tests.unit.test_compare_design_b_storage import engine as b_engine  # noqa: F401
from tools.eval_compare import env


@pytest.mark.parametrize("design,fixture,actions", [("a", "a_engine", events), ("b", "b_engine", storage)])
def test_copy_actions_keep_storage_sealed_and_reject_wrong_source(request, design, fixture, actions):
    engine = request.getfixturevalue(fixture)
    schema = f"design_{design}"
    sent = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        sent.append((statement, repr(parameters)))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        shifted = actions.apply_action(engine, "notice_shift", SimpleNamespace(fixtures=env), [])
        assert shifted["notice"]["chunks"]
        with engine.connect() as conn:
            for chunk in shifted["notice"]["chunks"]:
                raw = conn.scalar(text(f"SELECT content FROM {schema}.document_chunks WHERE id=:id"), dict(id=chunk))
                assert raw.startswith("enc:v1:")
        with pytest.raises(ValueError, match="변경 전 통신문"):
            actions.apply_action(engine, "notice_shift", SimpleNamespace(fixtures=env), [])
        actions.apply_action(engine, "director_confirm", SimpleNamespace(fixtures=env), [])
        actions.apply_action(engine, "pending_correction", None, [])
        with engine.connect() as conn:
            sql = f"SELECT draft FROM {schema}.cards WHERE id='bd3521c2-dd34-53b4-8210-3ccc9fe11524'"
            raw = conn.scalar(text(sql))
            assert "재롱잔치" not in str(raw) and "correction" not in str(raw)
            restored = conn.scalar(pii_json(sql, reads=("cards.draft",)))
            assert restored == dict(purpose="correction", text="재롱잔치 12/17과 12/18 불일치, 원장 확인 후 정정 예정")
        # 평문 비교·치환은 앱에서 끝내고 SQL에는 암호문만 보내요.
        assert all("재롱잔치" not in statement + params and "과학관" not in statement + params
                   for statement, params in sent)
    finally:
        event.remove(engine, "before_cursor_execute", capture)


def test_menu_prefers_date_in_one_chunk_before_joining_chunks():
    from datetime import date

    from agents.compare.design_b.dossier import _menu

    rows = [dict(document_id=1, title="새 식단", text="|"),
            dict(document_id=1, title="새 식단", text="12-09 새 식단"),
            dict(document_id=2, title="당일 식단", text="| 12-09 당일 식단"),
            dict(document_id=2, title="당일 식단", text="둘째 문단")]

    def read(sql, *, reads):
        assert reads == ("documents.title", "text=document_chunks.content")
        return rows

    box = SimpleNamespace(_rows=read, s=SimpleNamespace(today=date(2026, 12, 9)))
    assert _menu(box) == dict(document_id=2, title="당일 식단", text="| 12-09 당일 식단\n둘째 문단")


def test_inquiry_without_topic_uses_restored_body(request):
    from datetime import timedelta

    from tests.unit.test_compare_design_b_tools import box

    engine = request.getfixturevalue("b_engine")
    tools = box(engine)
    with engine.begin() as conn:
        ids = conn.scalars(pii_json("""
            UPDATE design_b.threads SET topic_key=NULL,body=:body
            WHERE org_id=:org AND classroom_id=:class AND type='inquiry'
              AND created_at BETWEEN :since AND :now RETURNING id
        """, writes={"body": "requests.body"}), tools.params | dict(
            since=tools.s.now - timedelta(days=14), body="[TEST] 급식 식단을 알려줘요")).all()
    assert ids
    groups = tools.call("group_inquiries", {})
    assert len(groups) == 1 and groups[0]["topic"] == "meal" and groups[0]["count"] == len(ids)
    assert set(groups[0]["request_ids"]) == {str(key) for key in ids}
