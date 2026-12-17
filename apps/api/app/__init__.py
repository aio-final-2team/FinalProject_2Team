"""FastAPI application package."""

from app.core.log_redact import install_process_privacy

install_process_privacy()

from agents.tracing_privacy import protect_tracing  # noqa: E402

protect_tracing()
