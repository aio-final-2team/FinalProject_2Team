"""[TEST] 안내문 문장별 대상 확인(장부 Y-430): 한 조각에 세 반의 말이 섞여도 아이마다 맞는 문장에만 '해당'이 붙는다."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.documents import audience, search
from app.modules.documents.search import search_documents

NAP = "낮잠은 만 3세 새싹반만 잡니다."
REST = "만 4세 별빛반과 만 5세 햇님반은 휴식 시간입니다."
QUILT = "낮잠 이불은 2주에 한 번 금요일에 보내 주세요."
BODY = f"## 낮잠과 이불\n{NAP}\n{REST}\n{QUILT}\n"
SPROUT = uuid4()


class Fake:
    """모델 대역: 시험에서는 문장 글로 적은 제안을, 코드가 AI에 준 문장 번호로 바꿔 돌려준다."""

    def __init__(self, items):
        self.items = items

    def json(self, system, user):
        import json

        chunks = {c["index"]: {s["text"]: s["n"] for s in c["sentences"]} for c in json.loads(user)["chunks"]}
        return {"items": [{**{k: v for k, v in item.items() if k not in ("text", "reason")},
                           "n": chunks[item["index"]][item["text"]], "because": chunks[item["index"]][item["reason"]]}
                          for item in self.items]}


def rooms_json(*ids):
    return {"kind": "classrooms", "classroom_ids": [str(i) for i in ids]}


def proposals():
    return [dict(index=0, text=NAP, kind="age", ages=[3], reason=NAP),
            dict(index=0, text=REST, kind="classrooms", classroom_ids=[str(seed.CLASS_STAR), str(seed.CLASS_SUN)], reason=REST),
            dict(index=0, text=QUILT, kind="age", ages=[3], reason=NAP)]


def who(login):
    role = "director" if login == "director01" else "teacher"
    user = {"director01": seed.DIRECTOR, "teacher01": seed.TEACHER, "teacher02": seed.TEACHER_OTHER}[login]
    return SimpleNamespace(id=user, org_id=seed.ORG, role=role)


def headers(client, login):
    response = client.post("/api/v1/auth/login", json={"login_id": login, "password": "demo1234"})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def upload(client, login, name="낮잠 안내.txt", body=BODY, rooms=(), **extra):
    data = {"doc_type": "notice", "visibility": "all", "effective_from": "2026-11-23",
            "classroom_ids[]": [str(r) for r in rooms], **extra}
    response = client.post("/api/v1/documents", headers=headers(client, login), data=data,
                           files={"file": (name, body.encode("utf-8"), "text/plain")})
    assert response.status_code == 202, response.text
    return response.json()["document"]["id"]


@pytest.fixture
def sprout(seeded_db):
    """만 3세 새싹반(시드에는 만 4·5세 반뿐이라 시험용으로 더한다)."""
    with seeded_db.begin() as connection:
        connection.execute(text("INSERT INTO classrooms (id,org_id,name,age_group,school_year) VALUES (:id,:org,'새싹반',3,2026)"),
                           {"id": SPROUT, "org": seed.ORG})
    return SPROUT


def chunks_for(room, query="낮잠 이불 금요일"):
    with search.transaction() as connection:
        rows = search.active_chunks(connection, seed.ORG, ["notice"], room, search.datetime.now(search.KST).date())
    return search.rank(rows, query, search.datetime.now(search.KST).date(), 8)


def confirm_all(document_id, items=None, login="director01"):
    items = items or [
        dict(chunk_index=0, text=NAP, target={"kind": "age", "ages": [3]}),
        dict(chunk_index=0, text=REST, target=rooms_json(seed.CLASS_STAR, seed.CLASS_SUN)),
        dict(chunk_index=0, text=QUILT, target={"kind": "age", "ages": [3]})]
    return audience.confirm(who(login), document_id, items)


def verdicts(room):
    found = chunks_for(room)
    assert len(found) == 1, "조각은 빼지 않아요"
    return {line["text"]: line["applies"] for line in found[0]["audience_lines"]}


def test_before_confirmation_nothing_changes(db_client, sprout):
    document = upload(db_client, "director01")
    view = audience.suggest(who("director01"), document, Fake(proposals()))
    assert view["proposed_count"] == 3 and view["confirmed_count"] == 0
    found = chunks_for(seed.CLASS_STAR)
    assert len(found) == 1 and "audience_lines" not in found[0]  # 확인 안 된 제안은 답에 안 쓴다


def test_one_chunk_with_three_classes_each_child_gets_only_matching_marks(db_client, sprout):
    document = upload(db_client, "director01")
    audience.suggest(who("director01"), document, Fake(proposals()))
    confirm_all(document)
    assert verdicts(sprout) == {NAP: True, REST: False, QUILT: True}        # 만 3세
    assert verdicts(seed.CLASS_STAR) == {NAP: False, REST: True, QUILT: False}  # 만 4세
    assert verdicts(seed.CLASS_SUN) == {NAP: False, REST: True, QUILT: False}   # 만 5세
    fact = chunks_for(seed.CLASS_STAR)[0]["audience_lines"][0]["fact"]
    assert "만 3세 반" in fact and "만 4세" in fact and "해당 안 돼요" in fact


def test_parent_search_carries_the_marks_and_keeps_the_chunk_text(db_client, sprout):
    document = upload(db_client, "director01")
    confirm_all(document)
    parent = SimpleNamespace(id=seed.PARENT, org_id=seed.ORG, role="parent")
    found = search_documents(parent, str(seed.ORG), "notice", "낮잠 이불 금요일", classroom_id=seed.CLASS_STAR)["chunks"]
    assert NAP in found[0]["content"] and QUILT in found[0]["content"]
    assert {line["text"]: line["applies"] for line in found[0]["audience_lines"]}[QUILT] is False


def test_whole_org_and_unknown_age(db_client, seeded_db):
    document = upload(db_client, "director01")
    audience.confirm(who("director01"), document, [dict(chunk_index=0, text=REST, target={"kind": "all"}),
                                                  dict(chunk_index=0, text=NAP, target={"kind": "age", "ages": [3]})])
    nameless = uuid4()
    with seeded_db.begin() as connection:
        connection.execute(text("INSERT INTO classrooms (id,org_id,name,age_group,school_year) VALUES (:id,:org,'미정반',NULL,2026)"),
                           {"id": nameless, "org": seed.ORG})
    lines = {line["text"]: line for line in chunks_for(nameless)[0]["audience_lines"]}
    assert lines[REST]["applies"] is True and "원 전체 안내예요" in lines[REST]["fact"] and "해당돼요" not in lines[REST]["fact"]
    assert lines[NAP]["applies"] is None and "알 수 없어요" in lines[NAP]["fact"]


def test_suggest_again_replaces_unconfirmed_but_never_touches_confirmed(db_client, sprout):
    document = upload(db_client, "director01")
    audience.suggest(who("director01"), document, Fake(proposals()))
    audience.confirm(who("director01"), document, [dict(chunk_index=0, text=NAP, target={"kind": "age", "ages": [4]})])
    view = audience.suggest(who("director01"), document, Fake([proposals()[0]]))  # 이번엔 한 줄만 제안
    lines = {line["text"]: line for chunk in view["chunks"] for line in chunk["lines"]}
    assert set(lines) == {NAP}                                       # 확인 안 된 옛 제안 둘은 사라짐
    assert lines[NAP]["confirmed"] == {"kind": "age", "ages": [4]}   # 사람이 고친 확인은 그대로
    assert lines[NAP]["proposed"] == {"kind": "age", "ages": [3]}    # AI 제안은 따로 보임


def test_unconfirm_removes_the_line(db_client, sprout):
    document = upload(db_client, "director01")
    confirm_all(document)
    view = audience.confirm(who("director01"), document, [dict(chunk_index=0, text=REST, target=None)])
    assert view["confirmed_count"] == 2
    assert REST not in verdicts(sprout)


def test_bad_confirmations_are_rejected(db_client, sprout):
    from app.core.errors import ApiError

    document = upload(db_client, "teacher01", rooms=[seed.CLASS_STAR])
    for item in (dict(chunk_index=0, text="원문에 없는 문장", target={"kind": "all"}),
                 dict(chunk_index=0, text="3세", target={"kind": "age", "ages": [3]}),      # 원문에 들어 있어도 문장 전체가 아니면 안 받는다
                 dict(chunk_index=0, text="이불은 2주에", target={"kind": "age", "ages": [3]}),
                 dict(chunk_index=7, text=NAP, target={"kind": "all"}),
                 dict(chunk_index=0, text=NAP, target={"kind": "age", "ages": [9]}),
                 dict(chunk_index=0, text=NAP, target=rooms_json(uuid4())),
                 dict(chunk_index=0, text=NAP, target=rooms_json(seed.CLASS_SUN))):  # 이 문서가 닿지 않는 반
        with pytest.raises(ApiError) as error:
            audience.confirm(who("teacher01"), document, [item])
        assert error.value.status == 422, item


def test_permissions_by_document_scope(db_client, sprout):
    class_doc = upload(db_client, "teacher01", rooms=[seed.CLASS_STAR])
    org_doc = upload(db_client, "director01", name="원 전체.txt", body=BODY + "\n")
    url = "/api/v1/documents/{}/audience"
    mine, other, director = (headers(db_client, n) for n in ("teacher01", "teacher02", "director01"))
    assert db_client.get(url.format(class_doc), headers=mine).status_code == 200
    assert db_client.get(url.format(class_doc), headers=other).status_code == 404   # 다른 반 선생님은 없는 것처럼
    body = {"lines": [{"chunk_index": 0, "text": NAP, "target": {"kind": "age", "ages": [3]}}]}
    assert db_client.put(url.format(class_doc), headers=other, json=body).status_code == 404
    assert db_client.put(url.format(class_doc), headers=mine, json=body).status_code == 200
    assert db_client.put(url.format(org_doc), headers=mine, json=body).status_code == 403  # 원 전체 자료는 원장만
    assert db_client.put(url.format(org_doc), headers=director, json=body).status_code == 200
    parent = headers(db_client, "parent01")
    assert db_client.get(url.format(org_doc), headers=parent).status_code == 403
    assert db_client.post(url.format(org_doc) + "/suggestions", headers=other).status_code == 403


def test_api_round_trip_and_suggest_failure_is_503(db_client, sprout, monkeypatch):
    document = upload(db_client, "director01")
    director = headers(db_client, "director01")
    monkeypatch.setattr(audience, "_model", lambda: Fake(proposals()))
    view = db_client.post(f"/api/v1/documents/{document}/audience/suggestions", headers=director).json()["audience"]
    assert view["proposed_count"] == 3 and len(view["classrooms"]) == 3 and view["chunks"][0]["lines"][0]["proposed"]
    class Broken:
        def json(self, system, user):
            raise RuntimeError("down")
    monkeypatch.setattr(audience, "_model", lambda: Broken())
    assert db_client.post(f"/api/v1/documents/{document}/audience/suggestions", headers=director).status_code == 503


def test_new_version_does_not_inherit_confirmations(db_client, sprout):
    old = upload(db_client, "director01")
    confirm_all(old)
    new = upload(db_client, "director01", name="낮잠 안내 새 판.txt", body=BODY.replace("2주에 한 번", "3주에 한 번"),
                 replaces_document_id=old)
    view = audience.view(who("director01"), new)
    assert view["confirmed_count"] == 0 and view["reconfirm_needed"] is True
    assert all("audience_lines" not in c for c in chunks_for(sprout))   # 새 판 조각엔 옛 확인이 안 붙는다
    assert audience.view(who("director01"), old)["reconfirm_needed"] is False


def test_changed_chunk_text_drops_the_stale_confirmation(db_client, sprout, seeded_db):
    document = upload(db_client, "director01")
    confirm_all(document)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE document_chunks SET content=replace(content,:old,'다른 내용이에요.') WHERE document_id=:id"),
                           {"old": QUILT, "id": document})
    assert set(verdicts(sprout)) == {NAP, REST}


def test_document_detail_response_does_not_carry_the_audience_lines(db_client, sprout):
    document = upload(db_client, "director01")
    confirm_all(document)
    detail = db_client.get(f"/api/v1/documents/{document}", headers=headers(db_client, "director01")).json()["document"]
    assert "audience" not in json_text(detail)
    assert set(detail["chunks"][0]) == {"index", "location", "content", "suspicious"}


def json_text(value):
    import json
    return json.dumps(value, ensure_ascii=False)


def test_org_purge_and_qa_reset_delete_the_audience_rows_too(db_client, sprout, seeded_db):
    from app.maintenance import purge_org
    from db.seeds import qa_orgs

    document = upload(db_client, "director01")
    audience.suggest(who("director01"), document, Fake(proposals()))
    confirm_all(document)
    count = "SELECT count(*) FROM document_chunk_audiences WHERE org_id=:org"
    with seeded_db.connect() as connection:
        assert connection.scalar(text(count), {"org": seed.ORG}) == 3
    assert "document_chunk_audiences" in qa_orgs.DELETE_ORDER  # QA 초기화·원 삭제가 같은 목록을 쓴다
    assert qa_orgs.DELETE_ORDER.index("document_chunk_audiences") < qa_orgs.DELETE_ORDER.index("document_chunks")
    assert purge_org.purge(seed.ORG)["counts"]["document_chunk_audiences"] == 3
    assert purge_org.purge(seed.ORG, apply=True)["counts"]["document_chunk_audiences"] == 3
    with seeded_db.connect() as connection:
        assert connection.scalar(text(count), {"org": seed.ORG}) == 0
