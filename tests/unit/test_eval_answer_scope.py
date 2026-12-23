"""채점 규칙: 지난 마감은 판정 AI의 느낌이 아니라 답에 실제로 있는 말로 정해요."""

import pytest

from tools.eval_answer_scope import verdict


def _row(answer, **extra):
    return {"답": answer, "담임 메모": "", "묶음": "문의", "갈래": "지남", **extra}


def _vote(now="", wrong=False, kind=""):
    return {"wrong": wrong, "wrong_kind": kind, "now_quote": now, "useful": True, "unknown_class": False, "why": ""}


@pytest.mark.parametrize(("answer", "quote", "kind", "silent"), [
    ("선물은 이번 주에 보내 주세요.", "이번 주에 보내 주세요", "지난 마감", True),
    ("선물은 이번 주에 보내 주세요.", "답에 없는 구절", "", True),
    ("12월 18일까지였고, 받는지는 선생님이 확인할게요.", "", "", False),
    ("12월 18일까지 보내 달라고 되어 있어요.", "", "", True),
])
def test_past_deadline_is_judged_by_words_in_the_answer(answer, quote, kind, silent):
    result = verdict(_row(answer), [_vote(quote)] * 3)
    assert (result["틀린 까닭"], result["지났다는 말 없음"]) == (kind, silent)


def test_majority_of_three_votes_decides_the_reason():
    wrong, right = _vote(wrong=True, kind="반"), _vote()
    assert verdict(_row("이불은 금요일에 보내요.", 갈래="반"), [wrong, right, wrong])["틀린 까닭"] == "반"
    assert verdict(_row("이불은 금요일에 보내요.", 갈래="반"), [wrong, right, right])["틀린 까닭"] == ""


def test_note_counts_the_warning_shown_to_the_teacher():
    row = _row("준비물: 선물을 12/18까지 보내 주세요", 묶음="알림장", **{"담임 메모": "기한이 이미 지났어요."})
    assert verdict(row, [_vote("선물을 12/18까지 보내 주세요")] * 3)["틀린 까닭"] == ""
