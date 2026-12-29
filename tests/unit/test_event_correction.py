"""[TEST] 사람의 선택 뒤에만, 같은 정정 글을 반마다 검토한다. 외부 AI·DB·발송은 없다."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agents.llm import ModelError
from app.modules.documents import correction_jobs as jobs, reply_service as reply

NAME, BEFORE, AFTER = "재롱잔치", "12월 17일(목)", "12월 18일(금)"
GOOD = f"{NAME}는 {BEFORE}이 아니라 {AFTER}로 바로잡아요."
FALLBACK = f"'{NAME}' 안내를 바로잡아요. 앞서 안내한 내용: {BEFORE} / 맞는 내용: {AFTER}"


class Model:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def json(self, system, user):
        self.calls.append(json.loads(user))
        result = self.answers.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def write(writer, checker, **kwargs):
    return reply.correction_text(NAME, BEFORE, AFTER, writer=writer, checker=checker, **kwargs)


def test_correction_fallback_needs_no_particles():
    assert reply.correction_fallback("하원 시각", "오후 3시", "오후 4시") == "'하원 시각' 안내를 바로잡아요. 앞서 안내한 내용: 오후 3시 / 맞는 내용: 오후 4시"


def test_true_checker_accepts_and_receives_exact_values():
    writer, checker = Model(dict(text=GOOD)), Model(dict(answer=True))
    assert write(writer, checker) == GOOD
    assert checker.calls == [dict(name=NAME, before=BEFORE, after=AFTER, mode="check", text=GOOD)]


@pytest.mark.parametrize("answer", [False, None, "true", 1, {}, []])
def test_checker_must_return_boolean_true_without_retry(answer):
    checker = Model(dict(answer=answer))
    assert write(Model(dict(text=GOOD)), checker) == FALLBACK
    assert len(checker.calls) == 1


@pytest.mark.parametrize("text", [f"{AFTER}로 바로잡아요.", f"{NAME}는 {BEFORE}예요.", GOOD + " 오전 10시에 만나요."])
def test_missing_name_value_or_new_number_never_reaches_checker(text):
    checker = Model()
    assert write(Model(dict(text=text)), checker) == FALLBACK
    assert not checker.calls


@pytest.mark.parametrize("error,kind", [(TimeoutError(), "timeout"), (ConnectionError(), "no_response"),
                                       (ModelError("형식", format=True), "bad_format")])
def test_checker_failures_fall_back_and_are_recorded(error, kind):
    stats = {}
    assert write(Model(dict(text=GOOD)), Model(error), stats=stats) == FALLBACK
    assert stats["failures"] == [dict(stage="check", kind=kind)]


def test_writer_bad_format_gets_wrong_cell_once():
    writer = Model(dict(text=[]), dict(text=GOOD))
    assert write(writer, Model(dict(answer=True))) == GOOD
    assert writer.calls[1]["wrong_cells"] == [["text", "1~1000자 문장이 필요해요", "[]"]]


def test_writer_format_exception_also_gets_one_retry():
    writer = Model(ModelError("형식", format=True), dict(text=GOOD))
    assert write(writer, Model(dict(answer=True))) == GOOD
    assert len(writer.calls) == 2


def test_http_400_is_recorded_without_retry():
    error = ModelError("전송 실패")
    error.__cause__ = type("BadRequest", (Exception,), {"status_code": 400})()
    writer, stats = Model(error), {}
    assert write(writer, Model(), stats=stats) == FALLBACK
    assert stats["failures"] == [dict(stage="write", kind="http_400")]
    assert len(writer.calls) == 1


def check(choice="new"):
    return dict(id=uuid4(), choice=choice, resolved_at=datetime.now(), conflicts=[dict(what=NAME)],
                facts=[dict(side="old", value=BEFORE, document_id=str(uuid4())),
                       dict(side="new", value=AFTER, document_id=str(uuid4()))])


def test_values_follow_human_choice_even_when_old_wins():
    assert jobs.values(check("old")) == dict(name=NAME, before=AFTER, after=BEFORE)


@pytest.mark.parametrize("choice", [None, "both"])
def test_unresolved_or_both_never_enqueues(choice):
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.one.return_value = check(choice)
    assert jobs.enqueue(conn, uuid4(), uuid4()) == []
    assert not conn.scalars.called


def test_private_pending_value_never_enqueues():
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.one.return_value = check()
    conn.execute.return_value.mappings.return_value.all.return_value = [dict(visibility="staff", rooms=[])]
    assert jobs.enqueue(conn, uuid4(), uuid4()) == []
    assert not conn.scalars.called


@pytest.mark.parametrize("visibility,status,count", [("staff", "pending", 0), ("staff", "confirmed", 2),
                                                     ("all", "pending", 2)])
def test_only_exposed_values_create_one_review_job_per_room(monkeypatch, visibility, status, count):
    conn, notices = MagicMock(), []
    item, rooms = check(), [uuid4(), uuid4()]
    conn.execute.return_value.mappings.return_value.one.return_value = item
    conn.execute.return_value.mappings.return_value.all.return_value = [dict(visibility="staff", rooms=[])]
    conn.scalars.return_value.all.return_value = rooms
    conn.scalar.side_effect = [uuid4(), uuid4(), None, None]
    monkeypatch.setattr(jobs, "homeroom_teacher", lambda *args: uuid4())
    monkeypatch.setattr(jobs.store.events, "record", lambda *args, **kw: notices.append(kw))
    lost = [dict(status=status, visibility=visibility, classroom_ids=rooms)]
    assert len(jobs.enqueue(conn, uuid4(), item["id"], lost)) == count
    assert len(notices) == count
    if count:
        assert jobs.enqueue(conn, uuid4(), item["id"], lost) == []
        assert len(notices) == count


def test_shared_notice_wins_concurrent_drafts_and_calls_ai_outside_connection(monkeypatch):
    original, later = check(), "[TEST] 먼저 확정한 공유 문장"
    current = dict(original, conflicts=[dict(what=NAME, notice=later)])
    row = dict(org_id=uuid4(), id=uuid4(), seq=1)
    conn, depth, saved = MagicMock(), [], []

    class Tx:
        def __enter__(self):
            depth.append(True)
            return conn

        def __exit__(self, *args):
            depth.pop()

    monkeypatch.setattr(jobs, "transaction", Tx)
    monkeypatch.setattr(jobs, "_check", lambda *args, lock=False: current if lock else original)

    def generate(**data):
        assert not depth
        return GOOD

    monkeypatch.setattr(reply, "correction_text", generate)
    monkeypatch.setattr(jobs.cards, "save_review", lambda c, o, d, draft: saved.append(draft.payload["text"]))
    monkeypatch.setattr(jobs.store, "complete", lambda *args: None)
    jobs.run(row, SimpleNamespace())
    assert saved == [later]


def test_old_unresolved_correction_is_skipped():
    event = SimpleNamespace(request_type=None, scope=SimpleNamespace(guardian_id=None), source_kind="event_check")
    assert isinstance(reply._correction(event, jobs.WorkItem(1, "correction"), [check(None)]), reply.SkippedReply)


def test_outbound_correction_masks_names_in_every_value_and_checker_text():
    name, before, after = "노을이 공연", "노을이 12월 17일", "노을이 12월 18일"
    class Outside:
        def __init__(self):
            self.calls = []
        def json(self, system, user):
            assert "노을" not in user and "010-1234-5678" not in user
            data = json.loads(user)
            self.calls.append(data)
            return dict(text=f"{data['name']}: {data['before']} / {data['after']}") if data['mode'] == 'write' else dict(answer=True)
    outside = Outside()
    text_ = reply.correction_text(name, before, after, names=["노을"], writer=outside, checker=outside)
    assert name in text_ and after in text_ and len(outside.calls) == 2
    reply.correction_text(name, before + " 010-1234-5678", after, names=["노을"], writer=outside, checker=outside)


def test_sentence_values_are_joined_without_stray_marks():
    """[TEST] 문장째 온 값 둘을 이어도 '받습니다., 필요한'처럼 되지 않아요."""
    from app.modules.documents.correction_jobs import values

    data = values(dict(choice="new", conflicts=[dict(what="노란 봉투 준비")], facts=[
        dict(side="new", value="**책장 왼쪽 칸**에서 받습니다."), dict(side="new", value="담임 선생님이 전달합니다."),
        dict(side="old", value="준비물: 노란 봉투")]))
    assert data == dict(name="노란 봉투 준비", before="준비물: 노란 봉투", after="책장 왼쪽 칸에서 받습니다, 담임 선생님이 전달합니다")


@pytest.mark.parametrize("text,kept", [
    (f"{NAME}의 맞는 날짜는 {AFTER}입니다.", False),  # 앞서 안내한 날짜가 빠지면 무엇이 바뀌었는지 모른다
    (f"{NAME}는 12월 17일이 아니라 {AFTER}입니다.", True),
])
def test_correction_keeps_the_earlier_date(text, kept):
    assert write(Model(dict(text=text)), Model(dict(answer=True))) == (text if kept else FALLBACK)
