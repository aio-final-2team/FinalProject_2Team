"""원본 필드 AAD·SQL 별칭·날짜 타입을 같은 경계에서 검사해요."""

from datetime import date

import pytest
from cryptography.exceptions import InvalidTag

from app.core.field_crypto import encrypt
from app.core.pii_fields import read_row, read_rows, write_row


def test_child_row_round_trip_restores_date_and_preserves_other_columns():
    original = {"id": "same-id", "display_name": "한 이름", "birth_date": date(2022, 3, 4), "classroom_id": "room"}
    stored = write_row(original, "children")
    assert original["display_name"] == "한 이름"
    assert stored["display_name"].startswith("enc:v1:") and stored["birth_date"].startswith("enc:v1:")
    assert read_row(stored, "children") == original
    assert read_rows([stored], "children") == [original]
    assert read_row(None, "children") is None
    assert read_row(write_row({"birth_date": None}, "children"), "children") == {"birth_date": None}


def test_join_aliases_keep_original_aad_and_nullable_left_join():
    row = {"child_name": encrypt("아이", field="children.display_name"),
           "requester_name": encrypt("보호자", field="users.display_name"), "body": "그대로"}
    aliases = {"child_name": "children.display_name", "requester_name": "users.display_name"}
    assert read_row(row, **aliases) == {"child_name": "아이", "requester_name": "보호자", "body": "그대로"}
    assert read_row({**row, "child_name": None}, **aliases)["child_name"] is None
    with pytest.raises(InvalidTag):
        read_row(row, child_name="users.display_name")
    with pytest.raises(ValueError, match="암호화되지"):
        read_row({"child_name": "원문"}, **aliases)


def test_date_strings_and_explicit_write_columns():
    stored = write_row({"birth_date": "2022-03-04"}, "children")
    assert read_row(stored, "children") == {"birth_date": date(2022, 3, 4)}
    with pytest.raises(ValueError):
        write_row({"birth_date": "wrong date"}, "children")
    stored = write_row({"display_name": "계정", "phone": "01012345678"}, "accounts", "display_name")
    assert stored["phone"] == "01012345678"
    assert read_row(stored, display_name="accounts.display_name")["display_name"] == "계정"
