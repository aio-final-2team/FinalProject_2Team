"""환경 설정. 값은 .env.example의 이름을 그대로 읽는다(API 설계 문서 8장)."""

import os
import re
from math import isfinite
from dataclasses import dataclass, field
from datetime import date, time

from agents.tracing_privacy import protect_tracing
from app.core.startup_errors import StartupConfigurationError

_MOCK_JWT_SECRET = "local-dev-only-change-me-32-bytes-min"
_EXAMPLE_JWT_SECRET = "replace-with-a-local-random-value"


@dataclass(frozen=True)
class Settings:
    jwt_secret: str
    jwt_access_ttl_hours: int
    cors_origins: tuple[str, ...]
    jwt_refresh_ttl_days: int = 30
    holidays: tuple[date, ...] = ()
    mock_stream_delay_ms: int = 300
    work_hours: tuple[time, time] = (time(9), time(18))
    immediate_risk_categories: tuple[str, ...] = ("child_safety",)
    media_dir: str = "var/media"
    data_backend: str = "mock"
    video_provider: str = "mock"
    jitsi_url: str = "https://meet.jit.si"
    jitsi_app_id: str = ""
    jitsi_app_secret: str = field(default="", repr=False)
    consultation_analyzer: str = "stub"
    daily_note_writer: str = "app.modules.daily_notes.stub_writer:write"
    daily_note_writer_timeout: float = 300.0
    request_agent: str = "app.modules.requests.agent_stub:run_request"
    run_in: str = "api"
    celery_broker_url: str = "redis://redis:6379/0"
    qa_tools: bool = False
    optional_features: bool = True
    qa_password: str = field(default="", repr=False)
    sms_provider: str = "mock"
    business_verifier: str = "mock"
    nts_api_key: str = field(default="", repr=False)
    kakao_provider: str = "mock"
    kakao_rest_api_key: str = field(default="", repr=False)
    kakao_client_secret: str = field(default="", repr=False)
    kakao_redirect_uris: tuple[str, ...] = ()
    agent_design: str = "legacy"
    log_detail: str = "basic"
    ai_run_retention_days: int = 30
    access_log_retention_days: int = 730
    # DB 모드는 시작할 때 field_crypto.keyring으로 키를 검사해요.
    pii_keys: str = field(default="", repr=False)
    pii_active_key: str = ""
    pii_index_key: str = field(default="", repr=False)


def _positive_days(value):
    days = int(value)
    if days <= 0:
        raise ValueError("0보다 큰 정수 필요")
    return days


def _setting_value(name, convert, default, error_message):
    try:
        return convert(os.getenv(name, default))
    except (ValueError, OverflowError):
        # 문구는 호출부의 고정 리터럴만 받는다.
        raise StartupConfigurationError(error_message) from None


def load_settings() -> Settings:
    log_detail = os.getenv("LOG_DETAIL", Settings.log_detail)
    if log_detail not in ("basic", "debug"):
        raise StartupConfigurationError("LOG_DETAIL: basic 또는 debug 필요")
    protect_tracing()
    agent_design = os.getenv("AGENT_DESIGN", "legacy")
    if agent_design not in ("a", "legacy"):
        raise StartupConfigurationError("AGENT_DESIGN: a 또는 legacy 필요")
    optional_features = os.getenv("OPTIONAL_FEATURES", "true")
    if optional_features not in ("true", "false"):
        raise StartupConfigurationError("OPTIONAL_FEATURES: true 또는 false 필요")
    sms_provider = os.getenv("SMS_PROVIDER", "mock")
    business_verifier = os.getenv("BUSINESS_VERIFIER", "mock")
    kakao_provider = os.getenv("KAKAO_PROVIDER", "mock")
    if sms_provider != "mock":
        raise StartupConfigurationError("SMS_PROVIDER: mock만 지원해요.")
    # mock 문자는 인증번호를 응답(dev_code)으로 돌려줘서, 열린 주소에선 남의 번호로도 가입돼요.
    # 배포 모드에선 막고, 가상 데이터만 쓰는 팀 서버만 ALLOW_MOCK_SMS=true로 허용해요(compose.server.yaml).
    if (os.getenv("APP_ENV", "development").lower() in ("production", "prod") and sms_provider == "mock"
            and os.getenv("ALLOW_MOCK_SMS", "") not in ("true", "1")):
        raise StartupConfigurationError("SMS_PROVIDER: 배포 모드에서 mock 문자는 쓸 수 없어요. 가상 데이터 서버만 ALLOW_MOCK_SMS=true로 허용해요.")
    if business_verifier not in ("mock", "nts"):
        raise StartupConfigurationError("BUSINESS_VERIFIER: mock 또는 nts 필요")
    if kakao_provider not in ("mock", "kakao"):
        raise StartupConfigurationError("KAKAO_PROVIDER: mock 또는 kakao 필요")
    nts_api_key = os.getenv("NTS_API_KEY", "")
    kakao_rest_api_key = os.getenv("KAKAO_REST_API_KEY", "")
    if business_verifier == "nts" and not nts_api_key:
        raise StartupConfigurationError("NTS_API_KEY: 국세청 확인에 쓸 키가 필요해요.")
    if kakao_provider == "kakao" and not kakao_rest_api_key:
        raise StartupConfigurationError("KAKAO_REST_API_KEY: 카카오 로그인에 쓸 키가 필요해요.")
    backend = os.getenv("DATA_BACKEND", "mock")
    if backend not in ("mock", "db"):
        raise StartupConfigurationError("DATA_BACKEND: mock 또는 db 필요")
    video_provider = os.getenv("VIDEO_PROVIDER", "mock")
    if video_provider not in ("mock", "jitsi"):
        raise StartupConfigurationError("VIDEO_PROVIDER: mock 또는 jitsi 필요")
    jitsi_url = os.getenv("JITSI_URL", "https://meet.jit.si").rstrip("/")
    jitsi_app_id, jitsi_app_secret = os.getenv("JITSI_APP_ID", ""), os.getenv("JITSI_APP_SECRET", "")
    if not jitsi_url.startswith("https://"):
        raise StartupConfigurationError("JITSI_URL: https 주소 필요")
    if bool(jitsi_app_id) != bool(jitsi_app_secret) or (jitsi_app_secret and len(jitsi_app_secret.encode("utf-8")) < 32):
        raise StartupConfigurationError("JITSI_APP_ID·JITSI_APP_SECRET: 둘 다 비우거나, 둘 다 넣고 비밀값은 32바이트 이상")
    consultation_analyzer = os.getenv("CONSULTATION_ANALYZER", "stub")
    if consultation_analyzer not in ("stub", "openai"):
        raise StartupConfigurationError("CONSULTATION_ANALYZER: stub 또는 openai 필요")
    run_in = os.getenv("RUN_IN", "api")
    if run_in not in ("api", "worker"):
        raise StartupConfigurationError("RUN_IN: api 또는 worker 필요")
    jwt_secret = os.getenv("JWT_SECRET", _MOCK_JWT_SECRET)
    if (backend == "db" or os.getenv("APP_ENV", "development").lower() in ("production", "prod")) and (
            jwt_secret in (_MOCK_JWT_SECRET, _EXAMPLE_JWT_SECRET)
                            or len(jwt_secret.encode("utf-8")) < 32):
        raise StartupConfigurationError("JWT_SECRET: DB·배포 모드에서는 예시·기본값이 아닌 32바이트 이상 키 필요")
    if backend == "db":
        from app.core.field_crypto import keyring
        try:
            keyring()
        except RuntimeError:
            raise StartupConfigurationError("PII_KEYS·PII_ACTIVE_KEY·PII_INDEX_KEY: 키 설정을 확인해 주세요.") from None
        from app.core.sensitive_temp import directory
        directory()
    origins = os.getenv("CORS_ORIGINS", "http://localhost:5173")
    hours = os.getenv("WORK_HOURS", "09:00-18:00").strip()
    if not re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", hours):
        raise StartupConfigurationError("WORK_HOURS: HH:MM-HH:MM 필요")
    work_hours = _setting_value("WORK_HOURS", lambda value: tuple(time.fromisoformat(t) for t in value.strip().split("-")), "09:00-18:00", 'WORK_HOURS: 설정 형식이 달라요.')
    if work_hours[0] >= work_hours[1]:
        raise StartupConfigurationError("WORK_HOURS: 시작 < 끝 필요")
    categories = tuple(c.strip() for c in os.getenv("IMMEDIATE_RISK_CATEGORIES", "child_safety").split(","))
    if any(c not in ("child_safety", "staff_attack", "legal_external", "privacy_leak") for c in categories):
        raise StartupConfigurationError("IMMEDIATE_RISK_CATEGORIES: 긴급 위험 종류 필요")
    writer_timeout = _setting_value("DAILY_NOTE_WRITER_TIMEOUT", float, "300", 'DAILY_NOTE_WRITER_TIMEOUT: 설정 형식이 달라요.')
    if not isfinite(writer_timeout) or writer_timeout <= 0:
        raise StartupConfigurationError("DAILY_NOTE_WRITER_TIMEOUT: 0보다 큰 초 필요")
    refresh_days = _setting_value("JWT_REFRESH_TTL_DAYS", int, "30", 'JWT_REFRESH_TTL_DAYS: 설정 형식이 달라요.')
    if refresh_days <= 0:
        raise StartupConfigurationError("JWT_REFRESH_TTL_DAYS: 0보다 큰 정수 필요")
    return Settings(
        jwt_secret=jwt_secret,
        jwt_access_ttl_hours=_setting_value("JWT_ACCESS_TTL_HOURS", int, "12", 'JWT_ACCESS_TTL_HOURS: 설정 형식이 달라요.'),
        jwt_refresh_ttl_days=refresh_days,
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        holidays=_setting_value("HOLIDAYS", lambda value: tuple(date.fromisoformat(d.strip()) for d in value.split(",") if d.strip()), "", 'HOLIDAYS: 설정 형식이 달라요.'),
        mock_stream_delay_ms=max(0, _setting_value("MOCK_STREAM_DELAY_MS", int, "300", 'MOCK_STREAM_DELAY_MS: 설정 형식이 달라요.')),
        work_hours=work_hours, immediate_risk_categories=categories,
        media_dir=os.getenv("MEDIA_DIR", "var/media"),
        data_backend=backend,
        agent_design=agent_design,
        log_detail=log_detail,
        ai_run_retention_days=_setting_value("AI_RUN_RETENTION_DAYS", _positive_days, Settings.ai_run_retention_days, "AI_RUN_RETENTION_DAYS: 0보다 큰 정수 필요"),
        access_log_retention_days=_setting_value("ACCESS_LOG_RETENTION_DAYS", _positive_days, Settings.access_log_retention_days, "ACCESS_LOG_RETENTION_DAYS: 0보다 큰 정수 필요"),
        pii_keys=os.getenv("PII_KEYS", ""),
        pii_active_key=os.getenv("PII_ACTIVE_KEY", ""),
        pii_index_key=os.getenv("PII_INDEX_KEY", ""),
        video_provider=video_provider,
        jitsi_url=jitsi_url, jitsi_app_id=jitsi_app_id, jitsi_app_secret=jitsi_app_secret,
        consultation_analyzer=consultation_analyzer,
        daily_note_writer=os.getenv("DAILY_NOTE_WRITER", "app.modules.daily_notes.stub_writer:write"),
        daily_note_writer_timeout=writer_timeout,
        request_agent=os.getenv("REQUEST_AGENT", "app.modules.requests.agent_stub:run_request"),
        run_in=run_in,
        celery_broker_url=os.getenv("CELERY_BROKER_URL", "redis://redis:6379/0"),
        qa_tools=os.getenv("QA_TOOLS", "") in ("true", "1"),
        optional_features=optional_features == "true",
        qa_password=os.getenv("QA_PASSWORD", ""),
        sms_provider=sms_provider, business_verifier=business_verifier, nts_api_key=nts_api_key,
        kakao_provider=kakao_provider, kakao_rest_api_key=kakao_rest_api_key,
        kakao_client_secret=os.getenv("KAKAO_CLIENT_SECRET", ""),
        kakao_redirect_uris=tuple(uri.strip() for uri in os.getenv("KAKAO_REDIRECT_URIS", "").split(",")
                                  if uri.strip()),
    )


settings = load_settings()
