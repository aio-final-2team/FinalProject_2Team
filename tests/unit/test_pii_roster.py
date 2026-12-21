"""[TEST] 기존 튜플 조회에서 이름을 복원하고 동명이인 가림 규칙을 유지해요."""

from unittest.mock import Mock

import pytest

from app.core.field_crypto import encrypt
from app.modules.documents.answer import other_child_names


def test_tuple_roster_decrypts_before_excluding_own_names():
    conn = Mock()
    # 같은 이름도 저장할 때마다 다른 암호문이므로 복원한 값끼리 대조해야 해요.
    conn.execute.return_value.all.return_value = [
        (encrypt(name, field="children.display_name"), own)
        for name, own in [("하늘", True), ("하늘", False), ("바다", False)]
    ]
    assert other_child_names(conn, {"org_id": "org", "child_id": "child"}) == ["바다"]
    conn.execute.return_value.all.assert_called_once_with()
    conn.execute.return_value.mappings.assert_not_called()
    assert conn.execute.call_args.args[1] == {"org": "org", "child": "child"}


def test_tuple_roster_still_rejects_plaintext():
    conn = Mock()
    conn.execute.return_value.all.return_value = [("평문 이름", False)]
    with pytest.raises(ValueError, match="암호화되지"):
        other_child_names(conn, {"org_id": "org", "child_id": "child"})
