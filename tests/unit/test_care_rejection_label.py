"""[TEST] 보호자가 취소한 일과 투약하지 않은 일을 구별해요."""
from app.api.labels import parent_label, staff_label


def test_medication_not_given_is_not_a_rejection_or_parent_cancellation():
    for label in (parent_label, staff_label):
        assert label('rejected', 'medication', None) == '투약하지 않음'
        assert label('rejected', 'medication', None, cancelled_by_parent=True) == '취소함'
