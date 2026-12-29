"""[TEST] 이름이 다른 짝은 한 번 더 확인하고, 답이 갈리면 합치지 않고 사람이 고른다."""

from datetime import date

import pytest

from agents import event_match as reader
from agents.llm import ModelError
from app.modules.documents import event_match


def row(key, title, doc, day=18):
    return dict(id=key, title=title, document_id=doc, document_title="[TEST] 모임 안내", date=date(2026, 12, day),
                end_date=None, closed=False, kind="event", occasion=key, classroom_ids=[],
                evidence=dict(chunk=0, line=1, when=f"12/{day}", quote=f"[TEST] {title} 12/{day}"))


@pytest.mark.parametrize("verdict", [True, False, None, "split", ModelError("[TEST] 실패"),
                                    ModelError("[TEST] 꼴", format=True), TimeoutError("[TEST] 시간 초과")])
def test_different_names_are_confirmed_once_and_disagreement_goes_to_choose(monkeypatch, verdict):
    asked = []

    def ask(site, prompt, data, about, **options):
        asked.append(data)
        if "questions" not in data:
            return dict(same=[dict(new=1, old=2)])
        if isinstance(verdict, Exception):
            raise verdict
        if verdict == "split":
            return dict(answers=[dict(new=1, old=2, same=answer) for answer in (True, False)])
        return {} if verdict is None else dict(answers=[dict(new=1, old=2, same=verdict)])

    monkeypatch.setattr(reader, "ask", ask)
    choices, stats = [], {}
    new, old = [row("n", "보호자 책 모임", "new")], [row("o", "교직원 토론", "old")]
    pairs = event_match.extract(new, old, choose=choices, stats=stats)
    assert len(asked) == 2 and asked[-1]["questions"] == [dict(new=1, old=2)]
    assert stats["asked_again"] == 1
    found = []
    event_match.conflicts(pairs, dict(new=date(2026, 12, 1), old=date(2026, 12, 1)), found, choose=choices)
    if verdict is True:
        assert pairs == [(new, old)] and choices == found == []
    else:
        assert pairs == [] and choices == [(new, old)] and len(found) == 1
        assert found[0]["new"][0]["days"] == found[0]["old"][0]["days"] == ["2026-12-18"]
        assert "보호자 책 모임" in found[0]["what"] and "교직원 토론" in found[0]["what"]


def test_same_name_positive_pair_does_not_call_confirmation(monkeypatch):
    asked = []
    monkeypatch.setattr(reader, "ask", lambda *args, **kwargs: asked.append(args[2]) or dict(same=[dict(new=1, old=2)]))
    pairs = event_match.extract([row("n", "책 모임", "new")], [row("o", "책 모임", "old")])
    assert len(pairs) == len(asked) == 1 and "questions" not in asked[0]


def test_all_suspect_pairs_share_one_confirmation_call(monkeypatch):
    asked = []

    def ask(site, prompt, data, about, **options):
        asked.append(data)
        if "questions" not in data:
            return dict(same=[dict(new=1, old=4), dict(new=2, old=5)])
        return dict(answers=[dict(**q, same=q["new"] == 3) for q in data["questions"]])

    monkeypatch.setattr(reader, "ask", ask)
    new = [row("n1", "책 토론", "new"), row("n2", "노래 모임", "new"), row("n3", "흙 놀이", "new")]
    old = [row("o1", "춤 모임", "old"), row("o2", "사진 모임", "old"), row("o3", "흙 놀이", "old")]
    choices = []
    pairs = event_match.extract(new, old, choose=choices)
    assert len(asked) == 2 and asked[-1]["questions"] == [dict(new=1, old=4), dict(new=2, old=5), dict(new=3, old=6)]
    assert pairs == [([new[2]], [old[2]])] and len(choices) == 2


def test_event_match_prompt_version():
    assert reader.PROMPT.read_text().splitlines()[0] == "<!-- prompt: event_match · version: v2 · 2026-12-29 -->"


def test_uncertain_pair_without_source_does_not_drop_other_choices():
    lost, new, old = row("l", "흙 놀이", "new"), row("n", "책 토론", "new"), row("o", "춤 모임", "old")
    carried = row("c", "사진 모임", "new") | dict(evidence=dict(carried=True, quote="[TEST] 원문 위치 없는 확인 일정"))
    found, starts = [], dict(new=date(2026, 12, 1), old=date(2026, 12, 1))
    event_match.conflicts([], starts, found, choose=[([lost], [carried]), ([new], [old])])
    assert [item["what"] for item in found] == ["춤 모임 / 책 토론"]


def test_compare_job_saves_disagreement_for_choice_and_never_links_it(monkeypatch):
    from contextlib import nullcontext
    from uuid import uuid4
    from app.modules.documents import answer, compare_jobs

    doc, prior, org = uuid4(), uuid4(), uuid4()
    new, old = [row("n", "책 토론", doc)], [row("o", "춤 모임", prior)]
    source = dict(new=dict(id=doc, start=date(2026, 12, 1)),
                  others=[dict(id=prior, start=date(2026, 12, 1))], names=[])
    saved, linked = [], []
    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(compare_jobs, "transaction", lambda: nullcontext(None))
    monkeypatch.setattr(compare_jobs, "materials", lambda *args: (source, (new, old)))
    monkeypatch.setattr(compare_jobs, "pending", lambda *args: None)
    monkeypatch.setattr(compare_jobs.compare_check, "extract", lambda **kwargs: ([], {}))
    monkeypatch.setattr(reader, "match", lambda *args, **kwargs: {(1, 2)})
    monkeypatch.setattr(reader, "confirm", lambda *args, **kwargs: set())
    monkeypatch.setattr(event_match, "link", lambda *args: linked.extend(args[-1]))
    monkeypatch.setattr(compare_jobs, "save", lambda *args: saved.extend(args[-1]) or [])
    monkeypatch.setattr(compare_jobs.calendar, "sync_reminders", lambda *args: None)
    monkeypatch.setattr(compare_jobs.store, "complete", lambda *args: None)
    compare_jobs.run(dict(org_id=org, source_id=str(doc), id=uuid4()), None)
    assert linked == [] and len(saved) == 1
    assert saved[0]["new"][0]["document_id"] == str(doc) and saved[0]["old"][0]["document_id"] == str(prior)
