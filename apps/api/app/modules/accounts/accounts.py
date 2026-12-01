"""계정 행을 읽어요. 가입·소속 변경도 이 저장소에 모아요."""

from sqlalchemy import text

from app.core.db import transaction
from app.core.signup import Account


def get_account(account_id):
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM accounts WHERE id=:id"),
                                 {"id": account_id}).mappings().one_or_none()
        return Account(**row) if row else None
