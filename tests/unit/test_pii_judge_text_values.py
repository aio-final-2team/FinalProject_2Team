"""[TEST] 채점 입력은 각 원본 칸으로 복원하고 NULL·JSON 내용은 유지해요."""
import pytest

from app.core import online_judge as judge
from app.core.pii_fields import encode_value


def test_daily_note_text_inputs_are_restored_without_changing_json():
    care = dict(type="pickup", body=encode_value("[TEST] 귀가 요청", "requests.body"),
                detail={"pickup_name": "[TEST] 보호자"}, status="received")
    raw = dict(activities=encode_value("[TEST] 블록 놀이", "daily_note_inputs.activities"),
               supplies=encode_value("", "daily_note_inputs.supplies"),
               records=[encode_value("[TEST] 관찰", "daily_records.body"), None], care=[care])
    restored = judge._read_inputs("daily_note", raw)
    assert restored == dict(activities="[TEST] 블록 놀이", supplies="", records=["[TEST] 관찰", None],
                            care=[dict(care, body="[TEST] 귀가 요청")])
    assert raw["care"][0]["body"].startswith("enc:v1:")
    assert judge._read_inputs("daily_note", dict(activities=None, supplies=None, records=None, care=None)) == dict(
        activities=None, supplies=None, records=None, care=None)


def test_reply_text_inputs_are_restored_and_missing_evidence_is_preserved():
    raw = dict(request=encode_value("[TEST] 문의", "requests.body"), evidence=[dict(
        quote=encode_value("[TEST] 인용", "card_evidence.quote"), content="[TEST] 문단")])
    assert judge._read_inputs("reply", raw) == dict(request="[TEST] 문의", evidence=[dict(
        quote="[TEST] 인용", content="[TEST] 문단")])
    assert judge._read_inputs("reply", dict(request=None, evidence=None)) == dict(request=None, evidence=None)
    with pytest.raises(ValueError):
        judge._read_inputs("reply", dict(request="[TEST] 평문", evidence=None))
    original = {"summary": "[TEST] 상담"}
    assert judge._read_inputs("consultation_note", original) is original
