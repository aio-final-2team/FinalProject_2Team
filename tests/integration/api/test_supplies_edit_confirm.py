"""[TEST] 준비물을 고쳐 저장하면 옛 준비물 확인은 바로 사라지고, 확인(확정)도 바로 돼요."""

import json
from copy import deepcopy
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_daily_notes import batch, confirm_all, note_backend  # noqa: F401
from tests.integration.api.test_resources import draft, note_list


def _set_note(note_backend, note_id, content, checks, status="needs_check"):
    if note_backend == "mock":
        saved = store.state().notes[UUID(note_id)]
        saved.content, saved.open_checks, saved.status = deepcopy(content), deepcopy(checks), status
    else:
        with transaction() as conn:
            conn.execute(
                text(
                    "UPDATE daily_notes SET content=CAST(:content AS jsonb), "
                    "open_checks=CAST(:checks AS jsonb), status=:status WHERE id=:id"
                ),
                dict(id=note_id, content=json.dumps(content), checks=json.dumps(checks), status=status),
            )


def _check(cid, item_key, kind="date_check", sentence=None, problem="[TEST] 확인해 주세요"):
    return dict(
        id=cid, item_key=item_key, kind=kind, problem=problem,
        action="[TEST] 맞게 고쳐 주세요", sentence=sentence, request_id=None,
    )


def _with_supplies(content, value):
    updated = deepcopy(content)
    rest = [line for line in updated["items"] if line["key"] != "supplies"]
    if value is not None:
        rest.append(dict(key="supplies", label="준비물", value=value, source=dict(type="teacher_input")))
    updated["items"] = rest
    return updated


def test_edit_supplies_drops_old_check_and_keeps_other_checks(client, teacher, note_backend):  # noqa: F811
    old = "[TEST] 12/29 별빛축제 수건"
    new = "[TEST] 1월 4일 물통"
    assert draft(client, teacher, activities="[TEST] 놀이", supplies=old).status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    checks = [
        _check("sup-old", "supplies", sentence=old, problem="[TEST] 준비물이 자료와 달라 보여요."),
        _check("child-keep", "child", kind="sensitive", sentence="[TEST] 낮잠", problem="[TEST] 아이 메모 확인"),
    ]
    _set_note(note_backend, note["id"], _with_supplies(note["content"], old), checks)

    res = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(note["content"], new)},
    )
    assert res.status_code == 200, res.text
    saved = res.json()["note"]
    assert [c["id"] for c in saved["open_checks"]] == ["child-keep"]
    assert saved["status"] == "needs_check"
    assert [l["value"] for l in saved["content"]["items"] if l["key"] == "supplies"] == [new]


def test_edit_supplies_confirms_immediately_without_resolved_checks(client, teacher, note_backend):  # noqa: F811
    old = "[TEST] 12/29 별빛축제 수건"
    new = "[TEST] 여벌 옷 한 벌"
    assert draft(client, teacher, activities="[TEST] 놀이", supplies=old).status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    checks = [_check("sup-old", "supplies", sentence=old, problem="[TEST] 준비물 날짜 확인")]
    _set_note(note_backend, note["id"], _with_supplies(note["content"], old), checks)

    res = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(note["content"], new), "confirm": True},
    )
    assert res.status_code == 200, res.text
    saved = res.json()["note"]
    assert saved["status"] == "ready"
    assert saved["open_checks"] == []
    assert [l["value"] for l in saved["content"]["items"] if l["key"] == "supplies"] == [new]


@pytest.mark.parametrize("mode", ["add_missing", "append"])
def test_add_or_append_supplies_clears_check_and_confirms(client, teacher, note_backend, mode):  # noqa: F811
    old = "[TEST] 물통" if mode == "append" else ""
    new = "[TEST] 물통, 수건 추가" if mode == "append" else "[TEST] 새로 적은 실내화"
    assert draft(client, teacher, activities="[TEST] 놀이", supplies=old).status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    content = _with_supplies(note["content"], old if mode == "append" else None)
    checks = [_check("sup-old", "supplies", sentence=old or None)]
    _set_note(note_backend, note["id"], content, checks)

    res = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(content, new), "confirm": True},
    )
    assert res.status_code == 200, res.text
    saved = res.json()["note"]
    assert saved["status"] == "ready" and saved["open_checks"] == []
    assert [l["value"] for l in saved["content"]["items"] if l["key"] == "supplies"] == [new]


def test_cancel_confirm_edit_supplies_and_reconfirm(client, teacher, note_backend):  # noqa: F811
    assert draft(client, teacher, activities="[TEST] 놀이", supplies="[TEST] 처음 수건").status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    assert client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={"confirm": True}).status_code == 200

    # 확정 취소 -> 준비물 수정 -> 바로 다시 확정
    cancelled = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={"confirm": False})
    assert cancelled.status_code == 200 and cancelled.json()["note"]["status"] == "draft"
    edited = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(note["content"], "[TEST] 바꾼 수건"), "confirm": True},
    )
    assert edited.status_code == 200
    assert edited.json()["note"]["status"] == "ready" and edited.json()["note"]["open_checks"] == []

    # 확정 상태에서 바로 준비물 고쳐 저장(보내기 전 미리보기 흐름)
    preview_edit = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(edited.json()["note"]["content"], "[TEST] 마지막 수건"), "confirm": True},
    )
    assert preview_edit.status_code == 200
    assert preview_edit.json()["note"]["status"] == "ready" and preview_edit.json()["note"]["open_checks"] == []
    assert [l["value"] for l in preview_edit.json()["note"]["content"]["items"] if l["key"] == "supplies"] == [
        "[TEST] 마지막 수건"
    ]


def test_editing_only_other_line_keeps_supplies_check(client, teacher, note_backend):  # noqa: F811
    old = "[TEST] 12/29 별빛축제 수건"
    assert draft(client, teacher, activities="[TEST] 놀이", supplies=old).status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    content = _with_supplies(note["content"], old)
    checks = [_check("sup-old", "supplies", sentence=old)]
    _set_note(note_backend, note["id"], content, checks)

    changed_day = deepcopy(content)
    for line in changed_day["items"]:
        if line["key"] == "day":
            line["value"] = "[TEST] 바뀐 오늘 하루"

    res = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={"content": changed_day, "confirm": True})
    err(res, 409, "INVALID_TRANSITION")
    res_save = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={"content": changed_day})
    assert res_save.status_code == 200
    assert [c["id"] for c in res_save.json()["note"]["open_checks"]] == ["sup-old"]


def test_removing_notice_derived_supplies_drops_check_and_confirms(client, teacher, note_backend):  # noqa: F811
    assert draft(client, teacher, activities="[TEST] 놀이", supplies="").status_code == 202
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    content = _with_supplies(note["content"], "[TEST] 통신문에서 가져온 물통")
    checks = [_check("sup-doc", "supplies", sentence="[TEST] 통신문에서 가져온 물통")]
    _set_note(note_backend, note["id"], content, checks)

    res = client.patch(
        f"{BASE}/daily-notes/{note['id']}", headers=teacher,
        json={"content": _with_supplies(content, None), "confirm": True},
    )
    assert res.status_code == 200, res.text
    saved = res.json()["note"]
    assert saved["status"] == "ready" and saved["open_checks"] == []
    assert not any(l["key"] == "supplies" for l in saved["content"]["items"])


def test_other_day_edit_supplies_confirms_and_sends(client, teacher, note_backend):  # noqa: F811
    other_day = (store.now().date() - timedelta(days=2)).isoformat()
    old = "[TEST] 지난날 12/29 수건"
    new = "[TEST] 지난날 여벌 양말"
    assert draft(client, teacher, note_date=other_day, activities="[TEST] 산책", supplies=old).status_code == 202
    listed = client.get(
        f"{BASE}/daily-notes", headers=teacher,
        params={"classroom_id": str(seed.CLASS_STAR), "date": other_day, "size": 100},
    ).json()["items"]
    assert len(listed) == 20
    target = listed[0]
    _set_note(note_backend, target["id"], _with_supplies(target["content"], old), [_check("sup-past", "supplies", sentence=old)])

    edited = client.patch(
        f"{BASE}/daily-notes/{target['id']}", headers=teacher,
        json={"content": _with_supplies(target["content"], new), "confirm": True},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["note"]["status"] == "ready" and edited.json()["note"]["open_checks"] == []
    confirm_all(client, teacher, [n for n in listed if n["id"] != target["id"]])
    sent = client.post(BASE + "/daily-notes/send", headers=teacher, json={**batch(), "note_date": other_day})
    assert sent.status_code == 200 and sent.json()["sent_count"] == 20
