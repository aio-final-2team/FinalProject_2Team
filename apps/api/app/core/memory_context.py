"""A의 모델 입력만 줄여요. 저장 원문·legacy 입력·근거 문자 위치는 보존해요."""

from functools import wraps

from app.core.constants import MEMORY_DIALOGUE_MAX_CHARS


def dialogue_window(body):
    start = max(0, len(body) - MEMORY_DIALOGUE_MAX_CHARS)
    return start, body[start:]


def bounded_classifier(classifier):
    """A 분류의 모델 입력을 자르고, 원문 좌표와 전체 대화의 안전 검사를 유지해요."""
    @wraps(classifier)
    def classify(kind, body, model):
        from app.modules.requests.supervisor import Dialogue, parent_spans, safe_body, validate_proposal

        start, _ = dialogue_window(body)
        if not start:
            return classifier(kind, body, model)
        proposal = {}

        class ObservedModel:
            def json(self, system, user):
                nonlocal proposal
                proposal = model.json(system, user)
                return proposal

        # 먼저 전체를 가려야 경계에서 잘린 전화·메일의 일부도 모델로 나가지 않아요.
        view = Dialogue([{"body": safe_body(body)[start:]}], reread=getattr(body, "reread", False))
        view.latest_start, view.answered, view.unread = (max(0, getattr(body, key, 0) - start) for key in ("latest_start", "answered", "unread"))
        view.settled = max(0, getattr(body, "settled", 0) - start)
        view.parent_spans = [(max(0, a - start), b - start) for a, b in parent_spans(body) if b > start]
        whole, pieces = classifier(kind, view, ObservedModel() if model else None)
        # 정규화된 대역 값을 AI 제안으로 오해하지 않게 원래 제안으로 전체를 검증해요.
        fields = validate_proposal(kind, body, proposal)
        fields["intent"] = whole["intent"]
        fields.pop("child_info", None)  # 항목까지 보고 정한 값을 따른다
        fields.update({k: whole[k] for k in ("child_info", "one_question") if k in whole})
        if whole["urgency"] == "urgent":
            fields["urgency"] = "urgent"
        whole.clear()  # 긴급으로 바뀌면 판단 필요일 때만 쓰던 사유도 지워요.
        whole.update(fields)  # 기본 단일 항목도 같은 객체를 참조해요.
        for _, _, part in pieces:
            if whole.get("risk_level") == "uncertain" and not part["out_of_scope_kind"]:
                part["risk_level"] = "uncertain"
        return whole, [(job, (a + start, b + start), fields) for job, (a, b), fields in pieces]

    return classify
