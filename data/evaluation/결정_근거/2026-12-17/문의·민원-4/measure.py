"""[TEST] 날짜가 있는 가상 문의와 가상 유사도 점수로 실제 정렬 함수를 비교해요."""
import importlib.util
import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app.modules.documents import search

TODAY = date(2026, 12, 17)


def fixture(index):
    topic = ("점심 메뉴", "체험 준비물", "상담 시간")[index % 3]
    query = f"12월 17일 {topic} 안내"
    rows = []
    for item in range(20):
        current = item < 10
        gold = item == index % 10
        # 정답의 낱말 일치와 가상 벡터 순위를 별개로 움직여, 각 검색의 실패 조건을 살펴요.
        content = (f"12월 17일 {topic} 안내: 정답 자료예요." if index % 2 == 0 else "해당 날짜에 확정한 내용이에요.") if gold else (
            f"12월 17일 {topic} 안내: 참고 자료예요." if item % 3 == 0 else f"12월 {topic} 참고 내용이에요.")
        similarity = (0.95 if index % 4 < 2 else 0.35) if gold else 0.40 + ((item * 7 + index) % 11) * 0.05
        rows.append(dict(chunk_id=item + 1, document_title=f"[TEST] {topic} 자료 {item}", location="본문",
                         effective_from=TODAY if current else date(2027, 1, 1), content=content,
                         vector_score=similarity))
    return dict(case=index, query=query, gold=index % 10 + 1, rows=rows)


def main():
    fixtures = [fixture(i) for i in range(60)]
    output = []
    for repeat in (1, 2, 3):
        for case in fixtures:
            for mode in ("lexical", "vector", "hybrid"):
                for top_k in (5, 8):
                    rows = [dict(r, vector_score=None) if mode == "lexical" else r for r in case["rows"]]
                    # rank 함수의 가중치만 분리해 벡터 단독을 0.5*유사도로 정렬해요. 순서는 변하지 않아요.
                    if mode == "vector":
                        with patch.object(search, "score", return_value=0.0):
                            found = search.rank(rows, case["query"], TODAY, top_k)
                    else:
                        found = search.rank(rows, case["query"], TODAY, top_k)
                    ids = [r["chunk_id"] for r in found]
                    future = sum(r["effective_from"] > TODAY for r in found)
                    assert len(ids) == top_k and future <= top_k // 2
                    output.append(dict(case=case["case"], repeat=repeat, mode=mode, top_k=top_k,
                                       gold=case["gold"], picked=ids, hit=case["gold"] in ids, upcoming=future))
    summary = []
    for repeat in (1, 2, 3):
        for mode in ("lexical", "vector", "hybrid"):
            for top_k in (5, 8):
                group = [r for r in output if (r["repeat"], r["mode"], r["top_k"]) == (repeat, mode, top_k)]
                summary.append(dict(repeat=repeat, mode=mode, top_k=top_k, cases=len(group),
                                    hits=sum(r["hit"] for r in group), upcoming=sum(r["upcoming"] for r in group)))
    environment = {name: importlib.util.find_spec(name) is not None for name in ("sentence_transformers", "torch")}
    result = dict(commit="ad2958df", strength="측정(가상 분포)", external_model_calls=0,
                  vectors="synthetic_similarity_scores_not_model_embeddings", environment=environment,
                  fixtures=fixtures, summary=summary, cases=output)
    Path(__file__).with_name("results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
    print("[TEST]", summary[:6], "repeat_counts=3", environment)


if __name__ == "__main__":
    main()
