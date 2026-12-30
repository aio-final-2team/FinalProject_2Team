"""[TEST] 수치·시계 형식만 검사하고 식후 같은 때와 빈 칸은 막지 않아요."""
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from app.api.schemas.requests import MedicationIn, CareUpdateIn
from app.core.care import care_view, check_decision
from app.core.errors import ApiError


@pytest.mark.parametrize('fields', [{'medication_dose': '-5ml'}, {'medication_dose': '0ml'},
                                   {'medication_time': '99:88'}, {'medication_time': '25시99분'}])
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


def test_blank_dose_is_left_to_the_teacher():
    """[TEST] 바르는 약처럼 양이 없는 부탁은 담임이 보호자 글을 보고 확인해요."""
    fields = dict(medication_name='[TEST] 연고', medication_dose=None, medication_time='낮잠 전')
    assert check_decision('medication', 'received', care_view([], 'medication', fields),
                          SimpleNamespace(decision='confirm', version=1, pickup_guardian_id=None)) == 'assigned'
