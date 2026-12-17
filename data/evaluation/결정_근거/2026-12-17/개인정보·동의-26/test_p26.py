import json
from pathlib import Path
from uuid import UUID, uuid4
import pytest
from app import backend
from app.core import jobs
from app.core.constants import CONSENT_VERSION
from app.mock import seed, store, consents
from tests.integration.api.test_consultations import audio_context, audio_upload, consultation_backend
from tests.integration.api.test_note_activities import (
    suggest, suggest_photo, consent_suggest_env, note_backend, suggest_env)


def remove_consent(state,withdrawn):
    if withdrawn:
        state.consents.pop((seed.ORG,seed.TEACHER,"ai_processing",CONSENT_VERSION))


def save(kind, withdrawn, status, calls):
    path=Path("p26.json")
    results=json.loads(path.read_text()) if path.exists() else {}
    assert status in (200, 202, 403)
    results[kind+("_removed" if withdrawn else "_agreed")]=dict(status=status,calls=len(calls))
    path.write_text(json.dumps(results,indent=2))


@pytest.mark.parametrize("withdrawn",[False,True])
def test_photo(client,teacher,consent_suggest_env,withdrawn):
    mode,calls=consent_suggest_env
    assert mode=="mock"
    key=suggest_photo(mode)
    state=store.state()
    face=dict(id=uuid4(),photo_id=UUID(key),child_id=seed.CHILD,org_id=seed.ORG,decision="auto")
    state.class_photo_faces[face["id"]]=face
    remove_consent(state,withdrawn)
    save("photo",withdrawn,suggest(client,teacher,[key]).status_code,calls)


@pytest.mark.parametrize("withdrawn",[False,True])
def test_sound(client,teacher,audio_context,withdrawn,monkeypatch):
    assert audio_context.engine is None
    monkeypatch.setattr(backend,"consents",consents)
    calls=[]
    monkeypatch.setattr(jobs,"dispatch",lambda *args: calls.append(args[0]))
    remove_consent(store.state(),withdrawn)
    save("audio",withdrawn,audio_upload(client,teacher,audio_context).status_code,calls)
