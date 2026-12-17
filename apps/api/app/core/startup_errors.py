"""값을 포함하지 않는 시작 전 설정 진단만 로그에 남긴다."""


class StartupConfigurationError(ValueError):
    """설정 이름·고정 안내문만 전달한다. 환경 값이나 외부 오류를 넣지 않는다."""
