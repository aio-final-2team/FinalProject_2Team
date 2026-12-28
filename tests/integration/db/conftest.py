"""DB API 시험에서도 같은 계정·시드를 쓴다."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def db_client(seeded_db, monkeypatch):
    from app import backend
    from app.core import users, workflows
    from app.modules.daily_notes import notes
    from app.modules.documents import audience, documents
    from app.modules.cards import cards, card_views
    from app.modules.notifications import notifications
    from app.modules.requests import requests
    from app.modules.consents import consents
    from app.main import app

    monkeypatch.setattr(backend, "cards", cards)
    monkeypatch.setattr(backend, "card_views", card_views)
    monkeypatch.setattr(backend, "notifications", notifications)
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "notes", notes)
    monkeypatch.setattr(backend, "documents", documents)
    monkeypatch.setattr(backend, "document_audience", audience)
    monkeypatch.setattr(backend, "request_actions", requests)
    monkeypatch.setattr(backend, "consents", consents)
    monkeypatch.setattr(workflows, "settings", replace(workflows.settings, data_backend="db"))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def ai_draft(monkeypatch):
    """[TEST] AI가 초안을 써 둔 카드에서 시작해요. 시험은 답변 작성기를 끄고 돌아 초안이 비고, 빈 초안은 그대로 승인할 수 없어요."""
    from app.modules.requests import agent_stub

    original = agent_stub.new_card

    def new_card(connection, req, kind, assignee, draft=None, *, check=None, evidence=None):
        if kind == "reply_draft" and check and not (draft or {}).get("text"):
            draft = {**(draft or {}), "text": "[TEST] AI가 써 둔 초안이에요."}
            check = {"passed": True, "issues": [], "attempt": 1}
        return original(connection, req, kind, assignee, draft, check=check, evidence=evidence)

    monkeypatch.setattr(agent_stub, "new_card", new_card)
