"""전화·카카오 검색값과 저장 행 도우미의 입력 경계를 검사해요."""

import pytest

from app.core.field_crypto import decrypt
from app.core.pii_fields import index_value, read_row, write_row


def test_contact_row_is_encrypted_with_separate_field_indices():
    original = {"phone": "01012345678", "kakao_id": "CaseSensitive", "display_name": "[가상] 보호자"}
    stored = write_row(original, "accounts")
    assert original == read_row({key: stored[key] for key in original}, "accounts")
    assert all(stored[key].startswith("enc:v1:") for key in original)
    assert stored["phone_index"] == index_value("010-1234-5678", "accounts.phone")
    assert stored["phone_index"] != index_value(original["phone"], "invites.phone")
    assert stored["kakao_id_index"] != index_value("casesensitive", "accounts.kakao_id")
    assert stored["kakao_id_index"] != index_value(" CaseSensitive", "accounts.kakao_id")
    with pytest.raises(Exception):
        decrypt(stored["phone"], field="invites.phone")


def test_partial_and_null_contact_updates_keep_indices_together():
    assert write_row({"phone": None, "kakao_id": None}, "accounts") == {
        "phone": None, "phone_index": None, "kakao_id": None, "kakao_id_index": None}
    values = write_row({"phone": "01012345678", "display_name": "[가상] 원문"}, "accounts", "phone")
    assert set(values) == {"phone", "phone_index", "display_name"}
    assert values["display_name"] == "[가상] 원문"
    assert decrypt(values["phone"], field="accounts.phone") == "01012345678"
    with pytest.raises(ValueError):
        read_row({"phone": "01012345678"}, "accounts")
