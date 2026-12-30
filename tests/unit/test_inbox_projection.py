"""[TEST] 받은함·현황·배지의 같은 후보 집합과 완료 우선순위."""
from datetime import datetime
from types import SimpleNamespace

from app.core.schedule import KST
from app.modules.cards import card_views


def test_closed_request_wins_over_unassigned_or_held_card():
    user = SimpleNamespace(role="director", id="director")
    for status in ("completed", "rejected"):
        for bucket in ("unassigned", "on_hold", "needs_review"):
            card = dict(kind="consult_slots", status="done", assignee_id=None, inbox_filter=bucket)
            assert card_views._bucket(None, user, card, dict(status=status)) == "done"


def test_summary_is_the_exact_list_selection_before_pagination():
    now = datetime(2026, 12, 30, 12, tzinfo=KST)
    rows = [dict(id=str(i), inbox_filter=bucket, teacher_tab=tab,
                 is_delayed=late, finished_at=finished, kind=kind)
            for i, (bucket, tab, late, finished, kind) in enumerate([
                ("needs_review", "needs_review", True, None, "reply_draft"),
                ("uncertain", "needs_review", False, None, "reply_draft"),
                ("on_hold", "in_progress", True, None, "reply_draft"),
                ("in_progress", "in_progress", False, None, "consult_slots"),
                ("unassigned", None, True, None, "reply_draft"),
                ("done", "done", True, now, "reply_draft"),
                ("needs_review", None, False, None, "daily_note"),
                ("needs_review", "needs_review", False, None, "director_report"),
            ])]
    summary = card_views._summary(rows, now)
    for queue in ("waiting", "delayed", "done_today", "teacher_now", "teacher_waiting", "teacher_done"):
        assert summary[queue] == len(card_views._select(rows, queue=queue, now=now))
    assert summary == dict(waiting=6, delayed=2, unassigned=1, done_today=1, reports=1,
                           teacher_now=3, teacher_waiting=2, teacher_done=1)
    assert all(r["inbox_filter"] != "done" for r in card_views._select(rows, queue="delayed", now=now))


def test_teacher_tabs_keep_reports_with_director_and_notes_out_of_inbox():
    from app.core.request_rules import inbox_row

    def row(kind):
        return dict(kind=kind, finished_at=None)
    assert inbox_row(row("director_report"), "uncertain")["teacher_tab"] is None
    assert inbox_row(row("reply_draft"), "uncertain")["teacher_tab"] == "needs_review"
    assert inbox_row(row("reply_draft"), "on_hold")["teacher_tab"] == "in_progress"
    assert inbox_row(row("daily_note"), "needs_review")["teacher_tab"] is None


def test_response_models_fill_only_missing_work_flags():
    from uuid import uuid4
    from app.api.schemas.views import RequestItem, NoteReply

    for status in ("received", "needs_info", "sent_or_booked", "completed", "rejected"):
        closed = status in ("completed", "rejected")
        reply_done = closed or status == "sent_or_booked"
        item = dict(id=uuid4(), type="consultation", title="[TEST] 상담", status=status,
                    status_label="[TEST] 상태", updated_at=datetime.now(KST), next_action=None)
        result = RequestItem.model_validate(item).model_dump()
        assert (result["is_closed"], result["reply_done"]) == (closed, reply_done)
        assert RequestItem.model_validate(dict(item, reply_done=False)).reply_done is False
        reply = NoteReply.model_validate(dict(request_id=uuid4(), body="[TEST] 답장", status=status, created_at=datetime.now(KST)))
        assert reply.model_dump()["reply_done"] is reply_done


def test_consultation_written_date_regex_keeps_its_runtime_contract():
    from datetime import date
    from agents.graphs.role_worker import _weekday_clash
    from app.core.written_dates import DATE

    assert DATE.findall("2026년 12월 29일(화)") == [("2026", "12", "29", "화", "")]
    assert _weekday_clash("12월 29일 수요일", date(2026, 12, 28)) is True
    assert _weekday_clash("12월 29일 화요일", date(2026, 12, 28)) is False


def test_home_ask_send_keep_urgent_hold_followup_and_finished_disjoint():
    from app.core.request_rules import inbox_home, inbox_row, inbox_select

    def card(cid, bucket="needs_review", *, urgent=False, kind="reply_draft"):
        return inbox_row(dict(id=cid, request_id=cid, kind=kind, request_type="inquiry",
                              is_urgent=urgent, finished_at=None), bucket)
    def review(cid, actions, *, card_id=None):
        return dict(allowed_actions=actions, target=dict(source_kind="request", source_id=cid, card_id=card_id))
    rows = [card("send"), card("uncertain", "uncertain"), card("hold", "on_hold"), card("urgent", urgent=True),
            card("followup", "done"), card("finished", "done"), card("checking"), card("review"),
            card("report", "uncertain", kind="director_report")]
    reviews = [review("followup", ["create_followup"]), review("finished", ["create_followup"]),
               review("checking", [], card_id="checking"), review("review", ["confirm"], card_id="review")]
    inbox_home(rows, reviews, {r["id"] for r in rows if r["id"] != "finished"})
    assert {r["id"] for r in inbox_select(rows, queue="teacher_ask")} == {"uncertain", "followup", "review"}
    assert {r["id"] for r in inbox_select(rows, queue="teacher_send")} == {"send"}
    assert next(r for r in rows if r["id"] == "followup")["teacher_tab"] == "needs_review"
    assert all(r["home_tab"] is None for r in rows if r["id"] in {"urgent", "hold", "finished", "checking", "report"})


def test_report_banner_uses_the_same_selector_for_uncertain_reports():
    from app.core.request_rules import inbox_row, inbox_select, inbox_summary
    now = datetime.now(KST)
    row = inbox_row(dict(id="[TEST] report",kind="director_report",finished_at=None,is_delayed=False),"uncertain")
    assert inbox_summary([row],now)["reports"] == len(inbox_select([row],queue="reports")) == 1


def test_overview_projection_does_not_render_any_cancellation_label(monkeypatch):
    now = datetime.now(KST)
    user = SimpleNamespace(id="director",org_id="org",role="director")
    monkeypatch.setattr(card_views, "_item", lambda *args: (_ for _ in ()).throw(AssertionError("집계가 라벨을 만들었어요")))
    monkeypatch.setattr(card_views, "_staff_reviews", lambda *args: [])
    for count in (1,25,100):
        requests = {str(i):dict(id=str(i),type="consultation",status="rejected",risk_level=None,urgency=None,closed_at=now) for i in range(count)}
        cards = [dict(id=str(i),request_id=str(i),kind="consult_slots",status="done",due_at=None,closed_at=now) for i in range(count)]
        monkeypatch.setattr(card_views, "_expire_visible", lambda *args: cards)
        monkeypatch.setattr(card_views.ports, "get_requests", lambda *args: requests)
        rows = card_views._project(None,user)
        assert len(rows) == card_views._summary(rows,now)["done_today"] == count


def test_mock_booked_followup_uses_the_db_bucket(monkeypatch):
    from contextlib import nullcontext
    from app.main import app
    assert app is not None
    from app.mock import card_views as mock, agent_reviews
    req = SimpleNamespace(id="req",type="consultation",status="sent_or_booked",risk_level=None,parent_confirmed_at=None)
    card = SimpleNamespace(id="card",request_id="req",kind="reply_draft",status="pending",assignee_id="teacher",draft={})
    user = SimpleNamespace(id="teacher",org_id="org",role="teacher")
    monkeypatch.setattr(mock.store,"_lock",nullcontext())
    monkeypatch.setattr(mock.store,"expire",lambda:None)
    monkeypatch.setattr(mock.store,"state",lambda:SimpleNamespace(requests={"req":req},cards={"card":card}))
    monkeypatch.setattr(mock.cards,"visible_to",lambda *args:True)
    monkeypatch.setattr(mock,"finished_report",lambda *args:False)
    monkeypatch.setattr(agent_reviews,"listing",lambda *args:dict(items=[]))
    monkeypatch.setattr(mock,"item",lambda c:dict(id=c.id,kind=c.kind,request_type=req.type,request_id=req.id,
        risk_level=None,is_urgent=False,due_at=None,finished_at=None,is_delayed=False))
    bucket = card_views._bucket(None,user,vars(card)|dict(inbox_filter="in_progress"),vars(req))
    page = mock.listing(user,None,None,None,None,None,1,20,queue="teacher_now")
    assert bucket == "needs_review"
    assert page["total"] == page["summary"]["teacher_now"] == 1
    assert page["summary"]["teacher_waiting"] == 0
    print("[TEST] booked_followup_parity", dict(db_bucket=bucket, mock_teacher_now=page["total"], mock_teacher_waiting=page["summary"]["teacher_waiting"]))


def test_teacher_waiting_preserves_hidden_unassigned_and_uncertain_reports():
    """[TEST] 기존 대기45에 미배정10·uncertain 보고5를 더하지 않는다."""
    from app.core.request_rules import inbox_row, inbox_select
    def row(i,kind,bucket):
        return inbox_row(dict(id=str(i),kind=kind,finished_at=None),bucket)
    rows=[row(i,"reply_draft","in_progress") for i in range(45)]
    rows += [row(45+i,"reply_draft","unassigned") for i in range(10)]
    rows += [row(55+i,"director_report","uncertain") for i in range(5)]
    assert len(inbox_select(rows,queue="teacher_waiting")) == 45
    assert all(r["teacher_tab"] is None for r in rows[45:])


def test_hidden_teacher_rows_promote_only_for_authorized_followups():
    from app.core.request_rules import inbox_home, inbox_row, inbox_select
    rows=[inbox_row(dict(id=kind,request_id=kind,kind=kind,request_type="inquiry",is_urgent=False,finished_at=None),bucket)
          for kind,bucket in (("reply_draft","unassigned"),("director_report","uncertain"))]
    inbox_home(rows,[],{"reply_draft","director_report"})
    assert not inbox_select(rows,queue="teacher_now") and not inbox_select(rows,queue="teacher_waiting")
    reviews=[dict(allowed_actions=["create_followup"],target=dict(source_kind="request",source_id=kind,card_id=None))
             for kind in ("reply_draft","director_report")]
    inbox_home(rows,reviews,{"reply_draft","director_report"})
    assert len(inbox_select(rows,queue="teacher_now")) == 2
    assert all(r["home_tab"]=="ask" for r in rows)
