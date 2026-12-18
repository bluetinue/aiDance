"""AI 舞蹈伴学服务入口。

启动（在 backend 目录下）：uvicorn app.main:app --host 0.0.0.0 --port 8765
"""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config.config import BACKEND_DIR, PROJECT_DIR, settings
from app.core.exceptions import register_exception_handlers
from app.core.response import ResponseModel
from app.db.session import SessionLocal
from app.routes.routes import register_routes
from app.service.auth_service import AuthService
from app.storage import legacy_store
from app.storage.file_storage import get_storage
from app.utils.migration import upgrade_to_head
from app.workers.handlers import register_handlers
from app.workers.job_queue import job_queue

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """启动：迁移数据库 → 初始化管理员 → 启动后台任务线程；退出：停止线程。"""
    if settings.AUTO_MIGRATE:
        upgrade_to_head()
    db = SessionLocal()
    try:
        AuthService(db).bootstrap_admin()
    finally:
        db.close()
    register_handlers()
    job_queue.start()
    logger.info(f"{settings.APP_NAME} 已启动: env={settings.APP_ENV}, engine={settings.SCORING_ENGINE}")
    yield
    job_queue.stop()


app = FastAPI(title=settings.APP_NAME, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_exception_handlers(app)
register_routes(app)


@app.get("/api/v1/dance/health", response_model=ResponseModel, tags=["健康检查"])
def health() -> ResponseModel:
    """健康检查。"""
    return ResponseModel.success(data={"status": "ok", "engine": settings.SCORING_ENGINE})


app.mount("/files", StaticFiles(directory=str(get_storage().root)), name="files")
legacy_store._ensure_dirs()
app.mount("/media", StaticFiles(directory=legacy_store.VIDEO_DIR), name="media")
app.mount("/console", StaticFiles(directory=str(BACKEND_DIR / "app" / "static" / "console"), html=True), name="console")
app.mount("/", StaticFiles(directory=str(PROJECT_DIR / "frontend"), html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run(app, host=settings.HOST, port=settings.PORT)
