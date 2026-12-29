"""[TEST] 준비물 확인 후 원문 복원은 DB와 mock에서 같은 규칙을 써요."""
from copy import deepcopy
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core.db import transaction
from app.mock import store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import note_backend, confirm_all, batch  # noqa: F401
from tests.integration.api.test_resources import draft, note_list


@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_resolved_supplies_restores_sentence_and_reaches_parent(
        client, teacher, parent, note_backend, edited, existing):  # noqa: F811
    sentence = "[TEST] 내일 별빛축제 수건"
    assert draft(client, teacher, activities="[TEST] 놀이", supplies=sentence).status_code == 202
    listed = note_list(client, teacher).json()["items"]
    from app.mock import seed
    note = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    content = deepcopy(note["content"])
    content["items"] = [line for line in content["items"] if line["key"] != "supplies"]
    checks = [dict(id="qa24", item_key="supplies", kind="date_check", sentence=sentence,
                   problem="준비물 행사 날짜와 요일을 확인해 주세요.")]
    if note_backend == "mock":
        saved = store.state().notes[UUID(note["id"])]
        saved.content, saved.open_checks, saved.status = content, checks, "needs_check"
    else:
        import json
        with transaction() as conn:
            conn.execute(text("UPDATE daily_notes SET content=CAST(:content AS jsonb), "
                              "open_checks=CAST(:checks AS jsonb),status='needs_check' WHERE id=:id"),
                         dict(id=note["id"], content=json.dumps(content), checks=json.dumps(checks)))
    supplied = deepcopy(content)
    if existing:
        supplied["items"].append(dict(key="supplies", label="준비물", value="[TEST] 직접 편집한 수건",
                                      source=dict(type="teacher_input")))
    body = dict(resolved_checks=["qa24"], confirm=True)
    if edited or existing:
        body["content"] = supplied
    result = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json=body)
    assert result.status_code == 200, result.text
    restored = result.json()["note"]
    lines = [line for line in restored["content"]["items"] if line["key"] == "supplies"]
    assert len(lines) == 1 and lines[0]["value"] == ("[TEST] 직접 편집한 수건" if existing else sentence)
    assert lines[0]["source"]["type"] == "teacher_input"
    assert client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher,
                        json=dict(confirm=True)).json()["note"]["content"] == restored["content"]
    confirm_all(client, teacher, note_list(client, teacher).json()["items"])
    assert client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json()["sent_count"] == 20
    parent_note = next(n for n in client.get(BASE + "/daily-notes", headers=parent,
                                               params={"date": batch()["note_date"]}).json()["items"]
                       if n["id"] == note["id"])
    from tests.integration.api.helpers import parent_note_content
    assert parent_note["content"] == parent_note_content(restored["content"], note_backend)
