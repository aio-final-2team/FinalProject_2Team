"""바깥 AI에 글을 보내는 한 입구예요.

부르는 쪽은 자리 이름과 지시문, 자료, 누구 일인지(About)만 넘겨요. 나머지는 여기서 빠짐없이 해요.
1. DB 연결을 쥔 채 부르면 막아요. AI를 기다리는 동안 다른 화면까지 멈추지 않게 해요.
2. 자료의 연락처와 다른 아이 이름을 가리고, 돌아온 답의 이름은 되돌려요.
3. 안 채운 칸이 있으면 보내지 않고, 표에 적은 모델·시간 제한·다시 부르기로 불러요(agents/llm.py).

실패하면 ModelError를 올려요. 규칙으로 대신할지 선생님께 넘길지는 부른 쪽이 정해요.
새 자리를 만들 때는 SITES에 한 줄 적고 ask("자리 이름", 지시문, 자료, about)로 불러 주세요.
사진과 소리는 글이 아니라서 여기로 오지 않아요(core/note_activities.py, photos/jev.py, consultations.transcribe).
"""

import base64
import json
import logging
import os
from dataclasses import dataclass

from agents.guardrails.child_names import NameModel
from agents.guardrails.sensitive import mask_nested
from agents.llm import TIMEOUT_SECONDS, OpenAIModel, model_name

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Site:
    role: str  # .env의 LLM_MODEL_* 이름
    card: str  # agents/situation.py의 CARDS나 NO_CARD에 적힌 이름
    timeout: float = TIMEOUT_SECONDS
    retry: bool = True  # 시간 초과·연결 오류 때 다시 부를지
    contacts: bool = True  # 자료 전체의 연락처를 가릴지. False면 원 안내문의 문의처는 두고, 나머지는 부르는 쪽이 가려요
    # 가린 말이 보통 낱말일 수도 있다는 설명(masked_names.md)을 붙일지. 글을 문장으로 옮기거나 누구 일인지 읽는 자리에만 붙여요.
    # 정해진 종류를 고르는 자리에 붙이면 AI가 종류 대신 글을 옮겨 적고 늦어졌어요. 새 자리에 켤 때는 먼저 재요
    masked_note: bool = False


SITES = {
    "분류": Site("SUPERVISOR", "classify"),
    "업무 고르기": Site("SUPERVISOR", "assignment"),
    "투약·귀가 읽기": Site("SUPERVISOR", "care_read", retry=False, masked_note=True),
    "상담 희망 시간": Site("SUPERVISOR", "consultation_time", timeout=8.0, retry=False),
    "자료 찾기": Site("GATHER", "answer", contacts=False),
    "답 쓰기": Site("DOCUMENT", "answer", contacts=False, masked_note=True),
    "답 검사": Site("CHECKER", "answer", contacts=False, masked_note=True),
    "권한 밖 안내 쓰기": Site("SUPERVISOR", "out_of_scope", retry=False),
    "권한 밖 안내 검사": Site("CHECKER", "out_of_scope", retry=False),
    "알림장 자료 찾기": Site("GATHER", "note"),
    "알림장 쓰기": Site("DOCUMENT", "note", masked_note=True),
    "알림장 검사": Site("CHECKER", "note", masked_note=True),
    "준비물 쓰기": Site("DOCUMENT", "supplies_text"),
    "보호자 준비물 찾기": Site("DOCUMENT", "supplies_text", timeout=20.0, retry=False),
    "상담 요약": Site("DOCUMENT", "consultation"),
    "상담 변화 찾기": Site("DOCUMENT", "consult_changes", timeout=45.0, retry=False),
    "말투 기억": Site("MEMORY", "tone_memory"),
    "보호자 기억": Site("MEMORY", "memory"),
    "기억 안전 확인": Site("MEMORY", "memory"),
    "돌봄 메모 분류": Site("MEMORY", "memory", retry=False),
    "거절 규칙": Site("MEMORY", "memory"),
    "챙길 것 고르기": Site("GATHER", "care_notes"),
    "놓친 얘기": Site("DOCUMENT", "missed_summary", retry=False),
    "품질 채점": Site("QUALITY", "answer_score", retry=False),
    "오늘 마무리": Site("SUPERVISOR", "day_close"),
    "품목 잇기": Site("CHECKER", "menu_allergy", timeout=12.0),
    "음식 이름 읽기": Site("CHECKER", "menu_allergy", timeout=30.0),
    "음식 추천": Site("CHECKER", "menu_allergy", timeout=12.0),
    "원 자료 옮기기": Site("DOCUMENT", "menu_book", timeout=45.0),
    "자료 맞춰 보기": Site("DOCUMENT", "doc_compare", timeout=45.0),
    "안내문 대상 제안": Site("DOCUMENT", "audience_proposal", contacts=False),
    "묻고 전하기 계획": Site("SUPERVISOR", "parent_ask", timeout=8.0, retry=False),
}


@dataclass(frozen=True)
class About:
    """누구 일인지예요. names는 가릴 다른 아이 이름, protected는 그대로 둘 이 아이와 반 이름이에요."""

    names: tuple = ()
    protected: tuple = ()
    family: tuple = ()  # 검증된 형제 이름도 가리되 관계를 자리표로 전해요

    def __post_init__(self):
        # 반 이름이 다른 아이 이름과 같으면 가리는 쪽을 따라요.
        names = tuple(self.names)
        object.__setattr__(self, "names", names)
        object.__setattr__(self, "protected", tuple(name for name in self.protected if name and name not in names))


NO_PERSON = About()  # 보호자나 아이 글을 보내지 않는 자리
MASKED = About()  # 이름을 ○○으로 먼저 가린 글만 보내는 자리. 답에 이름이 필요 없어 되돌리지 않아요


class Door:
    """한 자리에서만 쓰는 모델이에요. 그래프에는 이 모델을 넘겨요. 처음 부를 때 바깥 모델을 만들어요."""

    def __init__(self, site, about=None, *, model=None, retry=None):
        """model은 시험에서 바꿔 끼울 때, retry는 같은 자리를 다른 길에서 다르게 다시 부를 때만 넘겨요."""
        self.site, self.spec, self.about, self.model = site, SITES[site], about, model
        self.retry = self.spec.retry if retry is None else retry
        self.role, self.name = self.spec.role, model_name(self.spec.role)

    def scoped(self, about):
        """같은 자리를 다른 아이 일로 불러요."""
        return Door(self.site, about, model=self._outside(), retry=self.retry)

    def _outside(self):
        if self.model is None:
            options = {} if self.spec.timeout == TIMEOUT_SECONDS else {"timeout": self.spec.timeout}
            self.model = OpenAIModel(self.role, **options, **({} if self.retry else {"retry_delays": ()}))
        return self.model

    def json(self, system, user, *, images=(), image_detail=None):
        if self.about is None:
            raise ValueError(f"{self.site}: 누구 일인지(About) 정하지 않고 AI를 불렀어요")
        _without_connection(self.site)
        if '"day_lines"' in user:
            data = json.loads(user, object_hook=lambda row: {
                "원 일정과 식단" if key == "day_lines" else key: value for key, value in row.items()})
            user = json.dumps(data, ensure_ascii=False)
        if self.spec.contacts:
            data = json.loads(user)
            if (masked := mask_nested(data)) != data:
                user = json.dumps(masked, ensure_ascii=False)
        outside = self._outside()
        return NameModel(_Images(outside, images, image_detail) if images else outside, self.about.names,
                         protected=self.about.protected, family=self.about.family, note=self.spec.masked_note).json(system, user)


class _Images:
    def __init__(self, model, images, detail=None):
        self.model, self.images = model, images
        self.detail = detail

    def json(self, system, user):
        content = [{"type": "text", "text": user}] + [{"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"),
            **({"detail": self.detail} if self.detail is not None else {})}} for image in self.images]
        return self.model.json(system, content)


def ask(site, system, data, about, *, model=None, images=(), image_detail=None):
    return Door(site, about, model=model).json(system, json.dumps(data, ensure_ascii=False), images=images,
                                           **({"image_detail": image_detail} if image_detail is not None else {}))


def _without_connection(site):
    try:
        from app.core.db import holding
    except ImportError:  # API 꾸러미가 없는 평가 도구
        return
    if not holding():
        return
    if os.getenv("APP_ENV", "").lower() not in ("production", "prod"):
        raise RuntimeError(f"{site}: DB 연결을 쥔 채 AI를 불렀어요. 트랜잭션 밖에서 불러 주세요")
    log.warning("ai_call_holding_connection site=%s", site)
