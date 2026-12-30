"""[TEST] 입력칸과 확인 카드의 같은 '보내기'를 각 범위에서 찾는다(#937)."""


def send_button(confirmation):
    """'보내기 전에 확인' 카드 locator만 받아 입력칸 단추와 섞이지 않게 한다."""
    return confirmation.get_by_role("button", name="보내기", exact=True)


def chat_send(page):
    return page.locator(".dock form").get_by_role("button", name="보내기", exact=True)
