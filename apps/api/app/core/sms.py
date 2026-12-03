"""번호 확인·초대 문자의 공통 입구예요. 현재는 모의 발송만 지원해요."""

from app.core.config import settings
from app.core.signup import normalize_phone


def send(phone: str, text: str) -> None:
    normalize_phone(phone)
    if settings.sms_provider != "mock":
        raise ValueError("SMS_PROVIDER: mock만 지원해요.")
    # 모의 코드는 API 응답에만 담아요. 번호·문자·인증 코드를 로그에 남기지 않아요.
