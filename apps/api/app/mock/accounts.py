"""계정의 메모리 저장소예요. 초기화할 때 함께 비워요."""

from app.mock import store


def get_account(account_id):
    return store.state().accounts.get(account_id)
