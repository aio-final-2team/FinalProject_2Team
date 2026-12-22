"""[TEST] 흔한 부탁 말만 겹친 문서 줄은 같은 행사로 보지 않아요(12월 통신문·일정표, 햇님반·별빛반)."""
from datetime import date
from pathlib import Path

import pytest

from app.modules.daily_notes.review import teacher_supplies_check
from app.modules.documents import parse_document
from app.modules.documents import ports as documents

FIXTURES = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "kg-demo-01"
DOCS = [parse_document(p.read_text(encoding="utf-8")) for kind in ("notice", "schedule")
        for p in sorted(FIXTURES.glob(f"{kind}/*.md"))]
DAY = date(2026, 12, 15)
ROOMS = {"햇님반": "C5", "별빛반": "C4"}

# 선생님이 흔히 쓰는 준비물 문장 20개
COMMON = [
    "실내화를 가져와 주세요", "가족사진 한 장을 보내 주세요", "12월 23일 크리스마스 행사에 쓸 양말",
    "여벌 옷 한 벌을 가방에 넣어 주세요", "물통에 이름을 써서 보내 주세요", "내일 체육 활동이 있어 운동화를 신겨 보내 주세요",
    "손수건을 챙겨 주세요", "색연필을 준비해 주세요", "낮잠 이불을 가져와 주세요", "우유갑 두 개를 모아 보내 주세요",
    "칫솔과 컵을 챙겨 보내 주세요", "따뜻한 외투를 입혀 보내 주세요", "모자와 장갑을 챙겨 주세요", "빈 휴지심 세 개를 보내 주세요",
    "좋아하는 그림책 한 권을 가져와 주세요", "마스크 두 장을 가방에 넣어 주세요", "비 오는 날을 대비해 우산을 챙겨 주세요",
    "수건 한 장을 보내 주세요", "간식 도시락을 준비해 주세요", "양치 도구를 챙겨 보내 주세요",
]
# 문서에서 행사 날짜와 같은 줄에 있지만 다른 문장에 적힌 준비물
OTHER_SENTENCE = ["내일 물통", "내일 실내화 가방", "크리스마스 행사에 쓸 양말", "내일 원 가방", "내일 흰 양말"]


def lookup_for(room):
    # 운영 조회와 같이 공개 범위·적용일·반으로 거른 조각 중 검색 1순위만 넘겨요.
    rows = [dict(id=f"{d.meta.id}#{c.index}", chunk_id=f"{d.meta.id}#{c.index}", document_id=d.meta.id,
                 source=d.meta.doc_type, content=c.content, document_title=d.meta.title, location=c.location,
                 effective_from=d.meta.effective_from, vector_score=None)
            for d in DOCS for c in d.chunks
            if d.meta.visibility in ("parents", "all") and d.meta.effective_from <= DAY
            and (not d.meta.classroom_keys or room in d.meta.classroom_keys)]

    def lookup(query):
        ranked = documents.rank_chunks(rows, query, DAY, len(rows))
        top = {r["chunk_id"] for r in ranked if r["score"] == ranked[0]["score"]}
        return [r for r in rows if r["chunk_id"] in top]
    return lookup


@pytest.mark.parametrize("room", ROOMS.values(), ids=ROOMS.keys())
def test_common_supply_sentences_have_no_date_check(room):
    lookup = lookup_for(room)
    assert [s for s in COMMON if teacher_supplies_check(DAY, s, lookup)] == []


@pytest.mark.parametrize("room", ROOMS.values(), ids=ROOMS.keys())
@pytest.mark.parametrize("sentence", OTHER_SENTENCE)
def test_item_beside_event_date_has_no_check(room, sentence):
    assert teacher_supplies_check(DAY, sentence, lookup_for(room)) is None


@pytest.mark.parametrize("room", ROOMS.values(), ids=ROOMS.keys())
@pytest.mark.parametrize("sentence", ["12월 19일 재롱잔치 의상", "12월 22일 크리스마스 선물", "12/23(목) 크리스마스 선물",
                                      "내일 김장 체험", "12월 19일 재롱잔치 흰 양말"])
def test_real_date_conflict_still_held(room, sentence):
    hold = teacher_supplies_check(DAY, sentence, lookup_for(room))
    assert hold and hold.code.value == "H1"


@pytest.mark.parametrize("room", ROOMS.values(), ids=ROOMS.keys())
def test_matching_event_date_has_no_check(room):
    assert teacher_supplies_check(DAY, "12월 18일 재롱잔치 흰 양말", lookup_for(room)) is None
