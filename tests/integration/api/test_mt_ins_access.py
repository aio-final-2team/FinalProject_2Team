"""[TEST] 모의 저장소에서 통계 요청으로 실제 DB에 연결하지 않는다."""

URL = "/api/v1/staff/insights/edits"


def test_director_only(client, director, teacher, parent):
    assert client.get(URL).status_code == 401
    for token in (teacher, parent):
        denied = client.get(URL, headers=token)
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "FORBIDDEN_ROLE"
    data = client.get(URL, headers=director).json()
    assert data["items"] == [] and data["org_reactions"] == {}
    assert "[TEST] 본문" not in str(data)


def test_invalid_scope_and_query(client, director):
    from app.mock import seed

    denied = client.get(URL, params={"classroom_id": str(seed.NEIGHBORHOOD_CLASS)}, headers=director)
    assert denied.status_code == 404
    invalid = client.get(URL, params={"since": "[TEST] 본문"}, headers=director)
    assert invalid.status_code == 422 and "[TEST] 본문" not in invalid.text
