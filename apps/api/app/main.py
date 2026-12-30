from contextlib import asynccontextmanager
import os
from pathlib import Path

import anyio
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.core.request_id import configure_logging, request_id_middleware

configure_logging()
# 끄기 전에 배포 스크립트가 이 파일을 만들면 /health가 503이 돼서 앞단이 새 요청을 다른 API로 보내요(DEPLOY.md 5-11).
LEAVING = Path("/tmp/leaving")
SEARCH_MODEL_WAIT = 45  # 배포는 새 API가 /health에 답할 때까지 약 110초를 기다려요(compose.yaml)


async def periodic_maintenance(mode="db"):
    from functools import partial
    from app.core.jobs import API_MAINTENANCE_INTERVAL, run_api_maintenance, run_pickup_maintenance
    run = partial(run_pickup_maintenance, mode="mock") if mode == "mock" else run_api_maintenance
    while True:
        await anyio.sleep(API_MAINTENANCE_INTERVAL)
        await anyio.to_thread.run_sync(run)


async def read_search_model():
    """자료 검색 모델을 요청 받기 전에 읽어, 새로 뜬 뒤 첫 'AI에게 묻기'가 모델 읽기를 기다리지 않게 해요.
    모델 파일을 처음 내려받는 서버도 뜰 수 있게 SEARCH_MODEL_WAIT초까지만 기다리고, 나머지는 뒤에서 마저 읽어요."""
    from app.modules.documents import embedding
    with anyio.move_on_after(SEARCH_MODEL_WAIT):
        await anyio.to_thread.run_sync(embedding.embed, ["준비"], abandon_on_cancel=True)


@asynccontextmanager
async def lifespan(app):
    LEAVING.unlink(missing_ok=True)
    if settings.data_backend == "mock":
        async with anyio.create_task_group() as periodic:
            if os.getenv("LLM_MODEL_SUPERVISOR"):
                periodic.start_soon(periodic_maintenance, "mock")
            try:
                yield
            finally:
                periodic.cancel_scope.cancel()
        return
    await read_search_model()
    from functools import partial
    from app.core.jobs import check_broker, dispatch, run_api_maintenance
    from app.modules.daily_notes.runner import requeue_daily_note_drafts
    if settings.run_in == "worker":
        await anyio.to_thread.run_sync(check_broker)
    pending = await anyio.to_thread.run_sync(partial(requeue_daily_note_drafts,
                                                   stale_only=settings.run_in == "worker"))
    tasks = BackgroundTasks()
    for input_id in pending:
        dispatch("daily_note", input_id, tasks)
    if settings.run_in == "api":
        await anyio.to_thread.run_sync(run_api_maintenance)
    async with anyio.create_task_group() as group:
        group.start_soon(tasks)
        # 주기 점검만 취소해요. 이미 맡긴 알림장 BackgroundTasks는 끝까지 마쳐요.
        async with anyio.create_task_group() as periodic:
            if settings.run_in == "api":
                periodic.start_soon(periodic_maintenance, "mock")
            try:
                yield
            finally:
                periodic.cancel_scope.cancel()


app = FastAPI(
    title="유치온 API",
    version="0.1.0",
    description="T13 API 설계 문서(Docs/Step2/API_설계_문서.md)의 엔드포인트. "
                "DATA_BACKEND=mock은 메모리 데모 데이터, db는 PostgreSQL을 사용해요. "
                "DB 지원 범위는 apps/api/README.md의 진행표를 봐 주세요.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
app.middleware("http")(request_id_middleware)
install_error_handlers(app)
app.include_router(api_router)
if os.getenv("METRICS_ENABLED", "false").lower() == "true":
    from prometheus_fastapi_instrumentator import Instrumentator

    Instrumentator(should_ignore_untemplated=True, excluded_handlers=["/metrics"]).instrument(app).expose(
        app, include_in_schema=False
    )


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    if LEAVING.exists():
        raise HTTPException(503, "leaving")
    return {"status": "ok"}
