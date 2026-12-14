"""레포 루트 실행과 컨테이너의 app 패키지 경로를 함께 지원해요."""

import sys
from pathlib import Path

api = Path(__file__).resolve().parents[2] / "apps" / "api"
if api.is_dir() and str(api) not in sys.path:
    sys.path.insert(0, str(api))
