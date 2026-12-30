"""[TEST] 정정한 아이의 식단만 사진·옛 출처와 분리해요."""
from copy import deepcopy
from app.core import note_content


def test_meal_correction_keeps_other_children_and_non_meal_corrections():
    old = {'items': [dict(key='meal', label='급식', value='[TEST] 카레',
                          source=dict(type='document', document_id='old', document_title='옛 식단'))]}
    other = deepcopy(old)
    after = deepcopy(old)
    after['items'][0]['value'] = '[TEST] 볶음밥'
    result = note_content.corrected_meals(old, after)
    assert result['items'][0]['meal_photo_hidden'] is True
    assert result['items'][0]['source'] == {'type': 'teacher_input'}
    assert old == other
    assert note_content.corrected_meals(old, deepcopy(old)) == old
    # 다음에 다른 줄을 고칠 때 사진이 다시 붙지 않아요.
    resent = deepcopy(after)
    assert note_content.corrected_meals(result, resent)['items'][0]['meal_photo_hidden'] is True


def test_mock_correction_persists_only_in_target_note(monkeypatch):
    from types import SimpleNamespace
    from app.mock import store, notes, seed
    from app.mock.records import Note
    from app.api.schemas.actions import NoteCorrectIn
    from uuid import uuid4
    store.reset()
    old = {'items': [dict(key='meal', label='급식', value='[TEST] 카레', source=dict(type='teacher_input'))]}
    target, other = [Note(uuid4(), seed.ORG, uuid4(), seed.CHILD, store.now().date(), deepcopy(old), status='sent') for _ in range(2)]
    store.state().notes.update({n.id: n for n in (target, other)})
    store.state().note_inputs[target.input_id] = SimpleNamespace(supplies='', activity_items=[], classroom_id=seed.CLASS_STAR)
    monkeypatch.setattr(notes, 'input_in_scope', lambda *_: None)
    monkeypatch.setattr(notes, '_check_sources', lambda *_: None)
    after = deepcopy(old)
    after['items'][0]['value'] = '[TEST] 볶음밥'
    notes.correct(SimpleNamespace(org_id=seed.ORG, id=seed.TEACHER), target.id,
                  NoteCorrectIn(version=1, content=after, reason_text='[TEST] 식단 정정'))
    assert target.content['items'][0]['meal_photo_hidden'] is True
    assert other.content == old


def test_unchanged_line_does_not_add_a_storage_flag():
    from app.api.schemas.actions import NoteLine

    line = dict(key="day", label="오늘 하루", value="[TEST] 블록 놀이", source=dict(type="teacher_input"))
    assert NoteLine.model_validate(line).model_dump(exclude_none=True) == line
    hidden = dict(line, key="meal", meal_photo_hidden=True)
    assert NoteLine.model_validate(hidden).model_dump(exclude_none=True) == hidden
