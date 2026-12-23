"""A slow synchronous upload must leave the API event loop responsive."""

import asyncio
import threading
from datetime import datetime, timezone
from uuid import uuid4

import httpx

from app.api.routes import consultation_notes
from app.main import app


def test_slow_recording_does_not_block_health(monkeypatch, teacher):
    booking_id = uuid4()
    started, answered = threading.Event(), threading.Event()
    observed = {}

    def slow_upload(user, _booking_id, _data):
        started.set()
        # health가 답할 때까지 업로드를 끝내지 않아요. 업로드가 서버를 막으면 답이 못 와서 False가 돼요.
        observed["answered_first"] = answered.wait(10)
        return {
            "id": uuid4(), "booking_id": booking_id, "status": "pending",
            "ai_original": None, "content": None, "failure_reason": None,
            "created_by": user.id, "created_at": datetime.now(timezone.utc),
            "confirmed_by": None, "confirmed_at": None,
        }

    monkeypatch.setattr(consultation_notes.notes, "upload", slow_upload)
    monkeypatch.setattr(consultation_notes.jobs, "dispatch", lambda *_args: None)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            loop = asyncio.get_running_loop()

            def get_during_upload():
                assert started.wait(10)
                observed["health"] = asyncio.run_coroutine_threadsafe(client.get("/health"), loop).result(timeout=20)
                answered.set()

            thread = threading.Thread(target=get_during_upload)
            thread.start()
            upload = asyncio.create_task(client.post(
                f"/api/v1/consultations/{booking_id}/recordings",
                headers=teacher,
                files={"file": ("virtual.wav", b"virtual", "audio/wav")},
            ))
            result = await upload
            await asyncio.to_thread(thread.join, 20)
            assert not thread.is_alive()
            return result

    result = asyncio.run(run())
    assert observed["health"].status_code == 200
    assert observed["answered_first"], "업로드가 끝날 때까지 health가 답하지 못했어요"
    assert result.status_code == 202
