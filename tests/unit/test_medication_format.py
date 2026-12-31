"""[TEST] 수치·시계 형식만 검사하고 식후 같은 때와 빈 칸은 막지 않아요."""
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from app.api.schemas.requests import MedicationIn, CareUpdateIn
from app.core.care import care_view, check_decision
from app.core.errors import ApiError


@pytest.mark.parametrize('fields', [{'medication_time': '99:88'}, {'medication_time': '25시99분'}])
@pytest.mark.parametrize('decision,status', [('confirm', 'received'), ('complete', 'assigned')])
def test_invalid_medication_never_reaches_confirmation(fields, decision, status):
    care = care_view([], 'medication', dict(medication_name='[TEST] 시럽', medication_dose='5ml', medication_time='점심 먹고') | fields)
    care['confirmed_at'] = '2026-12-30' if status == 'assigned' else None
    with pytest.raises(ApiError):
        check_decision('medication', status, care, SimpleNamespace(decision=decision, version=1, pickup_guardian_id=None))


@pytest.mark.parametrize('field,value', [('medication_dose', '-5ml'), ('medication_dose', '0ml'),
                                        ('medication_time', '99:88'), ('medication_time', '25시99분')])
def test_invalid_explicit_fields_are_questioned_before_sending(field, value):
    for schema, extra in [(MedicationIn, {}), (CareUpdateIn, {'version': 1})]:
        with pytest.raises(ValidationError):
            schema(**extra, **{field: value})


@pytest.mark.parametrize('when', ['점심 먹고', '오전 10시', '11:00', '오전 12시', '오후 3시 반'])
def test_free_text_and_valid_clocks_keep_working(when):
    from app.api.schemas.requests import RequestCreateIn
    from uuid import uuid4
    fields = dict(medication_name='[TEST] 시럽', medication_dose='2.5ml', medication_time=when)
    RequestCreateIn(client_request_id='[TEST] care', type='medication', body='[TEST] 약 부탁', child_id=uuid4(), **fields)
    assert check_decision('medication', 'received', care_view([], 'medication', fields),
                          SimpleNamespace(decision='confirm', version=1, pickup_guardian_id=None)) == 'assigned'


@pytest.mark.parametrize('value', ['−5ml', '약 -5ml', '-5ml씩'])
def test_negative_quantity_with_a_label_or_unicode_sign_is_rejected(value):
    """[TEST] 음수는 앞말·뒷말이 붙어도 보호자 입력과 교직원 확인 양쪽에서 막아요."""
    from app.core.medication_format import medication_problem
    assert medication_problem({'medication_dose': value})[0] == 'medication_dose'
    for schema, extra in [(MedicationIn, {}), (CareUpdateIn, {'version': 1})]:
        with pytest.raises(ValidationError):
            schema(**extra, medication_dose=value)


@pytest.mark.parametrize('value', ['2-3ml', '2 - 3ml', '시럽-5ml', '2.5ml', '약 5ml'])
def test_hyphenated_ranges_and_labels_are_not_negative_signs(value):
    """[TEST] 범위·이음표의 뜻은 추측하지 않고 기존 접수를 유지해요."""
    from app.core.medication_format import medication_problem
    assert medication_problem({'medication_dose': value}) is None
    MedicationIn(medication_dose=value)


def test_blank_dose_is_left_to_the_teacher():
    """[TEST] 바르는 약처럼 양이 없는 부탁은 담임이 보호자 글을 보고 확인해요."""
    fields = dict(medication_name='[TEST] 연고', medication_dose=None, medication_time='낮잠 전')
    assert check_decision('medication', 'received', care_view([], 'medication', fields),
                          SimpleNamespace(decision='confirm', version=1, pickup_guardian_id=None)) == 'assigned'


@pytest.mark.parametrize('value', ['−5ml', '약 -5ml', '-5ml씩'])
def test_negative_quantity_with_a_label_or_unicode_sign_is_rejected(value):
    """[TEST] 음수는 앞말·뒷말이 붙어도 보호자 입력과 교직원 확인 양쪽에서 막아요."""
    from app.core.medication_format import medication_problem
    assert medication_problem({'medication_dose': value})[0] == 'medication_dose'
    for schema, extra in [(MedicationIn, {}), (CareUpdateIn, {'version': 1})]:
        with pytest.raises(ValidationError):
            schema(**extra, medication_dose=value)


@pytest.mark.parametrize('value', ['2-3ml', '2 - 3ml', '시럽-5ml', '2.5ml', '약 5ml'])
def test_hyphenated_ranges_and_labels_are_not_negative_signs(value):
    """[TEST] 범위·이음표의 뜻은 추측하지 않고 기존 접수를 유지해요."""
    from app.core.medication_format import medication_problem
    assert medication_problem({'medication_dose': value}) is None
    MedicationIn(medication_dose=value)
