"""A slow synchronous upload must leave the API event loop responsive."""

import asyncio
import threading
import time
from datetime import datetime, timezone
from uuid import uuid4

import httpx

from app.api.routes import consultation_notes
from app.main import app


def test_slow_recording_does_not_block_health(monkeypatch, teacher):
    booking_id = uuid4()
    started = threading.Event()

    def slow_upload(user, _booking_id, _data, _virtual):
        started.set()
        time.sleep(0.35)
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
            observed = {}

            def get_during_upload():
                assert started.wait(2)
                start = time.perf_counter()
                response = asyncio.run_coroutine_threadsafe(client.get("/health"), loop).result(timeout=2)
                observed["health"] = response
                observed["elapsed"] = time.perf_counter() - start

            thread = threading.Thread(target=get_during_upload)
            thread.start()
            upload = asyncio.create_task(client.post(
                f"/api/v1/consultations/{booking_id}/recordings",
                headers=teacher,
                files={"file": ("virtual.wav", b"virtual", "audio/wav")},
                data={"virtual": "true"},
            ))
            result = await upload
            await asyncio.to_thread(thread.join, 2)
            assert not thread.is_alive()
            return observed["health"], observed["elapsed"], result

    health, elapsed, result = asyncio.run(run())
    assert health.status_code == 200
    assert elapsed < 0.20, f"health waited {elapsed:.3f}s behind the upload"
    assert result.status_code == 202
