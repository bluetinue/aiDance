"""业务异常与全局异常处理器。"""
import logging
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.error_code import ErrorCode
from app.core.response import ResponseModel

logger = logging.getLogger(__name__)

_HTTP_STATUS_BY_PREFIX = {400: 400, 401: 401, 403: 403, 404: 404, 409: 409, 500: 500}


def _http_status_of(code: int) -> int:
    """按错误码前三位推导 HTTP 状态码。"""
    return _HTTP_STATUS_BY_PREFIX.get(int(code) // 100, 400)


class BusinessException(Exception):
    """业务异常：service 层抛出，由全局处理器转为统一响应。"""

    def __init__(
        self,
        message: str,
        code: int = ErrorCode.BAD_REQUEST,
        data: Optional[Any] = None,
        http_status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = int(code)
        self.data = data
        self.http_status = http_status or _http_status_of(self.code)


class NotFoundException(BusinessException):
    """资源不存在。"""

    def __init__(self, message: str = "资源不存在") -> None:
        super().__init__(message, code=ErrorCode.NOT_FOUND)


class ForbiddenException(BusinessException):
    """无权访问。"""

    def __init__(self, message: str = "无权访问该资源") -> None:
        super().__init__(message, code=ErrorCode.FORBIDDEN)


class UnauthorizedException(BusinessException):
    """未登录或令牌无效。"""

    def __init__(self, message: str = "请先登录", code: int = ErrorCode.UNAUTHORIZED) -> None:
        super().__init__(message, code=code)


def _json(status: int, body: ResponseModel) -> JSONResponse:
    """序列化统一响应。"""
    return JSONResponse(status_code=status, content=body.model_dump())


def register_exception_handlers(app: FastAPI) -> None:
    """
    注册全局异常处理器。

    Args:
        app: FastAPI 应用实例
    """

    @app.exception_handler(BusinessException)
    async def _business_handler(_: Request, exc: BusinessException) -> JSONResponse:
        return _json(exc.http_status, ResponseModel.failed(exc.message, exc.code, exc.data))

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": ".".join(str(p) for p in e.get("loc", [])), "msg": e.get("msg", "")}
            for e in exc.errors()
        ]
        return _json(422, ResponseModel.failed("参数校验失败", ErrorCode.VALIDATION_ERROR, errors))

    @app.exception_handler(StarletteHTTPException)
    async def _http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # 旧接口沿用 {"detail": ...} 格式，保持与现有小程序兼容
        if not request.url.path.startswith("/api/v1/"):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        code = exc.status_code * 100 if exc.status_code < 600 else ErrorCode.BAD_REQUEST
        return _json(exc.status_code, ResponseModel.failed(str(exc.detail), code))

    @app.exception_handler(SQLAlchemyError)
    async def _db_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error(f"数据库操作失败: {exc}", exc_info=True)
        return _json(500, ResponseModel.failed("数据库操作失败，请稍后重试", ErrorCode.DATABASE_ERROR))
