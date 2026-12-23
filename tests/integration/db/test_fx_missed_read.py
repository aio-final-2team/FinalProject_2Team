"""[TEST] 바깥 자료 하나를 못 읽어도 남은 원 자료로 답하고, 못 읽은 자료를 AI와 담임에게 알린다."""

import json
from unittest.mock import Mock

import pytest

from app.modules.documents import embedding, public_sources, reply_service
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import EVENT, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import lookup, stored

KNOWN = "준비물은 물통"
CARD = "물통을 챙겨 주세요."


@pytest.mark.parametrize("broken,label", [(None, None), ("forecast", "기상청 단기예보"), ("law_article", "법령 조문"),
                                          ("meaning", "뜻이 비슷한 원 자료")])
def test_remaining_sources_still_answer(seeded_db, monkeypatch, broken, label):
    upload(f"{EVENT} {KNOWN}")
    question = f"[TEST] 오늘 비 예보와 감염병 법령, {EVENT} 준비물을 알려 주세요."
    with seeded_db.begin() as conn:
        rid = start(conn, body=question)
    embed = Mock(return_value=[])
    if broken == "meaning":
        monkeypatch.setattr(embedding, "enabled", lambda: True)
        monkeypatch.setattr(embedding, "embed", embed)
    for name in ("fetch_forecast", "fetch_law"):
        down = broken and broken.split("_")[0] in name
        monkeypatch.setattr(public_sources, name, Mock(return_value=None, side_effect=TimeoutError if down else None))
    seen = []

    def respond(self, system, user):
        seen.append((system, data := json.loads(user)))
        if self.role == "CHECKER":
            return dict(passed=True, issues=[], answerable=True)
        chunk = next(c for c in data["chunks"] if KNOWN in c["content"])
        return dict(text=CARD, evidence=[dict(chunk_id=chunk["chunk_id"], quote=KNOWN)], no_evidence=False,
                    teacher_note="[TEST] 메모")

    monkeypatch.setattr(reply_service._Model, "json", respond)
    plan = [lookup("오늘 비 예보", "forecast", date=str(TODAY)), lookup("감염병 법령", "law_article", key="infection"),
            lookup(EVENT, "documents", doc_type="notice", query=EVENT),
            lookup("준비물", "documents", doc_type="schedule", query="준비물")]
    result, = run(seeded_db, rid, Reader(dict(care_sources=plan)))
    assert len(seen) == 2 and not result.holds
    # 한 번 실패한 뜻으로 찾기는 같은 답에서 다시 부르지 않는다(지난 답 찾기는 따로 부른다)
    assert [call.args[0] for call in embed.call_args_list if call.args[0] in ([EVENT], ["준비물"])] == [[EVENT]] * (broken == "meaning")
    for system, data in seen:
        assert (label or "") in str(data.get("missed_reads")) and ("missed_reads" in data) == ("missed_reads" in system) == bool(broken)
        # 못 읽은 것을 '조회했는데 없음'으로 알리지 않는다
        assert ("forecast" in str(data["source_context"]["empty_reads"])) == (broken != "forecast")
    with seeded_db.connect() as conn:
        draft = stored(conn, rid)["draft"]
    assert draft["text"] == CARD and draft["teacher_note"].endswith("[TEST] 메모")
    assert (draft["teacher_note"] == "[TEST] 메모") if not broken else label in draft["teacher_note"]
