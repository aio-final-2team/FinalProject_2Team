"""현재 읽기 범위의 기억을 기존 낱말 검색으로 정렬하고 동점은 최신순을 지켜요."""


def related_first(rows, query, *, content):
    rows = list(rows)
    if not query.strip():
        return rows
    from app.modules.documents.search import score, terms

    words = terms(query)
    return sorted(rows, key=lambda row: -score(words, "", "", content(row)))
