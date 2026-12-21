"""값을 포함하지 않는 시작 전 설정 진단만 로그에 남긴다."""


class StartupConfigurationError(ValueError):
    """설정 이름·고정 안내문만 전달한다. 환경 값이나 외부 오류를 넣지 않는다."""


def uuid_argument(value):
    """argparse의 기본 UUID 변환 오류는 입력 원문을 반향하므로 고정 진단을 쓴다."""
    import argparse
    from uuid import UUID

    try:
        return UUID(value)
    except ValueError:
        raise argparse.ArgumentTypeError("UUID 형식이 필요해요.") from None
