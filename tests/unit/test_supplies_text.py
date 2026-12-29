"""[TEST] 준비물 쓰기: 선생님 글은 어떤 답에도 사라지지 않고, 통신문 글은 원문에 있는 것만 써요. 모델은 가짜예요."""

import json
from datetime import date

import pytest

from agents import ask as door, supplies as ai
from agents.llm import ModelError
from app.modules.daily_notes import supplies

PAYLOAD = {"mask_names": ["노을", "하늘"], "classroom": {"name": "별빛반"}}
NOTICE = "## 12월 행사\n**12/18(금) 별빛공방** — 앞치마 1개\n- 이름을 꼭 써 주세요.\n12/22(화) 눈썰매 장갑 2켤레"


class Fake:
    def __init__(self, *replies):
        self.replies, self.sent, self.systems = list(replies), [], []

    def json(self, system, user):
        self.sent.append(json.loads(user))
        self.systems.append(system)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def material(teacher="", *contents, source="notice", day=date(2026, 12, 17), following=date(2026, 12, 18), closed=()):
    rows = [dict(document_id=f"doc-{i}", document_title=f"[TEST] 안내 {i}", source=source, content=content,
                 effective_from=date(2026, 12, 1)) for i, content in enumerate(contents)]
    return supplies.build(day, following, closed, teacher, rows)


@pytest.fixture
def decide(monkeypatch):
    def run(asked, *replies, live=True):
        fake = Fake(*replies)
        monkeypatch.setattr(ai, "ask", lambda *args, model=None: door.ask(*args, model=fake))
        result = supplies.decide(asked, PAYLOAD, live=live)
        return result, [line["value"] for line in result["lines"]], fake
    return run


def line(no, text, conflict=False, evidence=()):
    return dict(no=no, text=text, conflict=conflict, evidence=list(evidence))


def test_whole_notice_and_calendar_are_sent_once_with_names_hidden(decide):
    asked = material("노을이와 쓸 물통", NOTICE, "두 번째 안내")
    _, _, fake = decide(asked, {"lines": [line(1, "노을이와 쓸 물통")]})
    [data] = fake.sent
    assert (data["kind"], data["note_day"], data["next_day"]) == ("teacher_input", "2026-12-17(목)", "2026-12-18(금)")
    assert data["calendar"][:3] == ["2026-12-18(금) 여는 날 · 다음 등원일", "2026-12-19(토) 쉬는 날", "2026-12-20(일) 쉬는 날"]
    # 앞뒤 줄을 고르지 않고 원문 순서대로 모두 보낸다. 번호는 통신문이 바뀌어도 이어진다.
    assert [(row["no"], row["text"]) for doc in data["documents"] for row in doc["lines"]] == [
        (1, "## 12월 행사"), (2, "12/18(금) 별빛공방 — 앞치마 1개"), (3, "- 이름을 꼭 써 주세요."),
        (4, "12/22(화) 눈썰매 장갑 2켤레"), (5, "두 번째 안내")]
    assert "노을" not in str(data) and "JSON" in fake.systems[0]


@pytest.mark.parametrize("written, answer, kept", [
    ("내일 체육복", "내일 체육복을 보내 주세요.", "내일 체육복을 보내 주세요."),
    ("여벌옷 1-2벌", "여벌옷 1-2벌을 챙겨 주세요.", "여벌옷 1-2벌을 챙겨 주세요."),
    ("장갑 주세요. 추워요", "장갑을 보내 주세요.", "장갑 주세요. 추워요"),  # 이유를 뺐다
    ("수건 2장", "수건 3장을 보내 주세요.", "수건 2장"), ("수건 2장", "수건 2장, 컵 2개를 보내 주세요.", "수건 2장"),
    ("물통", "물통을 12/18에 보내 주세요.", "물통"), ("물통", "", "물통")])
def test_polished_words_are_used_only_when_teacher_words_are_all_there(decide, written, answer, kept):
    result, values, _ = decide(material(written, NOTICE), {"lines": [line(1, answer)]})
    assert values == [kept] and result["checks"] == [] and result["hold"] is None


@pytest.mark.parametrize("evidence, problem, action", [
    ([4], "준비물이 올린 자료와 달라 보여요.", "12/22(화) 눈썰매 장갑 2켤레"),
    (["4. 12/22(화) 눈썰매", 99], "준비물이 올린 자료와 달라 보여요.", "12/22(화) 눈썰매 장갑 2켤레"),
    ([], "준비물에 적은 날짜가 맞는지 확인해 주세요.", "원이 여는 날")])
def test_conflict_keeps_teacher_words_and_shows_the_notice(decide, evidence, problem, action):
    result, values, _ = decide(material("물통\n내일 눈썰매 장갑", NOTICE),
                               {"lines": [line(2, "내일 눈썰매 장갑", True, evidence), line(1, "물통")]})
    assert values == ["물통\n내일 눈썰매 장갑"]
    [check] = result["checks"]
    assert (check["item_key"], check["kind"], check["problem"], check["sentence"]) == (
        "supplies", "date_check", problem, "내일 눈썰매 장갑")
    assert action in check["action"] and result["hold"].code == "H1"


def test_unclear_answer_is_a_check_too(decide):
    result, values, _ = decide(material("물통", NOTICE), {"lines": [line(1, "물통", None)]})
    assert values == ["물통"] and result["checks"][0]["problem"] == "준비물이 올린 자료와 맞는지 확인해 주세요."


@pytest.mark.parametrize("bad", [
    ModelError("[TEST] 끊김"), TimeoutError("[TEST]"), {}, {"lines": []}, {"lines": [line(1, "물통", "false")]},
    {"lines": [line(1, "물통"), line(1, "물통")]}, {"lines": [dict(no=1, text="물통", evidence=[])]}])
def test_failure_keeps_teacher_words_and_asks_teacher(decide, bad):
    result, values, fake = decide(material("물통", NOTICE), bad)
    assert values == ["물통"] and result["hold"].code == "H3"
    assert [c["problem"] for c in result["checks"]] == ["준비물을 ‘[TEST] 안내 0’ 자료와 견줘 보지 못했어요."]
    assert len(fake.sent) == (1 if isinstance(bad, Exception) else 2)
    result, values, _ = decide(material("물통"), bad)  # 견줄 통신문이 없으면 확인할 것도 없다
    assert values == ["물통"] and result["checks"] == []


def test_broken_answer_can_recover_on_second_try(decide):
    _, values, fake = decide(material("물통", NOTICE), {"lines": []}, {"lines": [line(1, "물통을 보내 주세요.")]})
    assert values == ["물통을 보내 주세요."] and len(fake.sent) == 2


def item(text, evidence, conflict=False):
    return dict(text=text, evidence=evidence, conflict=conflict)


def test_blank_uses_notice_lines_with_source(decide):
    result, values, fake = decide(material("", NOTICE), {"items": [item("12/18(금) 앞치마 1개를 보내 주세요.", [2, 3])]})
    assert fake.sent[0]["kind"] == "document" and "teacher_lines" not in fake.sent[0]
    assert values == ["12/18(금) 앞치마 1개를 보내 주세요."] and result["checks"] == []
    assert result["lines"][0]["source"] == dict(type="document", document_id="doc-0", document_title="[TEST] 안내 0")
    # 요일만 적힌 안내도 다음 등원일 날짜로 풀어 쓸 수 있다.
    assert decide(material("", "금요일 물통"), {"items": [item("12/18 물통", [1])]})[1] == ["12/18 물통"]
    result, values, fake = decide(material("", NOTICE), {"items": []})
    assert result == supplies.EMPTY and len(fake.sent) == 1


@pytest.mark.parametrize("bad", [
    item("앞치마 2벌을 보내 주세요.", [2]), item("앞치마", []), item("앞치마", [99]), item("", [2]), item("앞치마", [2], "아니요")])
def test_words_without_evidence_are_not_sent_to_parents(decide, bad):
    result, values, fake = decide(material("", NOTICE), {"items": [bad]})
    assert values == [] and len(fake.sent) == 2
    assert [(c["kind"], c["problem"]) for c in result["checks"]] == [("check_failed", "‘[TEST] 안내 0’ 자료에서 준비물을 확인하지 못했어요.")]


def test_schedule_can_be_compared_and_used_as_the_only_source(decide):
    both = material("", NOTICE)
    both["documents"].append(dict(both["documents"][0], document_id="plan", title="일정표", source="schedule", content="12/21(월) 별빛공방"))
    result, values, _ = decide(both, {"items": [item("12/18(금) 앞치마 1개", [5, 2], True)]})
    assert values == ["12/18(금) 앞치마 1개"] and result["lines"][0]["source"]["document_id"] == "doc-0"
    assert "12/21(월) 별빛공방 / 12/18(금) 별빛공방 — 앞치마 1개" in result["checks"][0]["action"]
    result, values, _ = decide(both, {"items": [item("12/21(월) 공방", [5])]})
    assert values == ["12/21(월) 공방"] and result["lines"][0]["source"]["document_id"] == "plan"
    _, _, fake = decide(material("", "12/21(월) 공방", source="schedule"), {"items": []})
    assert len(fake.sent) == 1 and fake.sent[0]["documents"][0]["kind"] == "일정표"


def test_too_long_notices_are_not_cut(decide):
    result, values, fake = decide(material("", "가" * (ai.MAX_CHARS + 1)), {"items": []})
    assert fake.sent == [] and values == [] and result["checks"][0]["kind"] == "check_failed"


def test_stand_in_keeps_teacher_words_and_never_calls_out(decide):
    result, values, fake = decide(material("물통\n수건", NOTICE), {"lines": []}, live=False)
    assert values == ["물통\n수건"] and result["checks"] == [] and fake.sent == []
    assert decide(material("", NOTICE), {}, live=False)[0] == decide(None, {})[0] == supplies.EMPTY


def test_changed_notice_before_save_is_left_to_teacher(decide):
    before, after = material("물통", NOTICE), material("물통", NOTICE + "\n바뀐 줄")
    done, _, _ = decide(before, {"lines": [line(1, "물통을 보내 주세요.")]})
    assert supplies.settle(done, before, material("물통", NOTICE)) is done
    changed = supplies.settle(done, before, after)
    assert changed["lines"] == done["lines"] and changed["hold"].code == "H3"
    assert [c["kind"] for c in changed["checks"]] == ["check_failed"]
    blank = material("", NOTICE)
    done, _, _ = decide(blank, {"items": [item("12/18(금) 앞치마 1개", [2])]})
    assert supplies.settle(done, blank, material("", "새 안내"))["lines"] == []  # 옛 통신문 글은 내보내지 않는다


def test_no_material_does_not_call_ai(decide):
    result, values, fake = decide(material(), {"items": []})
    assert result == supplies.EMPTY and values == [] and fake.sent == []


@pytest.mark.parametrize("teacher", ["", "물통"])
def test_schedule_failure_names_the_uploaded_material(decide, teacher):
    result, _, _ = decide(material(teacher, "금요일 물통", source="schedule"), TimeoutError("[TEST]"))
    assert "[TEST] 안내 0" in result["checks"][0]["problem"]
    assert "가정통신문" not in str(result["checks"])
