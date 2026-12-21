"""FastAPI application package."""

from pathlib import Path
import sys

# apps/api만 PYTHONPATH에 둔 관리 CLI도 저장소 공용 agents 패키지를 찾게 해요.
_source_root = Path(__file__).resolve().parents[3]
if (_source_root / "agents").is_dir() and str(_source_root) not in sys.path:
    sys.path.append(str(_source_root))

from app.core.log_redact import install_process_privacy  # noqa: E402

install_process_privacy()

from agents.tracing_privacy import protect_tracing  # noqa: E402

protect_tracing()
