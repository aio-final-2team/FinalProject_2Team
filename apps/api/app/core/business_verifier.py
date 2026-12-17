"""가상 사업자 표 또는 국세청으로 원장의 사업자 정보를 확인해요."""

from datetime import date
import json
from pathlib import Path
import re

import httpx

from app.core.config import settings
from app.core.errors import ApiError
from app.core.request_id import log_failure

NTS_URL = "https://api.odcloud.kr/api/nts-businessman/v1/validate"


def directory_path() -> Path:
    # 저장소(apps/api/app)와 컨테이너(/app/app)에서 같은 자료를 찾아요.
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "data/fixtures/org_directory/virtual.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("data/fixtures/org_directory/virtual.json")


def verify(*, name: str, business_no: str, opened_on: date, representative_name: str, http=None) -> bool:
    number = business_no.replace("-", "")
    if not re.fullmatch(r"[0-9]{10}", number) or not representative_name.strip():
        raise ApiError(422, "BUSINESS_NOT_VERIFIED", "사업자 정보가 맞는지 확인해 주세요.")
    if settings.business_verifier == "mock":
        rows = json.loads(directory_path().read_text(encoding="utf-8"))
        return any(row["source"] == "virtual" and row["name"] == name
                   and row["business_no"] == number and row["opened_on"] == opened_on.isoformat()
                   and row["representative_name"] == representative_name for row in rows)
    try:
        response = (http or httpx).post(NTS_URL, params={"serviceKey": settings.nts_api_key}, timeout=10,
            json={"businesses": [{"b_no": number, "start_dt": opened_on.strftime("%Y%m%d"),
                                  "p_nm": representative_name, "b_nm": name}]})
        response.raise_for_status()
        data = response.json()["data"][0]
        return data["valid"] == "01" and data["status"]["b_stt_cd"] == "01"
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        log_failure(exc, "business_verifier")
        raise ApiError(503, "VERIFIER_UNAVAILABLE", "사업자 확인이 잠시 어려워요. 잠시 뒤 다시 시도해 주세요.") from None
