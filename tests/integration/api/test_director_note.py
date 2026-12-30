"""[TEST] 원장은 끝나지 않은 글이면 어디에든 담임에게 한마디를 남기고, 담임은 그 말을 읽은 뒤에 답을 보내요."""
import pytest

from tests.integration.api.helpers import BASE, decision
from tests.integration.api.test_cards import card_backend as card_backend, create, detail
from tests.integration.api.test_requests import notices

NOTE = "[TEST] 오늘 중에 보호자께 확인 부탁드려요. 도울 일이 있으면 말씀 주세요."


def leave(client, director, cid, version, note=NOTE):
    return client.post(f"{BASE}/cards/{cid}/instructions", headers=director, json=dict(version=version, instruction=note))


def rows(client, who, rid, **params):
    items = client.get(f"{BASE}/cards", headers=who, params=dict(size=100, **params)).json()["items"]
    return [i for i in items if i["request_id"] == rid]


@pytest.mark.parametrize("type", ["inquiry", "complaint", "consultation"])
def test_note_reaches_the_teacher_without_deciding_anything(client, parent, teacher, director, card_backend, type):
    rid, cid = create(client, parent, teacher, type=type, body="[TEST] 요즘 기침을 조금 해요.")
    before, said = detail(client, director, cid), len(notices(card_backend, rid))
    saved = leave(client, director, cid, before["card"]["version"])
    assert saved.status_code == 200, saved.text
    after = detail(client, teacher, cid)
    assert after["director_instruction"]["text"] == NOTE
    # 원장은 말만 했어요. 글의 상태·담당·초안과 목록 자리는 그대로예요.
    assert [after["card"][k] for k in ("status", "assignee", "draft")] == [before["card"][k] for k in ("status", "assignee", "draft")]
    assert after["request"]["status"] == before["request"]["status"] and len(rows(client, director, rid)) == 1
    new, = notices(card_backend, rid)[said:]
    assert str(new["recipient_id"]) == str(before["card"]["assignee"]["id"]) and "원장님" in new["body"]
    # 말의 내용은 알림·이력·보호자 화면에 싣지 않아요.
    assert NOTE not in str(new) and NOTE not in str(after["timeline"])
    assert NOTE not in client.get(f"{BASE}/requests/{rid}", headers=parent).text


def test_changed_instruction_is_what_the_teacher_sees(client, parent, teacher, director, card_backend):
    """보고에 지시한 뒤 고치면, 담임은 마지막 말만 봐요. 여러 번 고쳐도 같아요."""
    rid, cid = create(client, parent, teacher, type="complaint", body="[TEST] 정문에 깨진 유리가 있어요.")
    report = decision(client, teacher, cid, "escalate").json()["next_card_id"]
    assert leave(client, director, report, detail(client, director, report)["card"]["version"]).status_code == 200
    for changed in ("[TEST] 정문 확인 뒤 안전선도 쳐 주세요.", "[TEST] 안전선 사진도 부탁드려요."):
        said = len(notices(card_backend, rid))
        saved = leave(client, director, cid, detail(client, director, cid)["card"]["version"], changed)
        assert saved.status_code == 200, saved.text
        seen = detail(client, teacher, cid)
        assert seen["director_instruction"]["text"] == changed
        assert [e["quote"] for e in seen["evidence"] if e.get("source_kind") == "director_instruction"] in ([], [changed])
        assert len(notices(card_backend, rid)) == said + 1
    assert detail(client, director, report)["director_instruction"]["text"] == changed


def test_teacher_who_had_the_post_open_reads_the_note_before_sending(client, parent, teacher, director):
    _, cid = create(client, parent, teacher, type="inquiry")
    opened = detail(client, teacher, cid)["card"]["version"]
    assert leave(client, director, cid, opened).status_code == 200
    blocked = decision(client, teacher, cid, version=opened)
    assert blocked.status_code == 409
    error = blocked.json()["error"]
    assert error["code"] == "CARD_VERSION_CONFLICT" and error["details"]["director_instruction"]
    assert "원장님이 이 글에 말을 남겼어요" in error["message"]
    assert decision(client, teacher, cid, version=detail(client, teacher, cid)["card"]["version"]).status_code == 200


def test_closed_post_and_reply_waiting_for_the_report_say_why(client, parent, teacher, director):
    _, sent = create(client, parent, teacher, type="inquiry")
    assert decision(client, teacher, sent).status_code == 200
    _, waiting = create(client, parent, teacher, type="inquiry", body="[TEST] 준비물을 알려 주세요.")
    assert decision(client, teacher, waiting, "escalate").status_code == 200
    for cid, why in ((sent, "끝난 글"), (waiting, "원장 보고에서")):
        refused = leave(client, director, cid, detail(client, director, cid)["card"]["version"])
        assert refused.status_code == 409 and why in refused.json()["error"]["message"]
        assert detail(client, teacher, cid)["director_instruction"] is None


def test_instructed_post_is_one_row_and_not_counted_as_finished(client, parent, teacher, director):
    rid, cid = create(client, parent, teacher, type="inquiry")
    report = decision(client, teacher, cid, "escalate").json()["next_card_id"]
    finished = client.get(f"{BASE}/overview", headers=director).json()["done_today"]
    assert leave(client, director, report, 1).status_code == 200
    assert [r["id"] for r in rows(client, director, rid)] == [cid] and not rows(client, director, rid, filter="done")
    assert client.get(f"{BASE}/overview", headers=director).json()["done_today"] == finished
    assert decision(client, teacher, cid, version=detail(client, teacher, cid)["card"]["version"]).status_code == 200
    assert [r["id"] for r in rows(client, director, rid, filter="done")] == [cid]
