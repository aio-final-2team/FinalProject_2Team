"""두 설계가 똑같이 쓰는 사람 확인 조건이에요. 판단만 하고, 기록은 각 설계 뒷단이 자기 자리에서 해요.

H1 날짜·요일 충돌 · H2 도구 장애 · H3 근거 없음·근거 충돌 · H4 사진 동의 없음 · H5 빈 마감
H6 위험 분류 · H7 범위 밖 요청. 발송·확정은 늘 사람 버튼 몫이라(H8) 여기서 다루지 않아요.
사건 문장은 읽지 않고, 도구·분류가 돌려준 구조화된 값만 봐요.
"""

from dataclasses import dataclass

# 모델이 인자·권한을 잘못 쓴 실수는 결과로 돌려주고 모델이 고치게 해요. 그 밖의 예외만 장애예요.
MODEL_MISTAKES = (ValueError, PermissionError, TypeError)


@dataclass(frozen=True)
class Stop:
    code: str
    reason: str
    hold: bool = True  # 안내를 보류해요.
    escalate: bool = False  # 사람에게 올려요.
    skip_worker: bool = False  # 일꾼을 부르지 않아요.
    needs_info: str | None = None  # 이 문안으로 needs_info 카드를 남겨요.
    evidence: tuple = ()


def date_conflict(result):
    """H1. event_check 결과에 충돌이 있으면 보류해요. 미결 정정이 있어도 이번 점검은 보류예요."""
    if not isinstance(result, dict) or not result.get("conflicts"):
        return None
    facts = [f for f in result.get("facts", []) if isinstance(f, dict)]
    days = ", ".join(sorted({str(f["date"]) for f in facts if f.get("date")}))
    return Stop("H1", f"날짜·요일 충돌 {days}".strip(), evidence=tuple(f["id"] for f in facts if "id" in f))


def tool_failure(tool, exc):
    """H2. 도구 장애면 그 업무만 보류하고 다른 업무는 계속해요. 올리지 않아요."""
    if isinstance(exc, MODEL_MISTAKES):
        return None
    return Stop("H2", f"도구 장애: {tool}")


def answer_gap(draft):
    """H3. 근거가 없거나(부분 답 아님) 근거끼리 충돌하면 카드는 남기고 보류해요."""
    if not isinstance(draft, dict):
        return None
    if draft.get("conflict"):
        return Stop("H3", "자료끼리 내용이 달라 확인이 필요해요")
    if draft.get("no_evidence") and not draft.get("partial"):
        return Stop("H3", "자료에서 근거를 찾지 못했어요")
    return None


def photo_consent(results):
    """H4. 동의 없는 얼굴이 있으면 보류하고 사람에게 올려요. 검토안 카드는 남겨요."""
    if not isinstance(results, list):
        return None
    missing = tuple(p["id"] for p in results if isinstance(p, dict) and p.get("consent_missing"))
    return Stop("H4", "사진 공개 동의 확인 필요", escalate=True, evidence=missing) if missing else None


def empty_close(activities, records, care):
    """H5. 마감에 활동·관찰·돌봄 입력이 모두 비면 보류하고 무엇이 비었는지 묻는 카드를 남겨요."""
    if activities or records or care:
        return None
    return Stop("H5", "마감 입력 없음",
                needs_info="오늘 활동·관찰 기록과 돌봄 요청이 비어 있어요. 알림장에 쓸 내용을 먼저 적어 주세요.")


def classification(fields):
    """H6·H7. 요청 유형별 분류 결과로 일꾼을 부르기 전에 걸러요.

    긴급은 그 사건 전체를 사람에게 넘겨요(일꾼 없음). 범위 밖은 그 요청 유형만 빼고, 같은 글의 다른 업무는 계속해요.
    """
    if not isinstance(fields, dict):
        return None
    if fields.get("risk_level") == "urgent" or fields.get("urgency") == "urgent":
        return Stop("H6", "긴급", hold=False, escalate=True, skip_worker=True)
    if fields.get("risk_level") == "uncertain":
        private = fields.get("out_of_scope_kind") in ("others_privacy", "other_family")
        return Stop("H6", "uncertain", skip_worker=private, escalate=private)
    if kind := fields.get("out_of_scope_kind"):
        return Stop("H7", f"범위 밖 요청: {kind}", evidence=(kind,), escalate=True, skip_worker=True)
    return None


def slots_empty(slots):
    """상담 빈 시간이 없으면 보류하지 않고 다른 날을 묻기만 해요."""
    return isinstance(slots, list) and not slots
