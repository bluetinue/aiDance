"""路由汇总。"""
from fastapi import FastAPI

from app.api.legacy import legacy_api
from app.api.v1 import (
    admin_api,
    auth_api,
    common_api,
    notification_api,
    student_api,
    teacher_api,
)


def register_routes(app: FastAPI) -> None:
    """
    注册全部 API 路由（静态文件挂载在 main 中最后进行，避免覆盖接口）。

    Args:
        app: FastAPI 应用实例
    """
    for module in (auth_api, admin_api, teacher_api, student_api, common_api, notification_api):
        app.include_router(module.router)
    app.include_router(legacy_api.router)
